/* ESP-IDF shell: Wi-Fi, NVS, the identity partition, the LED driver and the
 * FreeRTOS tasks. The stand's decisions live in the stand logic core
 * (stand.h); this file only forwards events into it and sends its frames to
 * the strip, and polls the Manager over HTTPS. Nothing listens for inbound
 * traffic, except the setup page while the BOOT hotspot runs. */
#include <inttypes.h>
#include <ctype.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>
#include "cJSON.h"
#include "driver/rmt_tx.h"
#include "driver/gpio.h"
#include "esp_app_desc.h"
#include "esp_eap_client.h"
#include "esp_event.h"
#include "esp_http_client.h"
#if CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT
#include "esp_image_format.h"
#include "esp_secure_boot.h"
#include "esp_flash.h"
#endif
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "esp_random.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "mbedtls/base64.h"
#include "mbedtls/md.h"
#include "mbedtls/sha256.h"
#include "nvs_flash.h"
#include "engine.h"
#include "stand.h"
#include "wifi_setup.h"

/* 40C3: WPA3-Enterprise (accepted down to WPA2-Enterprise), EAP-TTLS with
 * phase 2 PAP only, the shared login `outboundonly`, and the RADIUS server
 * checked against ISRG Root X1 and its name. Not secret: the same for every
 * guest. */
#define VENUE_SSID "40C3"
#define VENUE_LOGIN "outboundonly"
#define VENUE_RADIUS "radius.c3noc.net"
/* The CA buffer must stay in memory while the supplicant runs: it is
 * embedded, so it does. */
extern const uint8_t isrg_root_x1_start[] asm("_binary_isrg_root_x1_pem_start");
extern const uint8_t isrg_root_x1_end[] asm("_binary_isrg_root_x1_pem_end");

/* The Manager, by host name only, its certificate checked against ISRG Root X1
 * and Root YR and the host name, so renewals need no firmware change. */
#define MANAGER_POLL_URL "https://manager.phosphor-phreak.de/stand/v1/poll"
#define MANAGER_RANGE_URL "https://manager.phosphor-phreak.de/stand/v1/firmware/range"
extern const char manager_roots_start[] asm("_binary_manager_roots_pem_start");

/* After a disconnect, wait this long before joining again; give one attempt
 * this long before starting another. */
enum { REJOIN_US = 2000000, ATTEMPT_US = 15000000 };
typedef struct {
  uint16_t n;
  uint8_t b[STAND_MAX_SHOW];
} Show;
static Stand stand;
static StandWifi wifi;
/* The newest release and the one before it, each stored with its start time
 * (Manager µs), so a reboot before the newest starts plays the previous one. */
static Show released, previous;
static int64_t released_start, previous_start;
static uint8_t mac[6];
static uint8_t level = 25;
static atomic_bool pending_firmware;
/* Whether the identity record holds the stand's key. */
static bool has_key;
static char boot_id[17];
/* Wi-Fi as the event handler last saw it. */
static atomic_bool associated, has_ipv4, scan_done, dropped;
/* When the network task joins next (local µs); only it uses this. */
static int64_t join_at;
static nvs_handle_t store;
static esp_netif_t *station;
/* The stored test network; no SSID without one. */
static network_settings_t network;
/* The stand's own key, from the identity record, for signing polls. */
static uint8_t key[32];
static SemaphoreHandle_t mutex;
#if CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT
static SemaphoreHandle_t download_mutex;
static char running_hash[65];
static bool running_verified;
static atomic_bool download_available;
static uint64_t download_revision;
static char download_hash[65];
static uint32_t range_counter;
static bool download_verified, download_failed;
static const char *download_error;
static void firmware_offer(const cJSON *offer, const char *boot, int64_t local, bool visible);
static bool verify_application(const esp_partition_t *part, size_t expected, char hash[65],
                               const char *target_hash);
static StandTrialRecord trial_record;
static bool trial_storage_fault;
static bool restoration_marked;
static bool persist_trial(void *unused, const StandTrialRecord *record) {
  (void)unused;
  return nvs_set_blob(store, "fw_trial", record, sizeof(*record)) == ESP_OK &&
         nvs_commit(store) == ESP_OK;
}
static bool clear_usb_trial_key(void *unused, const char *key_name) {
  (void)unused;
  esp_err_t result = nvs_erase_key(store, key_name);
  return result == ESP_OK || result == ESP_ERR_NVS_NOT_FOUND;
}
static bool save_usb_receipt(void *unused, const uint8_t *receipt, size_t size) {
  (void)unused;
  return nvs_set_blob(store, "usb_done", receipt, size) == ESP_OK;
}
static bool usb_trial_keys_absent(void) {
  size_t size = 0;
  return nvs_get_blob(store, "fw_trial", NULL, &size) == ESP_ERR_NVS_NOT_FOUND &&
         nvs_get_str(store, "ota_seed", NULL, &size) == ESP_ERR_NVS_NOT_FOUND;
}
static bool commit_usb_trial(void *unused) { (void)unused; return nvs_commit(store) == ESP_OK; }
static bool consume_usb_trial(void *unused) {
  (void)unused;
  uint8_t consumed = 0;
  return esp_flash_write(NULL, &consumed, USB_TRIAL_MARKER_OFFSET, 1) == ESP_OK;
}
static bool usb_selectors_initial(void) {
  const esp_partition_t *part = esp_partition_find_first(ESP_PARTITION_TYPE_DATA,
                                                         ESP_PARTITION_SUBTYPE_DATA_OTA, NULL);
  if (!part || part->size != 8192) return false;
  uint8_t bytes[256];
  for (size_t offset = 0; offset < part->size; offset += sizeof(bytes))
    if (esp_partition_read(part, offset, bytes, sizeof(bytes)) != ESP_OK ||
        !(offset ? stand_usb_erased(bytes, sizeof(bytes)) :
                   stand_usb_initial_selector(bytes, sizeof(bytes)))) return false;
  return true;
}
static void erase_trial(void) {
  esp_err_t erased = nvs_erase_key(store, "fw_trial");
  if ((erased == ESP_OK || erased == ESP_ERR_NVS_NOT_FOUND) && nvs_commit(store) == ESP_OK)
    memset(&trial_record, 0, sizeof(trial_record));
}
static bool active_slot_recorded(void) {
  esp_ota_img_states_t state;
  const esp_partition_t *running = esp_ota_get_running_partition();
  const esp_partition_t *selected = esp_ota_get_boot_partition();
  return running && selected && running->address == selected->address && !trial_storage_fault &&
         esp_ota_get_state_partition(running, &state) == ESP_OK && state == ESP_OTA_IMG_VALID;
}
static void reconcile_trial(void) {
  if (trial_storage_fault) return;
  stand_trial_reconcile(&trial_record, running_verified, running_hash, pending_firmware,
                        active_slot_recorded(), esp_ota_check_rollback_is_possible(), boot_id,
                        persist_trial, NULL);
  if (trial_record.phase == TRIAL_ROLLBACK && running_verified &&
      !strcmp(running_hash, trial_record.trial.sha256)) {
    char fallback_hash[65] = {0};
    const esp_partition_t *fallback = esp_ota_get_next_update_partition(NULL);
    bool verified = verify_application(fallback, 0, fallback_hash, NULL) &&
                    !strcmp(fallback_hash, trial_record.previous_hash);
    if (stand_trial_rollback_needed(&trial_record, running_verified, running_hash,
                                    esp_ota_check_rollback_is_possible(), verified))
      esp_ota_mark_app_invalid_rollback_and_reboot();
  }
}
static void trial_reply(const cJSON *root, int64_t request_start);
static void retry_prepared(void);
#endif
static rmt_channel_handle_t channel;
static rmt_encoder_handle_t encoder;
static int64_t now_us(void) { return esp_timer_get_time(); }
static void load(const char *k, Show *s) {
  size_t n = STAND_MAX_SHOW;
  if (nvs_get_blob(store, k, s->b, &n) == ESP_OK && pp_length(s->b, n))
    s->n = n;
}
/* A release record: its start time, then the PP01, written as one blob so
 * the two can't disagree after a failed write or a power cut. */
static uint8_t record[8 + STAND_MAX_SHOW];
static void load_release(const char *k, Show *s, int64_t *start) {
  size_t n = sizeof(record);
  if (nvs_get_blob(store, k, record, &n) != ESP_OK || n <= 8 ||
      !pp_length(record + 8, n - 8))
    return;
  memcpy(start, record, 8);
  memcpy(s->b, record + 8, n - 8);
  s->n = n - 8;
}
/* Hand the stored releases to the core: the previous one first, so it plays
 * until the newest one's start time. */
static void play_stored(void) {
  int64_t t = now_us();
  if (previous.n)
    stand_release(&stand, previous.b, previous.n, previous_start, t);
  stand_release(&stand, released.b, released.n, released_start, t);
}
static TaskHandle_t render_task;
static void frame_due(void *arg) { xTaskNotifyGive(render_task); }
/* Each frame is rendered ahead for its slot on the shared clock's grid and
 * sent when the slot comes, timed in µs by esp_timer rather than by the
 * 10 ms tick, so every stand shows it at the same moment. */
static void render(void *arg) {
  static uint8_t pixels[STAND_PIXELS * 4];
  esp_timer_handle_t timer;
  render_task = xTaskGetCurrentTaskHandle();
  const esp_timer_create_args_t args = {.callback = frame_due, .name = "frame"};
  ESP_ERROR_CHECK(esp_timer_create(&args, &timer));
  for (;;) {
    xSemaphoreTake(mutex, portMAX_DELAY);
    int64_t at = stand_next_frame(&stand, now_us());
    stand_frame(&stand, at, pixels);
    xSemaphoreGive(mutex);
    int64_t wait = at - now_us();
    ulTaskNotifyTake(pdTRUE, 0); /* drop a late one from a timed-out wait */
    if (wait > 0 && esp_timer_start_once(timer, wait) == ESP_OK &&
        !ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(100)))
      esp_timer_stop(timer);
    rmt_transmit_config_t cfg = {0};
    if (rmt_transmit(channel, encoder, pixels, sizeof(pixels), &cfg) == ESP_OK)
      rmt_tx_wait_all_done(channel, 20);
  }
}
static void wifi_event(void *a, esp_event_base_t base, int32_t id, void *d) {
  if (base == WIFI_EVENT && id == WIFI_EVENT_STA_CONNECTED) {
    associated = true;
    esp_netif_create_ip6_linklocal(station);
  } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
    associated = has_ipv4 = false;
    dropped = true;
  } else if (base == WIFI_EVENT && id == WIFI_EVENT_SCAN_DONE)
    scan_done = true;
  /* An address from before join() left that network doesn't count. */
  else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP)
    has_ipv4 = associated;
  else if (base == IP_EVENT && id == IP_EVENT_STA_LOST_IP)
    has_ipv4 = false;
}
/* Whether the station holds a global IPv6 address now: one from a router
 * advertisement goes when its lifetime ends, with no event. */
static bool global_ipv6(esp_ip6_addr_t *address) {
  esp_ip6_addr_t a[CONFIG_LWIP_IPV6_NUM_ADDRESSES];
  int n = associated ? esp_netif_get_all_ip6(station, a) : 0;
  for (int i = 0; i < n; i++) {
    if (esp_netif_ip6_get_addr_type(&a[i]) == ESP_IP6_ADDR_IS_GLOBAL) {
      if (address)
        *address = a[i];
      return true;
    }
  }
  return false;
}
/* Leave the current network or attempt and set up the station for `n`; the
 * network task joins it shortly, and again after each disconnect. The core
 * decides when to switch. Switching pauses polls only: the show plays on. */
static void join(StandNetwork n, int64_t t) {
  wifi_config_t cfg = {0};
  cfg.sta.scan_method = WIFI_ALL_CHANNEL_SCAN;
  cfg.sta.sort_method = WIFI_CONNECT_AP_BY_SIGNAL;
  if (n == STAND_NETWORK_40C3) {
    memcpy(cfg.sta.ssid, VENUE_SSID, strlen(VENUE_SSID));
    /* Not WPA2/WPA3-Enterprise, which refuses WPA2-only access points. */
    cfg.sta.threshold.authmode = WIFI_AUTH_WPA2_ENTERPRISE;
  } else {
    memcpy(cfg.sta.ssid, network.ssid, strnlen(network.ssid, 32));
    memcpy(cfg.sta.password, network.password, strnlen(network.password, 64));
    cfg.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
  }
  esp_wifi_disconnect();
  associated = has_ipv4 = false;
  join_at = t + REJOIN_US;
  if (n == STAND_NETWORK_40C3)
    esp_wifi_sta_enterprise_enable();
  else
    esp_wifi_sta_enterprise_disable();
  esp_wifi_set_config(WIFI_IF_STA, &cfg);
}
/* Where the main DNS server came from. lwIP doesn't say whether an IPv6 one
 * came from a router advertisement or from DHCPv6, so it counts as RA. */
static StandDns dns_source(void) {
  esp_netif_dns_info_t dns;
  if (esp_netif_get_dns_info(station, ESP_NETIF_DNS_MAIN, &dns) != ESP_OK)
    return STAND_DNS_NONE;
  if (dns.ip.type == ESP_IPADDR_TYPE_V4)
    return dns.ip.u_addr.ip4.addr ? STAND_DNS_DHCP : STAND_DNS_NONE;
  const uint32_t *a = dns.ip.u_addr.ip6.addr;
  return a[0] | a[1] | a[2] | a[3] ? STAND_DNS_RA : STAND_DNS_NONE;
}
/* Whether the last scan, for 40C3 only, found it. */
static bool sees_venue(void) {
  uint16_t count = 0;
  esp_wifi_scan_get_ap_num(&count);
  esp_wifi_clear_ap_list();
  return count > 0;
}
/* The 802.1X settings for 40C3. If one is refused, 40C3 is never joined (the
 * test network still is) rather than joined with weaker checks. */
static bool venue_settings(void) {
  const int n = strlen(VENUE_LOGIN);
  esp_err_t e[] = {
      esp_eap_client_set_identity((const uint8_t *)VENUE_LOGIN, n),
      esp_eap_client_set_username((const uint8_t *)VENUE_LOGIN, n),
      esp_eap_client_set_password((const uint8_t *)VENUE_LOGIN, n),
      esp_eap_client_set_ca_cert(isrg_root_x1_start,
                                 isrg_root_x1_end - isrg_root_x1_start),
      esp_eap_client_set_domain_name(VENUE_RADIUS),
      esp_eap_client_set_eap_methods(ESP_EAP_TYPE_TTLS),
      esp_eap_client_set_ttls_phase2_method(ESP_EAP_TTLS_PHASE2_PAP),
  };
  for (size_t i = 0; i < sizeof(e) / sizeof(e[0]); i++)
    if (e[i] != ESP_OK) {
      ESP_LOGE("network", "40C3 setting %u refused: %s", (unsigned)i,
               esp_err_to_name(e[i]));
      return false;
    }
  return true;
}
static void network_task(void *arg) {
  bool scanning = false, venue = venue_settings();
  StandButton boot_button = {0};
#if CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT
  int64_t trial_retry_at = 0;
#endif
  for (;;) {
    int64_t t = now_us();
#if CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT
    if (t >= trial_retry_at) {
      xSemaphoreTake(download_mutex, portMAX_DELAY);
      reconcile_trial();
      retry_prepared();
      xSemaphoreGive(download_mutex);
      trial_retry_at = t + 5000000;
    }
#endif
    if (pending_firmware && stand_trial_expired(t)) {
#if CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT
      xSemaphoreTake(download_mutex, portMAX_DELAY);
      if (stand_trial_timeout(&trial_record, pending_firmware, now_us(), persist_trial, NULL)) {
        esp_ota_mark_app_invalid_rollback_and_reboot();
      }
      xSemaphoreGive(download_mutex);
#else
      esp_ota_mark_app_invalid_rollback_and_reboot();
#endif
    }
    /* The BOOT gesture reboots into the setup hotspot, except without a
     * key (nobody could know its password) or while a firmware image is on
     * trial (rebooting it would roll it back). */
    if (stand_button(&boot_button, gpio_get_level(GPIO_NUM_9) == 0, t) &&
        has_key && !pending_firmware)
      wifi_setup_request(store);
    if (dropped) {
      dropped = false;
      join_at = t + REJOIN_US;
    }
    bool ipv4 = has_ipv4, ipv6 = global_ipv6(NULL), online = ipv4 || ipv6;
    stand_wifi_address(&wifi, online, t);
    StandNetwork next = stand_wifi_check(&wifi, t);
    if (scan_done) {
      scan_done = scanning = false;
      StandNetwork seen = stand_wifi_scanned(&wifi, sees_venue(), t);
      if (seen != STAND_NETWORK_NONE)
        next = seen;
    } else if (!scanning && stand_wifi_scan_due(&wifi, t)) {
      wifi_scan_config_t scan = {.ssid = (uint8_t *)VENUE_SSID};
      /* Without its settings, 40C3 can't be joined: as good as not seen. */
      if (!venue)
        next = stand_wifi_scanned(&wifi, false, t);
      else
        scanning = esp_wifi_scan_start(&scan, false) == ESP_OK;
    }
    if (next != STAND_NETWORK_NONE) {
      join(next, t);
      ipv4 = ipv6 = online = false;
    } else if (wifi.target != STAND_NETWORK_NONE && !associated && t >= join_at &&
             !scanning) {
      join_at = t + ATTEMPT_US;
      esp_wifi_connect();
    }
    if (online && wifi.target == STAND_NETWORK_TEST)
      wifi_setup_confirm(store, &network);
    StandDns dns = online ? dns_source() : STAND_DNS_NONE;
    xSemaphoreTake(mutex, portMAX_DELAY);
    stand_network(&stand, online ? wifi.target : STAND_NETWORK_NONE);
    if (online)
      stand_addresses(&stand, ipv4, ipv6, dns);
    xSemaphoreGive(mutex);
    vTaskDelay(pdMS_TO_TICKS(250));
  }
}
/* Polling the Manager. Since boot, only the poll task writes `released`,
 * `previous` and `record`. One client keeps its TLS connection open between polls
 * and is made again only after an error, a change of network or of address
 * family. Only the poll task uses these. */
enum { BODY_MAX = 1536, REPLY_MAX = (STAND_MAX_SHOW + 2) / 3 * 4 +
                                    (STAND_MAX_TEST + 2) / 3 * 4 + 1024 };
static esp_http_client_handle_t client;
static bool client_ipv4;
/* The reply as it arrives, and when its first bytes did (t4). */
static char reply[REPLY_MAX];
static size_t reply_n;
static bool reply_overflow;
static int64_t reply_t4;
static uint8_t delivered[STAND_MAX_SHOW];

static esp_err_t http_event(esp_http_client_event_t *e) {
  if ((e->event_id == HTTP_EVENT_ON_HEADER || e->event_id == HTTP_EVENT_ON_DATA) &&
      !reply_t4)
    reply_t4 = now_us();
  if (e->event_id == HTTP_EVENT_ON_DATA) {
    if (reply_n + e->data_len > sizeof(reply))
      reply_overflow = true;
    else {
      memcpy(reply + reply_n, e->data, e->data_len);
      reply_n += e->data_len;
    }
  }
  return ESP_OK;
}

/* 32 bytes as 64 lowercase hex digits and a NUL. */
static void hex32(const uint8_t bytes[32], char out[65]) {
  for (int i = 0; i < 32; i++)
    sprintf(out + 2 * i, "%02x", bytes[i]);
}

static void drop_client(void) {
  if (client)
    esp_http_client_cleanup(client);
  client = NULL;
}

/* A client for the Manager; IPv6 only when the stand has no IPv4 address, so
 * an AAAA record is used on an IPv6-only network. Returns whether the
 * connection is new. */
static bool ready_client(bool ipv4) {
  if (client && client_ipv4 == ipv4)
    return false;
  drop_client();
  esp_http_client_config_t cfg = {
      .url = MANAGER_POLL_URL,
      .method = HTTP_METHOD_POST,
      .cert_pem = manager_roots_start,
      .timeout_ms = 10000,
      .event_handler = http_event,
      .addr_type = ipv4 ? HTTP_ADDR_TYPE_UNSPEC : HTTP_ADDR_TYPE_INET6,
  };
  client = esp_http_client_init(&cfg);
  client_ipv4 = ipv4;
  if (client)
    esp_http_client_set_header(client, "Content-Type", "application/json");
  return true;
}

static void save_release(const char *k, const Show *s, int64_t start) {
  memcpy(record, &start, 8);
  memcpy(record + 8, s->b, s->n);
  if (nvs_set_blob(store, k, record, 8 + s->n) != ESP_OK)
    ESP_LOGE("poll", "storing release %s failed", k);
}

/* A release from a reply, into `delivered`: its size, or 0 if it doesn't
 * decode or its sha256 doesn't match. */
static size_t decode_release(const cJSON *release, int64_t *start) {
  const cJSON *pp01 = cJSON_GetObjectItem(release, "pp01"),
              *sha = cJSON_GetObjectItem(release, "sha256"),
              *at = cJSON_GetObjectItem(release, "start_time");
  size_t n = 0;
  if (!cJSON_IsString(pp01) || !cJSON_IsString(sha) || !cJSON_IsNumber(at) ||
      mbedtls_base64_decode(delivered, sizeof(delivered), &n,
                            (const uint8_t *)pp01->valuestring,
                            strlen(pp01->valuestring)) != 0)
    return 0;
  uint8_t digest[32];
  char hex[65];
  mbedtls_sha256(delivered, n, digest, 0);
  hex32(digest, hex);
  if (strcasecmp(hex, sha->valuestring)) {
    ESP_LOGE("poll", "release sha256 mismatch");
    return 0;
  }
  *start = (int64_t)at->valuedouble;
  return n;
}

/* Called under the stand mutex. Only a withdrawal omits the image. */
static void device_test(const cJSON *test, const char *boot, int64_t t1) {
  const cJSON *id = cJSON_GetObjectItem(test, "id"),
              *target = cJSON_GetObjectItem(test, "boot_id"),
              *pp01 = cJSON_GetObjectItem(test, "pp01"),
              *ttl = cJSON_GetObjectItem(test, "ttl");
  uint8_t bytes[STAND_MAX_TEST];
  size_t n = 0;
  if (!cJSON_IsString(target) || !cJSON_IsNumber(id) ||
      id->valuedouble < 1 || id->valuedouble > UINT32_MAX)
    return;
  if (pp01 && (!cJSON_IsString(pp01) || !cJSON_IsNumber(ttl) ||
               ttl->valuedouble < 1 || ttl->valuedouble > 15000000 ||
               mbedtls_base64_decode(bytes, sizeof(bytes), &n,
                                     (const uint8_t *)pp01->valuestring,
                                     strlen(pp01->valuestring)) != 0))
    return;
  stand_device_test(&stand, boot, target->valuestring, (uint32_t)id->valuedouble,
                    pp01 ? bytes : NULL, n, pp01 ? ttl->valueint : 0, t1, now_us());
}

/* Hand an answer to the core: time first, so a release is timed by it. Keep a
 * new release with the one before it, and a new stand number. Returns false
 * if the reply isn't an answer. */
static bool answered(int64_t t1, bool new_connection, const char *boot_id) {
  cJSON *root = cJSON_ParseWithLength(reply, reply_n);
  const cJSON *t2 = cJSON_GetObjectItem(root, "t2"), *t3 = cJSON_GetObjectItem(root, "t3"),
              *number = cJSON_GetObjectItem(root, "stand_number"),
              *identify = cJSON_GetObjectItem(root, "identify"),
              *brightness = cJSON_GetObjectItem(root, "level"),
              *release = cJSON_GetObjectItem(root, "release");
  /* A number out of range would wrap when cast: not an answer. */
  bool numbered = cJSON_IsNull(number) ||
                  (cJSON_IsNumber(number) && number->valuedouble >= 0 &&
                   number->valuedouble <= UINT16_MAX);
  if (!cJSON_IsNumber(t2) || !cJSON_IsNumber(t3) || !cJSON_IsNumber(identify) ||
      identify->valuedouble < 0 || identify->valuedouble > UINT32_MAX || !numbered) {
    cJSON_Delete(root);
    return false;
  }
  int64_t start = 0;
  size_t n = cJSON_IsObject(release) ? decode_release(release, &start) : 0;
  bool fresh = n && !(n == released.n && start == released_start &&
                      !memcmp(delivered, released.b, n));
  uint16_t stand_number = cJSON_IsNumber(number) ? (uint16_t)number->valueint : 0;
  /* Only acknowledge a level we can restore offline. Retry failures next poll.
   * Keep flash writes outside the render lock. */
  if (cJSON_IsNumber(brightness) && brightness->valuedouble == brightness->valueint &&
      brightness->valueint >= 0 && brightness->valueint <= 100 && brightness->valueint != level) {
    if (nvs_set_u8(store, "level", brightness->valueint) == ESP_OK && nvs_commit(store) == ESP_OK)
      level = brightness->valueint;
    else
      ESP_LOGE("poll", "storing brightness failed");
  }
  xSemaphoreTake(mutex, portMAX_DELAY);
  stand_set_level(&stand, level);
  stand_time_sample(&stand, t1, (int64_t)t2->valuedouble, (int64_t)t3->valuedouble,
                    reply_t4, new_connection);
  bool renumbered = stand_poll_answer(&stand, stand_number,
                                      (uint32_t)identify->valuedouble, reply_t4);
  if (fresh)
    fresh = stand_release(&stand, delivered, n, start, now_us());
  device_test(cJSON_GetObjectItem(root, "device_test"), boot_id, t1);
#if CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT
  const cJSON *offer = cJSON_GetObjectItem(root, "firmware_download");
  const cJSON *revision = cJSON_GetObjectItem(offer, "revision");
  int64_t offer_time = now_us();
  bool visible = cJSON_IsNumber(revision) && revision->valuedouble >= 1 &&
                 revision->valuedouble <= 9007199254740991.0 &&
                 stand_can_download(&stand, offer_time, (uint64_t)revision->valuedouble);
#endif
  xSemaphoreGive(mutex);
#if CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT
  firmware_offer(offer, boot_id, offer_time, visible);
  trial_reply(root, t1);
#endif
  cJSON_Delete(root);
  if (fresh) {
    previous = released;
    previous_start = released_start;
    released.n = n;
    memcpy(released.b, delivered, n);
    released_start = start;
    if (previous.n)
      save_release("previous", &previous, previous_start);
    save_release("newest", &released, released_start);
  }
  if (renumbered && nvs_set_u16(store, "number", stand_number) != ESP_OK)
    ESP_LOGE("poll", "storing stand number %u failed", stand_number);
  if ((fresh || renumbered) && nvs_commit(store) != ESP_OK)
    ESP_LOGE("poll", "committing to NVS failed");
  return true;
}

/* One poll: build the body in the core, sign it with the stand's key, send it
 * and forward the outcome. */
static void poll_manager(const char *boot_id, uint32_t counter) {
  static char body[BODY_MAX];
  const esp_app_desc_t *app = esp_app_get_description();
  char build[13], signature[65];
  esp_app_get_elf_sha256(build, sizeof(build));
  StandPollStatus status = {.firmware = app->version, .build = build,
                            .boot_id = boot_id, .counter = counter,
                            .free_heap = esp_get_free_heap_size()};
  wifi_ap_record_t ap;
  if (associated && esp_wifi_sta_get_ap_info(&ap) == ESP_OK) {
    status.rssi = ap.rssi;
    memcpy(status.bssid, ap.bssid, 6);
    status.channel = ap.primary;
  }
  esp_netif_ip_info_t ip4;
  if (has_ipv4 && esp_netif_get_ip_info(station, &ip4) == ESP_OK && ip4.ip.addr)
    esp_ip4addr_ntoa(&ip4.ip, status.ipv4_address, sizeof(status.ipv4_address));
  esp_ip6_addr_t ip6;
  if (global_ipv6(&ip6))
    snprintf(status.ipv6_address, sizeof(status.ipv6_address), IPV6STR, IPV62STR(ip6));
  xSemaphoreTake(mutex, portMAX_DELAY);
  bool ipv4 = stand.ipv4;
  xSemaphoreGive(mutex);
  bool new_connection = ready_client(ipv4);
  /* t1 as late as the body allows: a delay before sending would bias the
   * offset by half of it. */
  xSemaphoreTake(mutex, portMAX_DELAY);
  int64_t t1 = now_us();
  size_t n = stand_poll_body(&stand, t1, &status, body, sizeof(body));
  xSemaphoreGive(mutex);
#if CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT
  xSemaphoreTake(download_mutex, portMAX_DELAY);
  if (n && n < sizeof(body)) {
    int extra = snprintf(body + n - 1, sizeof(body) - n + 1,
        ",\"updater\":4,\"restore_rescue\":1,\"firmware_sha256\":\"%s\",\"fallback\":%s,"
        "\"download_id\":%" PRIu32 ",\"download_offset\":%" PRIu32 ","
        "\"download_state\":\"%s\",\"download_error\":\"%s\"}", running_hash,
        running_verified && download_available && !pending_firmware && !trial_record.phase && active_slot_recorded() && esp_ota_get_next_update_partition(NULL) ? "true" : "false",
        stand.download_seen, stand.download_offset,
        download_verified ? "verified" : download_failed ? "failed" : "downloading",
        download_error ? download_error : "");
    n = extra > 0 && (size_t)extra < sizeof(body) - n + 1 ? n - 1 + extra : 0;
  }
  if (n && !trial_storage_fault && (trial_record.phase == TRIAL_PROOF || trial_record.phase == TRIAL_CONFIRMING ||
            trial_record.phase == TRIAL_MARKING ||
            trial_record.phase == TRIAL_CONFIRMED ||
            stand_trial_rollback_reportable(&trial_record, running_verified, running_hash,
                                            pending_firmware, active_slot_recorded(), boot_id))) {
    const StandTrial *t = &trial_record.trial;
    const char *state = trial_record.phase == TRIAL_CONFIRMED ? "confirmed" :
                        trial_record.phase == TRIAL_ROLLBACK ? "rollback" : "proof";
    int extra = snprintf(body + n - 1, sizeof(body) - n + 1,
        ",\"trial_id\":%" PRIu32 ",\"trial_previous_boot\":\"%s\",\"trial_boot\":\"%s\","
        "\"trial_sha256\":\"%s\",\"trial_revision\":%" PRIu64 ",\"trial_state\":\"%s\"}",
        t->id, t->previous_boot, t->boot, t->sha256, t->revision, state);
    n = extra > 0 && (size_t)extra < sizeof(body) - n + 1 ? n - 1 + extra : 0;
  }
  xSemaphoreGive(download_mutex);
#endif
  uint8_t digest[32];
  mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), key, sizeof(key),
                  (const uint8_t *)body, n, digest);
  hex32(digest, signature);
  esp_err_t err = ESP_FAIL;
  if (client && n) {
    esp_http_client_set_header(client, "X-Stand-Signature", signature);
    esp_http_client_set_post_field(client, body, n);
    reply_n = 0;
    reply_overflow = false;
    reply_t4 = 0;
    err = esp_http_client_perform(client);
  }
  int code = err == ESP_OK ? esp_http_client_get_status_code(client) : 0;
  if (err != ESP_OK)
    drop_client(); /* a new TLS connection only after an error */
  bool ok = code == 200 && !reply_overflow && reply_t4 && answered(t1, new_connection, boot_id);
  if (!ok) {
    ESP_LOGW("poll", "poll failed: %s, HTTP %d", esp_err_to_name(err), code);
    xSemaphoreTake(mutex, portMAX_DELAY);
    stand_poll_failed(&stand, code == 403);
    xSemaphoreGive(mutex);
  }
}

/* Polls whenever the core says one is due, while the stand has a network. */
static void poll_task(void *arg) {
  uint32_t counter = 0, jitter = esp_random();
  int64_t last = 0;
  StandNetwork polled_on = STAND_NETWORK_NONE;
  for (;;) {
    xSemaphoreTake(mutex, portMAX_DELAY);
    StandNetwork network = stand.network;
    int64_t wait = stand_poll_wait(&stand, jitter);
    xSemaphoreGive(mutex);
    if (network != polled_on) {
      drop_client();
      polled_on = network;
    }
    /* Waits count from the start of the last poll, so answered polls come
     * every 5 s however long each takes. */
    int64_t t = now_us();
    if (network != STAND_NETWORK_NONE && t >= last + wait) {
      last = t;
      poll_manager(boot_id, ++counter);
      jitter = esp_random();
    }
    vTaskDelay(pdMS_TO_TICKS(250));
  }
}

/* Import the identity and optional test network after wifi_setup_load has
 * consumed any older hotspot trial. */
static bool load_provisioning(uint16_t *number) {
  uint8_t rec[STAND_USB_WIFI_OFFSET + STAND_USB_WIFI_SIZE];
  const esp_partition_t *part = esp_partition_find_first(
      ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_ANY, "identity");
  if (!part || esp_partition_read(part, 0, rec, sizeof(rec)) != ESP_OK ||
      !stand_identity(rec, sizeof(rec), number, key)) return false;

  uint8_t tag[STAND_USB_WIFI_TAG] = {0};
  size_t size = sizeof(tag);
  esp_err_t err = nvs_get_blob(store, "wifi_usb", tag, &size);
  if (err != ESP_ERR_NVS_NOT_FOUND && (err != ESP_OK || size != sizeof(tag))) {
    ESP_LOGE("network", "reading USB import marker failed");
    return true;
  }
  network_settings_t usb = {0};
  if (stand_usb_wifi(rec, sizeof(rec), tag, usb.ssid, usb.password)) {
    if (wifi_setup_save(store, &usb)) {
      network = usb;
      const uint8_t zeros[STAND_USB_WIFI_SIZE] = {0};
      if (esp_partition_write(part, STAND_USB_WIFI_OFFSET, zeros, sizeof(zeros)) != ESP_OK) {
        ESP_LOGE("network", "clearing USB test network failed");
        if (nvs_set_blob(store, "wifi_usb", tag, sizeof(tag)) != ESP_OK ||
            nvs_commit(store) != ESP_OK)
          ESP_LOGE("network", "saving USB import marker failed");
      }
    } else {
      ESP_LOGE("network", "saving USB test network failed");
    }
  }
  return true;
}

#if CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT
static bool verify_signature(const uint8_t *image, size_t size) {
  uint8_t digest[32];
  const size_t body = size - 4096;
  const ets_secure_boot_signature_t *sig = (const void *)(image + body);
  return mbedtls_sha256(image, body, digest, 0) == 0 &&
         !memcmp(sig->block[0].image_digest, digest, sizeof(digest)) &&
         esp_secure_boot_verify_sbv2_signature_block(sig, digest, NULL) == ESP_OK;
}

static bool hash_image(const uint8_t *image, size_t size, uint8_t digest[32]) {
  return mbedtls_sha256(image, size, digest, 0) == 0;
}

static bool verify_application(const esp_partition_t *part, size_t expected, char hash[65],
                               const char *target_hash) {
  if (!part) return false;
  esp_partition_pos_t pos = {.offset = part->address, .size = part->size};
  esp_image_metadata_t meta = {0};
  if (esp_image_get_metadata(&pos, &meta) != ESP_OK) return false;
  /* IDF metadata excludes sector padding and the RSA signature sector. */
  size_t size = ((meta.image_len + 4095) & ~4095U) + 4096;
  if (size > part->size || (expected && expected != size)) return false;
  const void *image;
  esp_partition_mmap_handle_t handle;
  if (esp_partition_mmap(part, 0, size, ESP_PARTITION_MMAP_DATA, &image, &handle) != ESP_OK)
    return false;
  uint8_t digest[32];
  bool valid;
  if (target_hash)
    valid = stand_verify_download(image, size, target_hash, hash_image, verify_signature);
  else {
    valid = stand_verify_firmware(image, size, verify_signature) && hash_image(image, size, digest);
    if (valid) hex32(digest, hash);
  }
  esp_partition_munmap(handle);
  return valid;
}

static void firmware_offer(const cJSON *offer, const char *boot, int64_t local, bool visible) {
  if (!cJSON_IsObject(offer)) return;
  const cJSON *id = cJSON_GetObjectItem(offer, "id"),
              *target = cJSON_GetObjectItem(offer, "boot_id"),
              *sha = cJSON_GetObjectItem(offer, "sha256"),
              *size = cJSON_GetObjectItem(offer, "size"),
              *rev = cJSON_GetObjectItem(offer, "revision"),
              *url = cJSON_GetObjectItem(offer, "url");
  if (!cJSON_IsNumber(id) || id->valuedouble < 1 || id->valuedouble > UINT32_MAX ||
      id->valuedouble != (uint32_t)id->valuedouble || !cJSON_IsString(target)) return;
  uint32_t attempt = (uint32_t)id->valuedouble;
  xSemaphoreTake(download_mutex, portMAX_DELAY);
  if (!sha) {
    stand_download_cancel(&stand, attempt);
  } else if (attempt > stand.download_seen) {
    bool valid = cJSON_IsString(sha) && strlen(sha->valuestring) == 64 &&
                 cJSON_IsString(url) && !strcmp(url->valuestring, "/stand/v1/firmware/range") &&
                 cJSON_IsNumber(size) && size->valuedouble >= 8192 &&
                 size->valuedouble <= 0x1e0000 && size->valuedouble == (uint32_t)size->valuedouble &&
                 cJSON_IsNumber(rev) && rev->valuedouble >= 1 && rev->valuedouble <= 9007199254740991.0 &&
                 rev->valuedouble == (uint64_t)rev->valuedouble && running_verified && download_available && !pending_firmware;
    if (valid)
      for (int i = 0; i < 64; i++)
        if (!isdigit((unsigned char)sha->valuestring[i]) &&
            !(sha->valuestring[i] >= 'a' && sha->valuestring[i] <= 'f')) valid = false;
    if (valid && visible &&
        stand_download_offer(&stand, boot, target->valuestring, attempt, (uint32_t)size->valuedouble, local)) {
      memcpy(download_hash, sha->valuestring, 65);
      download_revision = (uint64_t)rev->valuedouble;
      range_counter = 0;
      download_verified = download_failed = false;
      download_error = NULL;
    } else {
      stand_download_cancel(&stand, attempt);
      download_verified = false;
      download_failed = true;
      download_error = "Offer refused";
    }
  }
  xSemaphoreGive(download_mutex);
}

static bool trial_json(const cJSON *object, StandTrial *t, bool confirm) {
  const cJSON *id = cJSON_GetObjectItem(object, "id"), *rev = cJSON_GetObjectItem(object, "revision"),
              *sha = cJSON_GetObjectItem(object, "sha256"),
              *old = cJSON_GetObjectItem(object, confirm ? "previous_boot" : "boot_id"),
              *boot = confirm ? cJSON_GetObjectItem(object, "boot_id") : NULL;
  if (!cJSON_IsNumber(id) || id->valuedouble < 1 || id->valuedouble > UINT32_MAX ||
      id->valuedouble != (uint32_t)id->valuedouble || !cJSON_IsNumber(rev) ||
      rev->valuedouble < 1 || rev->valuedouble > 9007199254740991.0 ||
      rev->valuedouble != (uint64_t)rev->valuedouble || !cJSON_IsString(sha) ||
      strlen(sha->valuestring) != 64 || !cJSON_IsString(old) ||
      !old->valuestring[0] || strlen(old->valuestring) > 16 ||
      (confirm && (!cJSON_IsString(boot) || !boot->valuestring[0] || strlen(boot->valuestring) > 16)))
    return false;
  memset(t, 0, sizeof(*t));
  t->id = (uint32_t)id->valuedouble;
  t->revision = (uint64_t)rev->valuedouble;
  memcpy(t->mac, mac, sizeof(t->mac));
  memcpy(t->sha256, sha->valuestring, 65);
  strcpy(t->previous_boot, old->valuestring);
  if (confirm) strcpy(t->boot, boot->valuestring);
  return true;
}

static void trial_reply(const cJSON *root, int64_t request_start) {
  const cJSON *outcome = cJSON_GetObjectItem(root, "firmware_outcome_ack");
  const cJSON *state = cJSON_GetObjectItem(outcome, "state");
  StandTrial ack;
  xSemaphoreTake(download_mutex, portMAX_DELAY);
  if (trial_json(outcome, &ack, true) && cJSON_IsString(state) &&
      (!strcmp(state->valuestring, "confirmed") || !strcmp(state->valuestring, "rollback")) &&
      stand_trial_outcome_matches(&trial_record.trial, &ack, trial_record.phase,
                                  !strcmp(state->valuestring, "confirmed"), boot_id)) {
    if (nvs_erase_key(store, "fw_trial") == ESP_OK && nvs_commit(store) == ESP_OK)
      memset(&trial_record, 0, sizeof(trial_record));
  }
  const cJSON *proof = cJSON_GetObjectItem(root, "firmware_confirm");
  const cJSON *proof_mac = cJSON_GetObjectItem(proof, "mac");
  char mac_text[13];
  snprintf(mac_text, sizeof(mac_text), "%02x%02x%02x%02x%02x%02x",
           mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
  if (!trial_storage_fault && trial_json(proof, &ack, true) &&
      cJSON_IsString(proof_mac) && !strcmp(proof_mac->valuestring, mac_text)) {
    xSemaphoreTake(mutex, portMAX_DELAY);
    if (stand_trial_begin_confirmation(&trial_record, &stand, &ack, pending_firmware,
                                       esp_ota_check_rollback_is_possible(), now_us(), persist_trial, NULL)) {
      bool marked = stand_trial_confirmable(&stand, &trial_record.trial, &ack, now_us()) &&
                     esp_ota_mark_app_valid_cancel_rollback() == ESP_OK;
      int result = stand_trial_finish_confirmation(&trial_record, marked, now_us(), persist_trial, NULL);
      if (result == TRIAL_MARK_CONFIRMED) {
        pending_firmware = false;
      } else if (result == TRIAL_MARK_ROLLBACK) {
        esp_ota_mark_app_invalid_rollback_and_reboot();
      }
    }
    xSemaphoreGive(mutex);
  }
  const cJSON *offer = cJSON_GetObjectItem(root, "firmware_switch");
  const cJSON *ttl = cJSON_GetObjectItem(offer, "ttl");
  int64_t lifetime = cJSON_IsNumber(ttl) && ttl->valuedouble >= 1 && ttl->valuedouble <= 5000000 &&
                     ttl->valuedouble == (int64_t)ttl->valuedouble ? (int64_t)ttl->valuedouble : 0;
  bool needs_restoration = false;
  StandTrial held = {.id = stand.download_seen, .revision = download_revision};
  memcpy(held.mac, mac, sizeof(held.mac));
  memcpy(held.previous_boot, boot_id, sizeof(held.previous_boot));
  memcpy(held.sha256, download_hash, sizeof(held.sha256));
  if (!trial_record.phase && !pending_firmware && !trial_storage_fault &&
      stand_trial_authorization_valid(lifetime, request_start, now_us()) && trial_json(offer, &ack, false)) {
    const esp_partition_t *part = esp_ota_get_next_update_partition(NULL);
    bool verified = download_verified && stand.download_offset == stand.download_size && part &&
                    verify_application(part, stand.download_size, NULL, download_hash);
    xSemaphoreTake(mutex, portMAX_DELAY);
    bool fallback = running_verified && active_slot_recorded();
    bool valid = stand_trial_authorization_valid(lifetime, request_start, now_us()) &&
                 stand_trial_switchable(&stand, &ack, &held, verified, fallback, now_us());
    int preparation = stand_trial_prepare(&trial_record, &ack, running_hash, valid, persist_trial, NULL);
    if (preparation != TRIAL_NOT_PREPARED) {
      bool saved = preparation == TRIAL_PREPARE_SAVED;
      bool eligible = saved && stand_trial_authorization_valid(lifetime, request_start, now_us()) &&
                      stand_trial_switchable(&stand, &ack, &held, verified,
                                                        running_verified && active_slot_recorded(), now_us());
      bool switched = eligible && esp_ota_set_boot_partition(part) == ESP_OK;
      const esp_partition_t *selected = esp_ota_get_boot_partition();
      if (stand_trial_restart_authorized(switched, selected && part && selected->address == part->address,
                                         lifetime, request_start, now_us())) {
        esp_restart();
      } else needs_restoration = true;
    }
    xSemaphoreGive(mutex);
  }
  if (needs_restoration) retry_prepared();
  xSemaphoreGive(download_mutex);
}

static void retry_prepared(void) {
  if (trial_storage_fault || (trial_record.phase != TRIAL_PREPARED && trial_record.phase != TRIAL_RESTORING)) return;
  const esp_partition_t *running = esp_ota_get_running_partition();
  bool previous = running && running_verified && !strcmp(running_hash, trial_record.previous_hash);
  bool target = running && running_verified && !strcmp(running_hash, trial_record.trial.sha256);
  const esp_partition_t *other = target ? esp_ota_get_next_update_partition(NULL) : NULL;
  char other_hash[65] = {0};
  bool other_verified = other && verify_application(other, 0, other_hash, NULL) &&
                        !strcmp(other_hash, trial_record.previous_hash);
  if (trial_record.phase == TRIAL_PREPARED) restoration_marked = false;
  xSemaphoreTake(mutex, portMAX_DELAY);
  for (int step = 0; step < 3; step++) {
    const esp_partition_t *selected = esp_ota_get_boot_partition();
    esp_ota_img_states_t state;
    bool registered = running && esp_ota_get_state_partition(running, &state) == ESP_OK &&
                      (state == ESP_OTA_IMG_NEW || state == ESP_OTA_IMG_PENDING_VERIFY || state == ESP_OTA_IMG_VALID);
    bool selected_running = selected && running && selected->address == running->address && registered;
    int action = stand_trial_restore_step(&trial_record, boot_id, previous, target, other_verified, selected_running,
                                          restoration_marked, persist_trial, NULL, active_slot_recorded());
    if (action == TRIAL_RESTORE_SELECT) {
      if (esp_ota_set_boot_partition(running) != ESP_OK) break;
    } else if (action == TRIAL_RESTORE_MARK) {
      if (esp_ota_mark_app_valid_cancel_rollback() != ESP_OK) break;
      restoration_marked = true;
      pending_firmware = false;
    } else if (action == TRIAL_RESTORE_CLEAR) {
      erase_trial();
      if (!trial_record.phase) restoration_marked = false;
      break;
    } else if (action == TRIAL_RESTORE_RESCUE_PREVIOUS) {
      if (esp_ota_set_boot_partition(other) == ESP_OK) {
        selected = esp_ota_get_boot_partition();
        if (selected && selected->address == other->address) esp_restart();
      }
      break;
    } else break;
  }
  xSemaphoreGive(mutex);
}

typedef struct { uint8_t bytes[4096]; size_t n; bool overflow; } RangeReply;
static esp_err_t range_event(esp_http_client_event_t *event) {
  RangeReply *r = event->user_data;
  if (event->event_id == HTTP_EVENT_ON_DATA) {
    if (event->data_len < 0 || r->n + event->data_len > sizeof(r->bytes)) r->overflow = true;
    else { memcpy(r->bytes + r->n, event->data, event->data_len); r->n += event->data_len; }
  }
  return ESP_OK;
}

/* The show and poll tasks run independently; only successful sequential writes
 * advance the volatile offset. No operation here changes boot selection. */
static void download_task(void *arg) {
  esp_ota_handle_t ota = 0;
  const esp_partition_t *part = NULL;
  uint32_t held = 0;
  esp_http_client_handle_t http = NULL;
  bool http_ipv4 = false;
  static RangeReply reply_buffer;
  RangeReply *r = &reply_buffer;
  for (;;) {
    xSemaphoreTake(download_mutex, portMAX_DELAY);
    uint32_t checking = stand.download_seen;
    uint64_t revision = download_revision;
    bool checking_active = stand.downloading;
    xSemaphoreGive(download_mutex);
    if (checking_active) {
      xSemaphoreTake(mutex, portMAX_DELAY);
      bool visible = stand_can_download(&stand, now_us(), revision);
      xSemaphoreGive(mutex);
      if (!visible) {
        xSemaphoreTake(download_mutex, portMAX_DELAY);
        if (stand.download_seen == checking) {
          stand_download_cancel(&stand, checking);
          download_failed = true;
          download_error = "Show is no longer visible";
        }
        xSemaphoreGive(download_mutex);
      }
    }
    xSemaphoreTake(download_mutex, portMAX_DELAY);
    int64_t now = now_us();
    if (stand_download_expire(&stand, now)) {
      download_failed = true;
      download_error = "Download timed out";
    }
    uint32_t id = stand.download_seen, offset = stand.download_offset, size = stand.download_size;
    bool active = stand.downloading;
    if (held && (!active || held != id)) {
      esp_ota_abort(ota);
      held = 0;
    }
    if (active && !held) {
      part = esp_ota_get_next_update_partition(NULL);
      if (!part || esp_ota_begin(part, OTA_WITH_SEQUENTIAL_WRITES, &ota) != ESP_OK) {
        stand.downloading = false;
        download_failed = true;
        download_error = "Cannot open inactive slot";
        active = false;
      } else held = id;
    }
    uint32_t counter = active ? ++range_counter : 0;
    xSemaphoreGive(download_mutex);
    if (!active) {
      if (http) { esp_http_client_cleanup(http); http = NULL; }
      vTaskDelay(pdMS_TO_TICKS(250));
      continue;
    }
    xSemaphoreTake(mutex, portMAX_DELAY);
    bool ipv4 = stand.ipv4;
    xSemaphoreGive(mutex);
    if (http && ipv4 != http_ipv4) { esp_http_client_cleanup(http); http = NULL; }
    if (!http) {
      esp_http_client_config_t config = {.url = MANAGER_RANGE_URL, .method = HTTP_METHOD_POST,
          .cert_pem = manager_roots_start, .timeout_ms = 10000,
          .event_handler = range_event, .user_data = r,
          .disable_auto_redirect = true,
          .addr_type = ipv4 ? HTTP_ADDR_TYPE_UNSPEC : HTTP_ADDR_TYPE_INET6};
      http = esp_http_client_init(&config);
      http_ipv4 = ipv4;
      if (http) esp_http_client_set_header(http, "Content-Type", "application/json");
    }
    uint32_t length = size - offset < 4096 ? size - offset : 4096;
    char body[256], signature[65]; uint8_t digest[32];
    int n = snprintf(body, sizeof(body), "{\"mac\":\"%02x%02x%02x%02x%02x%02x\","
        "\"boot_id\":\"%s\",\"id\":%" PRIu32 ",\"counter\":%" PRIu32
        ",\"offset\":%" PRIu32 ",\"length\":%" PRIu32 "}",
        mac[0], mac[1], mac[2], mac[3], mac[4], mac[5], boot_id, id, counter, offset, length);
    mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), key, sizeof(key),
                    (const uint8_t *)body, n, digest);
    hex32(digest, signature);
    r->n = 0; r->overflow = false;
    esp_err_t err = ESP_FAIL;
    if (http) {
      esp_http_client_set_header(http, "X-Stand-Signature", signature);
      esp_http_client_set_post_field(http, body, n);
      err = esp_http_client_perform(http);
    }
    int code = err == ESP_OK ? esp_http_client_get_status_code(http) : 0;
    if (err != ESP_OK && http) { esp_http_client_cleanup(http); http = NULL; }
    xSemaphoreTake(mutex, portMAX_DELAY);
    bool visible = stand_can_download(&stand, now_us(), revision);
    xSemaphoreGive(mutex);
    xSemaphoreTake(download_mutex, portMAX_DELAY);
    if (!visible && stand.downloading && stand.download_seen == id) {
      stand_download_cancel(&stand, id);
      download_failed = true;
      download_error = "Show is no longer visible";
    }
    if (stand.downloading && stand.download_seen == id && stand.download_offset == offset &&
        err == ESP_OK && code == 200 && !r->overflow && r->n == length) {
      if (esp_ota_write(ota, r->bytes, length) != ESP_OK ||
          !stand_download_chunk(&stand, id, offset, length, now_us())) {
        stand.downloading = false;
        download_failed = true;
        download_error = "Flash write failed or download timed out";
      }
    }
    bool complete = stand.downloading && stand.download_seen == id && stand.download_offset == size;
    char expected_hash[65];
    if (complete) memcpy(expected_hash, download_hash, sizeof(expected_hash));
    xSemaphoreGive(download_mutex);
    if (complete) {
      bool valid = esp_ota_end(ota) == ESP_OK;
      held = 0;
      valid = valid && verify_application(part, size, NULL, expected_hash);
      xSemaphoreTake(download_mutex, portMAX_DELAY);
      if (stand.downloading && stand.download_seen == id) {
        download_verified = valid;
        download_failed = !download_verified;
        download_error = valid ? NULL : "Image verification failed";
        stand.downloading = false;
      }
      xSemaphoreGive(download_mutex);
    }
    if (err != ESP_OK || code != 200) vTaskDelay(pdMS_TO_TICKS(2000));
    else vTaskDelay(1);
  }
}
#endif

void app_main(void) {
#if CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT
  ESP_LOGI("firmware", "PP-USB-RECOVERY-PROTOCOL-4");
  running_verified = verify_application(esp_ota_get_running_partition(), 0, running_hash, NULL);
  if (running_verified)
    ESP_LOGI("firmware", "Running application signature verified");
  else
    ESP_LOGE("firmware", "Application verification failed; recover over USB");
#endif
  ESP_ERROR_CHECK(nvs_flash_init());
  ESP_ERROR_CHECK(nvs_open("fleet", NVS_READWRITE, &store));
  wifi_setup_load(store, &network);
  load_release("newest", &released, &released_start);
  load_release("previous", &previous, &previous_start);
  if (!released.n)
    load("released", &released); /* stored by older firmware, start time 0 */
  nvs_get_u8(store, "level", &level);
  mutex = xSemaphoreCreateMutex();
#if CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT
  download_mutex = xSemaphoreCreateMutex();
#endif
  snprintf(boot_id, sizeof(boot_id), "%08" PRIx32 "%08" PRIx32, esp_random(), esp_random());
  ESP_ERROR_CHECK(esp_netif_init());
  ESP_ERROR_CHECK(esp_event_loop_create_default());
  wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
  ESP_ERROR_CHECK(esp_wifi_init(&init));
  ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
  ESP_ERROR_CHECK(esp_wifi_get_mac(WIFI_IF_STA, mac));
  stand_init(&stand, mac);
  stand_set_level(&stand, level);
  /* A stand number the Manager sent wins over the identity record's. Without
   * a valid record the stand has no key, so the offline animation shows red. */
  uint16_t provisioned = 0, number = 0;
  has_key = load_provisioning(&provisioned);
  nvs_get_u16(store, "number", &number);
  stand_boot_identity(&stand, provisioned, has_key, number, now_us());
  char device_name[32];
  wifi_device_name(mac, device_name);
  /* The bootloader marks a new trial image pending until it is confirmed. */
  esp_ota_img_states_t state;
  esp_err_t slot_state = esp_ota_get_state_partition(esp_ota_get_running_partition(), &state);
  if (slot_state == ESP_OK && state == ESP_OTA_IMG_PENDING_VERIFY)
    pending_firmware = true;
#if CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT
  uint8_t usb_trial[USB_TRIAL_MARKER_SIZE];
  const esp_partition_t *usb_running = esp_ota_get_running_partition();
  const esp_partition_t *usb_selected = esp_ota_get_boot_partition();
  if (esp_flash_read(NULL, usb_trial, USB_TRIAL_MARKER_OFFSET, sizeof(usb_trial)) != ESP_OK) {
    trial_storage_fault = true;
  } else {
    uint8_t receipt[USB_TRIAL_RECEIPT_SIZE];
    size_t receipt_size = sizeof(receipt);
    esp_err_t receipt_status = (usb_trial[0] == 0 || usb_trial[0] == 0xff) ? ESP_ERR_NVS_NOT_FOUND :
                               nvs_get_blob(store, "usb_done", receipt, &receipt_size);
    bool receipt_match = receipt_status == ESP_OK &&
                         stand_usb_receipt_matches(usb_trial, sizeof(usb_trial), receipt, receipt_size);
    if ((receipt_status != ESP_OK && receipt_status != ESP_ERR_NVS_NOT_FOUND) ||
        stand_usb_trial_bootstrap_v4(usb_trial, sizeof(usb_trial), running_verified, running_hash,
                                    (slot_state == ESP_ERR_NOT_FOUND || (slot_state == ESP_OK && state == ESP_OTA_IMG_VALID)) &&
                                        usb_selectors_initial() && usb_selected && usb_running &&
                                        usb_selected->address == usb_running->address,
                                    usb_running && usb_running->subtype == ESP_PARTITION_SUBTYPE_APP_OTA_0,
                                    receipt_match, receipt_match && usb_trial_keys_absent(),
                                    clear_usb_trial_key, save_usb_receipt, commit_usb_trial, consume_usb_trial, NULL) == USB_TRIAL_BLOCKED)
      trial_storage_fault = true;
  }
  size_t trial_size = sizeof(trial_record);
  esp_err_t trial_status = nvs_get_blob(store, "fw_trial", &trial_record, &trial_size);
  if (trial_status == ESP_ERR_NVS_NOT_FOUND) {
    memset(&trial_record, 0, sizeof(trial_record));
  } else if (trial_status != ESP_OK || trial_size != sizeof(trial_record) || trial_record.version != 1 ||
             trial_record.phase < TRIAL_PREPARED || trial_record.phase > TRIAL_RESTORING ||
             !trial_record.trial.id || !trial_record.trial.revision ||
             memcmp(trial_record.trial.mac, mac, sizeof(mac)) ||
             !trial_record.trial.previous_boot[0] ||
             !memchr(trial_record.trial.previous_boot, 0, sizeof(trial_record.trial.previous_boot)) ||
             !memchr(trial_record.trial.boot, 0, sizeof(trial_record.trial.boot)) ||
             trial_record.trial.sha256[64] || trial_record.previous_hash[64]) {
    trial_storage_fault = true;
    memset(&trial_record, 0, sizeof(trial_record));
  }
  reconcile_trial();
  retry_prepared();
  /* The USB upgrader erases both selectors; register the already-running,
   * verified slot before it can serve as the fallback for a network update. */
  char seed[65] = {0};
  size_t seed_size = sizeof(seed);
  esp_err_t seed_status = nvs_get_str(store, "ota_seed", seed, &seed_size);
  if (seed_status != ESP_ERR_NVS_NOT_FOUND && !trial_storage_fault) {
    bool ours = seed_status == ESP_OK && seed_size == sizeof(seed) && running_verified &&
                !strcmp(seed, running_hash) && !trial_record.phase;
    if (ours && pending_firmware && esp_ota_mark_app_valid_cancel_rollback() == ESP_OK) {
      pending_firmware = false;
      slot_state = ESP_OK;
      state = ESP_OTA_IMG_VALID;
    }
    if (!ours || pending_firmware) {
      trial_storage_fault = true;
    } else if (slot_state == ESP_OK && state == ESP_OTA_IMG_VALID) {
      if (nvs_erase_key(store, "ota_seed") != ESP_OK || nvs_commit(store) != ESP_OK)
        trial_storage_fault = true;
    } else if (slot_state != ESP_ERR_NOT_FOUND) {
      trial_storage_fault = true;
    }
  }
  const esp_partition_t *selected = esp_ota_get_boot_partition();
  const esp_partition_t *running = esp_ota_get_running_partition();
  if (!trial_storage_fault && !trial_record.phase && running_verified && slot_state == ESP_ERR_NOT_FOUND &&
      selected && running && selected->address == running->address) {
    if (nvs_set_str(store, "ota_seed", running_hash) != ESP_OK || nvs_commit(store) != ESP_OK ||
        esp_ota_set_boot_partition(running) != ESP_OK || esp_ota_mark_app_valid_cancel_rollback() != ESP_OK ||
        nvs_erase_key(store, "ota_seed") != ESP_OK || nvs_commit(store) != ESP_OK) {
      trial_storage_fault = true;
      ESP_LOGE("firmware", "Cannot register the running fallback; network update disabled");
    }
  }
#endif
  /* A request left by older firmware is dropped under the same rules as
   * the gesture: the hotspot's 10-minute reboot would roll back an image
   * on trial, which never reaches its check while the hotspot runs. */
  bool setup = wifi_setup_requested(store) && has_key && !pending_firmware;
  rmt_tx_channel_config_t tx = {.gpio_num = 3,
                                .clk_src = RMT_CLK_SRC_DEFAULT,
                                .resolution_hz = 20000000,
                                .mem_block_symbols = 48,
                                .trans_queue_depth = 1};
  ESP_ERROR_CHECK(rmt_new_tx_channel(&tx, &channel));
  rmt_bytes_encoder_config_t bytes = {
      .bit0 = {.level0 = 1, .duration0 = 6, .duration1 = 19},
      .bit1 = {.level0 = 1, .duration0 = 12, .duration1 = 13},
      .flags.msb_first = 1};
  ESP_ERROR_CHECK(rmt_new_bytes_encoder(&bytes, &encoder));
  ESP_ERROR_CHECK(rmt_enable(channel));
  if (setup) {
    /* The show stops and the strip holds the stand number until the
     * hotspot reboots the stand. */
    stand_hotspot(&stand);
    xTaskCreate(render, "show", 6144, NULL, 5, NULL);
    wifi_setup_run(store, key, device_name);
  }
  station = esp_netif_create_default_wifi_sta();
  ESP_ERROR_CHECK(esp_netif_set_hostname(station, device_name));
  gpio_config_t boot_button = {.pin_bit_mask = 1ULL << GPIO_NUM_9,
                               .mode = GPIO_MODE_INPUT,
                               .pull_up_en = GPIO_PULLUP_ENABLE};
  ESP_ERROR_CHECK(gpio_config(&boot_button));
  ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID,
                                             wifi_event, NULL));
  ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, ESP_EVENT_ANY_ID,
                                             wifi_event, NULL));
  ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
  ESP_ERROR_CHECK(esp_wifi_start());
  ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));
  stand_wifi_init(&wifi, network.ssid[0] != 0, now_us());
  if (released.n)
    play_stored();
  xTaskCreate(render, "show", 6144, NULL, 5, NULL);
  xTaskCreate(network_task, "network", 4096, NULL, 3, NULL);
  /* TLS needs the room. */
#if CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT
  download_available = xTaskCreate(download_task, "download", 8192, NULL, 3, NULL) == pdPASS;
#endif
  xTaskCreate(poll_task, "poll", 8192, NULL, 4, NULL);
}
