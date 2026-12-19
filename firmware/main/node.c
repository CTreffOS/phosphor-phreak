/* ESP-IDF shell: Wi-Fi, NVS, the identity partition, the LED driver and the
 * FreeRTOS tasks. The stand's decisions live in the stand logic core
 * (stand.h); this file only forwards events into it and sends its frames to
 * the strip. Nothing listens for inbound traffic. */
#include <stdatomic.h>
#include <string.h>
#include "driver/rmt_tx.h"
#include "driver/gpio.h"
#include "esp_eap_client.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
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

/* After a disconnect, wait this long before joining again; give one attempt
 * this long before starting another. */
enum { REJOIN_US = 2000000, ATTEMPT_US = 15000000 };
/* A firmware image on trial that isn't confirmed this long after boot rolls
 * back. */
enum { TRIAL_US = 120000000 };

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
static bool global_ipv6(void) {
  esp_ip6_addr_t a[CONFIG_LWIP_IPV6_NUM_ADDRESSES];
  int n = associated ? esp_netif_get_all_ip6(station, a) : 0;
  for (int i = 0; i < n; i++)
    if (esp_netif_ip6_get_addr_type(&a[i]) == ESP_IP6_ADDR_IS_GLOBAL)
      return true;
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
  for (;;) {
    int64_t t = now_us();
    if (pending_firmware && t > TRIAL_US)
      esp_ota_mark_app_invalid_rollback_and_reboot();
    if (dropped) {
      dropped = false;
      join_at = t + REJOIN_US;
    }
    bool ipv4 = has_ipv4, ipv6 = global_ipv6(), online = ipv4 || ipv6;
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
/* The identity record: the provisioned stand number and the stand's key, or
 * false if the partition is missing or holds no valid record. */
static bool read_identity(uint16_t *number) {
  uint8_t rec[STAND_IDENTITY_RECORD];
  const esp_partition_t *part = esp_partition_find_first(
      ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_ANY, "identity");
  return part && esp_partition_read(part, 0, rec, sizeof(rec)) == ESP_OK &&
         stand_identity(rec, sizeof(rec), number, key);
}
void app_main(void) {
  ESP_ERROR_CHECK(nvs_flash_init());
  ESP_ERROR_CHECK(nvs_open("fleet", NVS_READWRITE, &store));
  wifi_setup_load(store, &network);
  load_release("newest", &released, &released_start);
  load_release("previous", &previous, &previous_start);
  if (!released.n)
    load("released", &released); /* stored by older firmware, start time 0 */
  nvs_get_u8(store, "level", &level);
  mutex = xSemaphoreCreateMutex();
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
  bool has_key = read_identity(&provisioned);
  nvs_get_u16(store, "number", &number);
  stand_boot_identity(&stand, provisioned, has_key, number, now_us());
  char device_name[32];
  wifi_device_name(mac, device_name);
  wifi_setup_requested(store); /* clears a request left by older firmware */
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
  if (released.n)
    play_stored();
  /* The rollback check (TRIAL_US). Nothing installs an image on trial in
   * stage 1. */
  esp_ota_img_states_t state;
  if (esp_ota_get_state_partition(esp_ota_get_running_partition(), &state) ==
          ESP_OK &&
      state == ESP_OTA_IMG_PENDING_VERIFY) {
    if (esp_ota_check_rollback_is_possible())
      pending_firmware = true;
    else
      ESP_ERROR_CHECK(esp_ota_mark_app_valid_cancel_rollback());
  }
  xTaskCreate(render, "show", 6144, NULL, 5, NULL);
  xTaskCreate(network_task, "network", 4096, NULL, 3, NULL);
}
