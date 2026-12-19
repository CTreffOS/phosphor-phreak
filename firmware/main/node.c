/* ESP-IDF shell: Wi-Fi, HTTP, NVS, the LED driver and the FreeRTOS tasks. The
 * stand's decisions live in the stand logic core (stand.h); this file only
 * forwards events into it and sends its frames to the strip. */
#include <inttypes.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include "driver/rmt_tx.h"
#include "driver/gpio.h"
#include "esp_app_desc.h"
#include "esp_event.h"
#include "esp_http_server.h"
#include "esp_netif.h"
#include "esp_ota_ops.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "lwip/sockets.h"
#include "mbedtls/aes.h"
#include "mbedtls/md.h"
#include "mbedtls/sha256.h"
#include "nvs_flash.h"
#include "engine.h"
#include "stand.h"
#include "wifi_setup.h"

enum { PORT = 40403, TRIAL_MS = 120000 };
typedef struct {
  uint16_t n;
  uint8_t b[STAND_MAX_SHOW];
} Show;
static Stand stand;
/* The newest release and the one before it, each stored with its start time
 * (Manager µs), so a reboot before the newest starts plays the previous one. */
static Show released, previous, stage;
static int64_t released_start, previous_start;
static uint8_t mac[6];
static uint64_t setting, live_revision;
static int64_t trial_until;
static uint8_t level = 25;
static bool trial;
static atomic_bool online, scanning, connecting;
static atomic_bool pending_firmware;
static char token[33], boot_id[17], build_id[65], live_hash[65] = "-";
static nvs_handle_t store;
/* Until ticket 14: no built-in network; a network stored by older firmware
 * in NVS keeps working. */
static network_settings_t network;
/* The fleet key left the firmware. Until ticket 14 removes the HTTP endpoints
 * and the UDP status, they are keyed with a random value per boot, so nothing
 * can authenticate to them. */
static uint8_t key[32];
static SemaphoreHandle_t mutex;
static rmt_channel_handle_t channel;
static rmt_encoder_handle_t encoder;
static int64_t now_us(void) { return esp_timer_get_time(); }
static int64_t now_ms(void) { return now_us() / 1000; }
static uint64_t rev(const Show *s) {
  uint64_t v = 0;
  if (s->n >= 12)
    memcpy(&v, s->b + 4, 8);
  return v;
}
static void hex(const uint8_t *p, size_t n, char *s) {
  for (size_t i = 0; i < n; i++)
    sprintf(s + i * 2, "%02x", p[i]);
}
static void sign(const void *p, size_t n, uint8_t out[32]) {
  mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), key, 32, p, n,
                  out);
}
static bool equal(const void *a, const void *b, size_t n) {
  const uint8_t *x = a, *y = b;
  unsigned diff = 0;
  for (size_t i = 0; i < n; i++)
    diff |= x[i] ^ y[i];
  return diff == 0;
}
static void renew(void) {
  uint8_t b[16];
  esp_fill_random(b, 16);
  hex(b, 16, token);
}
static bool save(const char *k, Show *s) {
  return nvs_set_blob(store, k, s->b, s->n) == ESP_OK &&
         nvs_commit(store) == ESP_OK;
}
static void load(const char *k, Show *s) {
  size_t n = STAND_MAX_SHOW;
  if (nvs_get_blob(store, k, s->b, &n) == ESP_OK && pp_length(s->b, n))
    s->n = n;
}
/* A release record: its start time, then the PP01, written as one blob so
 * the two can't disagree after a failed write or a power cut. */
static uint8_t record[8 + STAND_MAX_SHOW];
static bool save_release(const char *k, const Show *s, int64_t start) {
  memcpy(record, &start, 8);
  memcpy(record + 8, s->b, s->n);
  return nvs_set_blob(store, k, record, 8 + s->n) == ESP_OK &&
         nvs_commit(store) == ESP_OK;
}
static void load_release(const char *k, Show *s, int64_t *start) {
  size_t n = sizeof(record);
  if (nvs_get_blob(store, k, record, &n) != ESP_OK || n <= 8 ||
      !pp_length(record + 8, n - 8))
    return;
  memcpy(start, record, 8);
  memcpy(s->b, record + 8, n - 8);
  s->n = n - 8;
}
/* Hand a show to the core, to play from `start` (Manager µs). */
static bool play(const Show *s, int64_t start) {
  int64_t t = now_us();
  if (!stand_release(&stand, s->b, s->n, start, t))
    return false;
  live_revision = rev(s);
  uint8_t h[32];
  mbedtls_sha256(s->b, s->n, h, 0);
  hex(h, 32, live_hash);
  return true;
}
/* Hand the stored releases to the core: the previous one first, so it plays
 * until the newest one's start time. */
static void play_stored(void) {
  if (previous.n)
    play(&previous, previous_start);
  play(&released, released_start);
}
/* Until the Manager sends start times (ticket 15), a pushed release starts
 * now by the stand's clock. The one it replaces is kept as the previous. */
static bool release_show(Show *s) {
  int64_t start = stand_manager_time(&stand, now_us());
  if (rev(s) <= rev(&released) ||
      (released.n && !save_release("previous", &released, released_start)) ||
      !save_release("newest", s, start))
    return false;
  previous = released;
  previous_start = released_start;
  released = *s;
  released_start = start;
  trial = false;
  play(&released, released_start);
  return true;
}
static void resume(void) {
  trial = false;
  if (released.n)
    play_stored();
  else {
    stand_stop(&stand);
    live_revision = 0;
    strcpy(live_hash, "-");
  }
}
static void brightness(uint64_t v, uint8_t b) {
  if (v <= setting || b > 100)
    return;
  if (nvs_set_u64(store, "setting", v) == ESP_OK &&
      nvs_set_u8(store, "level", b) == ESP_OK && nvs_commit(store) == ESP_OK) {
    level = b;
    setting = v;
    stand_set_level(&stand, b);
  }
}
static bool playing(void) {
  StandPollFields f;
  stand_poll_fields(&stand, now_us(), &f);
  return f.playing && !trial;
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
    if (trial && now_ms() >= trial_until)
      resume();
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
/* Until ticket 14 brings 40C3, the only network is the stored one. */
static void set_online(bool on) {
  online = on;
  connecting = false;
  xSemaphoreTake(mutex, portMAX_DELAY);
  stand_network(&stand, on ? STAND_NETWORK_TEST : STAND_NETWORK_NONE);
  xSemaphoreGive(mutex);
}
static void wifi_event(void *a, esp_event_base_t base, int32_t id, void *d) {
  if (base == IP_EVENT)
    set_online(true);
  else if (id == WIFI_EVENT_STA_DISCONNECTED)
    set_online(false);
  else if (id == WIFI_EVENT_SCAN_DONE) {
    wifi_ap_record_t ap;
    uint16_t count = 1;
    if (esp_wifi_scan_get_ap_records(&count, &ap) == ESP_OK && count &&
        ap.primary == network.channel) {
      wifi_config_t cfg = {0};
      memcpy(cfg.sta.ssid, network.ssid, strlen(network.ssid));
      memcpy(cfg.sta.password, network.password, strlen(network.password));
      cfg.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
      cfg.sta.bssid_set = true;
      memcpy(cfg.sta.bssid, ap.bssid, 6);
      cfg.sta.channel = network.channel;
      esp_wifi_set_config(WIFI_IF_STA, &cfg);
      connecting = esp_wifi_connect() == ESP_OK;
    }
    scanning = false;
  }
}
static void announce(void *arg) {
  int fd = socket(AF_INET, SOCK_DGRAM, 0), yes = 1;
  setsockopt(fd, SOL_SOCKET, SO_BROADCAST, &yes, sizeof(yes));
  struct sockaddr_in to = {.sin_family = AF_INET,
                           .sin_port = htons(PORT),
                           .sin_addr.s_addr = INADDR_BROADCAST};
  int64_t scan = 0;
  for (;;) {
    if (pending_firmware && now_ms() > 120000)
      esp_ota_mark_app_invalid_rollback_and_reboot();
    if (online)
      wifi_setup_confirm(store,&network);
    /* Until ticket 16 brings the BOOT hotspot for the test network, neither the
     * BOOT gesture nor a missing network opens the old setup hotspot: its
     * password came from the fleet key, so nobody could join it. */
    if (network.ssid[0] && !online && !connecting && !scanning && now_ms() > scan) {
      wifi_scan_config_t cfg = {.ssid = (uint8_t *)network.ssid, .channel = network.channel};
      scanning = esp_wifi_scan_start(&cfg, false) == ESP_OK;
      scan = now_ms() + 10000;
    }
    if (online) {
      char id[13], msg[512], tag[65];
      uint8_t h[32];
      hex(mac, 6, id);
      xSemaphoreTake(mutex, portMAX_DELAY);
      int n = snprintf(msg, sizeof(msg),
                       "PP1 %s %s %" PRIu64 " %" PRIu64 " %" PRIu64
                       " %d %u %s %" PRIu64 " 0 %s %s %s",
                       id, esp_app_get_description()->version,
                       live_revision, rev(&released), rev(&stage),
                       playing(), level, token, setting, boot_id, build_id,
                       live_hash);
      xSemaphoreGive(mutex);
      sign(msg, n, h);
      hex(h, 32, tag);
      snprintf(msg + n, sizeof(msg) - n, " %s", tag);
      sendto(fd, msg, strlen(msg), 0, (void *)&to, sizeof(to));
    }
    vTaskDelay(pdMS_TO_TICKS(1000));
  }
}
static esp_err_t command(httpd_req_t *r) {
  char auth[65], hash[65], challenge[33], text[192], expected[65];
  uint8_t h[32];
  bool ota = !strcmp(r->uri, "/ota");
  if (r->content_len > (ota ? 0x1e0000 : STAND_MAX_SHOW) ||
      httpd_req_get_hdr_value_str(r, "X-Token", challenge, sizeof(challenge)) !=
          ESP_OK ||
      httpd_req_get_hdr_value_str(r, "X-Hash", hash, sizeof(hash)) != ESP_OK ||
      httpd_req_get_hdr_value_str(r, "X-Auth", auth, sizeof(auth)) != ESP_OK)
    goto denied;
  snprintf(text, sizeof(text), "%.32s %.16s %.64s", challenge, r->uri, hash);
  sign(text, strlen(text), h);
  hex(h, 32, expected);
  xSemaphoreTake(mutex, portMAX_DELAY);
  bool ok = equal(expected, auth, 64) && !strcmp(challenge, token);
  if (ok)
    renew();
  xSemaphoreGive(mutex);
  if (!ok)
    goto denied;
  Show body = {0};
  size_t left = r->content_len;
  esp_ota_handle_t handle = 0;
  const esp_partition_t *part = esp_ota_get_next_update_partition(NULL);
  if (ota && (!left || !part || esp_ota_begin(part, left, &handle) != ESP_OK))
    goto failed;
  mbedtls_aes_context aes;
  size_t block = 0;
  uint8_t counter[16] = {0}, stream[16] = {0};
  mbedtls_aes_init(&aes);
  if (ota) {
    snprintf(text, sizeof(text), "ota-encryption %.32s", challenge);
    sign(text, strlen(text), h);
    mbedtls_aes_setkey_enc(&aes, h, 256);
  }
  mbedtls_sha256_context ctx;
  mbedtls_sha256_init(&ctx);
  mbedtls_sha256_starts(&ctx, 0);
  while (left) {
    char buf[1024];
    int n = httpd_req_recv(r, buf, left < sizeof(buf) ? left : sizeof(buf));
    if (n <= 0 ||
        (ota && (mbedtls_aes_crypt_ctr(&aes, n, &block, counter, stream,
                                       (uint8_t *)buf, (uint8_t *)buf) != 0 ||
                 esp_ota_write(handle, buf, n) != ESP_OK))) {
      ok = false;
      break;
    }
    mbedtls_sha256_update(&ctx, (const uint8_t *)buf, n);
    if (!ota) {
      memcpy(body.b + body.n, buf, n);
      body.n += n;
    }
    left -= n;
  }
  mbedtls_aes_free(&aes);
  mbedtls_sha256_finish(&ctx, h);
  mbedtls_sha256_free(&ctx);
  hex(h, 32, expected);
  if (!ok || strcmp(hash, expected)) {
    if (ota)
      esp_ota_abort(handle);
    goto failed;
  }
  if (ota) {
    if (esp_ota_end(handle) != ESP_OK ||
        esp_ota_set_boot_partition(part) != ESP_OK)
      goto failed;
    httpd_resp_sendstr(r, "Restarting");
    vTaskDelay(pdMS_TO_TICKS(150));
    esp_restart();
  }
  xSemaphoreTake(mutex, portMAX_DELAY);
  if (!strcmp(r->uri, "/stage")) {
    ok = rev(&body) > rev(&released) && pp_length(body.b, body.n) &&
         save("stage", &body);
    if (ok)
      stage = body;
  } else if (!strcmp(r->uri, "/release")) {
    ok = body.n == 8 && !memcmp(stage.b + 4, body.b, 8) &&
         (rev(&released) == rev(&stage) || release_show(&stage));
  } else if (!strcmp(r->uri, "/identify"))
    stand_identify(&stand, now_us());
  else if (!strcmp(r->uri, "/test")) {
    ok = body.n == 8 && stage.n && !memcmp(stage.b + 4, body.b, 8);
    /* Test mode plays the staged show from its beginning, now. */
    ok = ok && play(&stage, stand_manager_time(&stand, now_us()));
    if (ok) {
      trial = true;
      trial_until = now_ms() + TRIAL_MS;
    }
  } else if (!strcmp(r->uri, "/resume")) {
    resume();
  } else if (!strcmp(r->uri, "/confirm")) {
    ok = body.n == 32 &&
         equal(body.b, esp_app_get_description()->app_elf_sha256, 32) &&
         playing() &&
         esp_ota_mark_app_valid_cancel_rollback() == ESP_OK;
    if (ok)
      pending_firmware = false;
  } else if (!strcmp(r->uri, "/level") && body.n == 9) {
    uint64_t v;
    memcpy(&v, body.b, 8);
    brightness(v, body.b[8]);
    ok = setting == v;
  } else
    ok = false;
  xSemaphoreGive(mutex);
  if (!ok)
    goto failed;
  httpd_resp_sendstr(r, hash);
  return ESP_OK;
denied:
  httpd_resp_set_status(r, "403 Forbidden");
  return httpd_resp_sendstr(r, "Refresh device status.");
failed:
  httpd_resp_set_status(r, "409 Conflict");
  return httpd_resp_sendstr(r, "Update rejected.");
}
void app_main(void) {
  esp_fill_random(key, sizeof(key));
  ESP_ERROR_CHECK(nvs_flash_init());
  ESP_ERROR_CHECK(nvs_open("fleet", NVS_READWRITE, &store));
  wifi_setup_load(store,&network);
  load_release("newest", &released, &released_start);
  load_release("previous", &previous, &previous_start);
  if (!released.n)
    load("released", &released); /* stored by older firmware, start time 0 */
  load("stage", &stage);
  nvs_get_u8(store, "level", &level);
  nvs_get_u64(store, "setting", &setting);
  hex(esp_app_get_description()->app_elf_sha256, 32, build_id);
  mutex = xSemaphoreCreateMutex();
  ESP_ERROR_CHECK(esp_netif_init());
  ESP_ERROR_CHECK(esp_event_loop_create_default());
  wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
  ESP_ERROR_CHECK(esp_wifi_init(&init));
  ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
  ESP_ERROR_CHECK(esp_wifi_get_mac(WIFI_IF_STA,mac));
  stand_init(&stand, mac);
  stand_set_level(&stand, level);
  /* A stand number the Manager sent wins over the identity record's. Until
   * ticket 14 reads that record, the stand has no key, so the offline
   * animation shows red. */
  uint16_t number = 0;
  nvs_get_u16(store, "number", &number);
  stand_boot_identity(&stand, /* provisioned */ 0, /* has_key */ false, number,
                      now_us());
  char device_name[32];
  wifi_device_name(mac,device_name);
  wifi_setup_requested(store); /* clears a request left by older firmware; see above */
  esp_netif_t *station = esp_netif_create_default_wifi_sta();
  ESP_ERROR_CHECK(esp_netif_set_hostname(station,device_name));
  gpio_config_t boot_button={.pin_bit_mask=1ULL<<GPIO_NUM_9,.mode=GPIO_MODE_INPUT,
                             .pull_up_en=GPIO_PULLUP_ENABLE};
  ESP_ERROR_CHECK(gpio_config(&boot_button));
  esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, wifi_event, NULL);
  esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, wifi_event, NULL);
  ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
  ESP_ERROR_CHECK(esp_wifi_start());
  renew();
  uint8_t session[8];
  esp_fill_random(session, sizeof(session));
  hex(session, sizeof(session), boot_id);
  ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));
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
  httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
  cfg.max_uri_handlers = 8;
  cfg.stack_size = 8192 + sizeof(Show);
  httpd_handle_t server = NULL;
  ESP_ERROR_CHECK(httpd_start(&server, &cfg));
  const char *paths[] = {"/stage",  "/release", "/identify", "/test",
                         "/resume", "/level",   "/ota",      "/confirm"};
  for (size_t i = 0; i < sizeof(paths) / sizeof(paths[0]); i++) {
    httpd_uri_t u = {.uri = paths[i], .method = HTTP_POST, .handler = command};
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &u));
  }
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
  xTaskCreate(announce, "presence", 4096, NULL, 3, NULL);
}
