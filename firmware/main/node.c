#include <inttypes.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef ESP_PLATFORM
#include "driver/rmt_tx.h"
#include "driver/gpio.h"
#include "wifi_setup.h"
#include "esp_app_desc.h"
#include "esp_event.h"
#include "esp_http_server.h"
#include "esp_netif.h"
#include "esp_now.h"
#include "esp_ota_ops.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "lwip/sockets.h"
#include "mbedtls/aes.h"
#include "mbedtls/md.h"
#include "mbedtls/sha256.h"
#include "nvs_flash.h"
#include "provision.h"
#endif

enum { MAX_PLACES = UINT8_MAX, MAX_CUES = 32, SHOW_HEADER = 14,
       PLACE_BYTES = 8, CUE_BYTES = 13,
       MAX_SHOW = SHOW_HEADER + PLACE_BYTES * MAX_PLACES + CUE_BYTES * MAX_CUES,
       CHUNK = 150, RX_CAPACITY = 24, RX_PER_TICK = 12, PORT = 40403 };
_Static_assert((MAX_SHOW + CHUNK - 1) / CHUNK < 32, "Show must fit chunk bitmap");
typedef struct {
  uint16_t n;
  uint8_t b[MAX_SHOW];
} Show;
typedef struct __attribute__((packed)) {
  uint8_t magic[3], kind, mac[6], target[6];
  uint64_t revision, published, setting, boot, serial, challenge;
  uint32_t phase;
  uint16_t size, offset;
  uint8_t level, running, data[CHUNK], tag[16];
} Packet;
_Static_assert(sizeof(Packet) <= ESP_NOW_MAX_DATA_LEN,
               "Packet must fit legacy ESP-NOW frames");
extern uint32_t pp_length(const uint8_t *, size_t);
extern void pp_color(const uint8_t *, size_t, uint8_t, uint8_t, uint32_t,
                     uint8_t *);
static Show live, released, stage, transfer;
static uint8_t mac[6], all[6] = {255, 255, 255, 255, 255, 255}, leader[6],
                       source[6];
static uint64_t wanted, setting;
static uint64_t session, serial;
typedef struct {
  uint8_t mac[6];
  uint64_t boot, last_serial, challenge;
  int64_t seen, asked;
} Peer;
static Peer peers[MAX_PLACES];
static uint32_t seen_bits, duration, phase, next_switch;
static int64_t leader_until, identify_until, fade_start, trial_until, next_beacon;
static uint32_t seek_phase;
static int64_t seek_at;
static int32_t correction;
static uint8_t level = 25;
static bool playing, switching, trial, incompatible;
static bool solo_clock;
static int64_t solo_start_at;
static atomic_bool online, scanning, connecting;
static atomic_bool pending_firmware;
static char token[33], boot_id[17], build_id[65], live_hash[65] = "-";
#ifdef ESP_PLATFORM
static nvs_handle_t store;
static network_settings_t network = {.ssid=AP_SSID,.password=AP_PASS,.channel=CHANNEL};
static SemaphoreHandle_t mutex;
static QueueHandle_t packets;
static rmt_channel_handle_t channel;
static rmt_encoder_handle_t encoder;
static int64_t now(void) { return esp_timer_get_time() / 1000; }
#endif
static uint64_t rev(const Show *s) {
  uint64_t v = 0;
  if (s->n >= SHOW_HEADER)
    memcpy(&v, s->b + 4, 8);
  return v;
}
static void hex(const uint8_t *p, size_t n, char *s) {
  for (size_t i = 0; i < n; i++)
    sprintf(s + i * 2, "%02x", p[i]);
}
#ifdef ESP_PLATFORM
static void sign(const void *p, size_t n, uint8_t out[32]) {
  mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), key, 32, p, n,
                  out);
}
#endif
static bool equal(const void *a, const void *b, size_t n) {
  const uint8_t *x = a, *y = b;
  unsigned diff = 0;
  for (size_t i = 0; i < n; i++)
    diff |= x[i] ^ y[i];
  return diff == 0;
}
#ifdef ESP_PLATFORM
static void renew(void) {
  uint8_t b[16];
  esp_fill_random(b, 16);
  hex(b, 16, token);
}
static bool save(const char *k, Show *s) {
  return nvs_set_blob(store, k, s->b, s->n) == ESP_OK &&
         nvs_commit(store) == ESP_OK;
}
#else
static bool save(const char *k, Show *s);
#endif
#ifdef ESP_PLATFORM
static void load(const char *k, Show *s) {
  size_t n = MAX_SHOW;
  if (nvs_get_blob(store, k, s->b, &n) == ESP_OK && pp_length(s->b, n))
    s->n = n;
}
#endif
static const uint8_t *position(void) {
  for (int i = 0; i < live.b[12]; i++)
    if (!memcmp(mac, live.b + SHOW_HEADER + PLACE_BYTES * i, 6))
      return live.b + SHOW_HEADER + PLACE_BYTES * i + sizeof(mac);
  return NULL;
}
static void activate(void) {
  live = released;
  duration = pp_length(live.b, live.n);
  phase = 0;
  switching = false;
  uint8_t h[32];
  mbedtls_sha256(live.b, live.n, h, 0);
  hex(h, 32, live_hash);
  fade_start = now();
  incompatible = false;
  seek_at = 0;
  correction = 0;
  if (live.b[12] == 1 && position())
    playing = true;
  solo_start_at = !playing && position() ? now() + 2000 : 0;
  if (!playing || live.b[12] == 1)
    solo_clock = false;
}
static bool release_show(Show *s) {
  if (rev(s) <= rev(&released) || !save("released", s))
    return false;
  if (trial)
    playing = false;
  released = *s;
  next_beacon = 0;
  trial = false;
  if (!playing || !duration)
    activate();
  else {
    switching = true;
    next_switch = duration - phase % duration;
  }
  return true;
}
static void resume(void) {
  trial = playing = switching = false;
  if (released.n)
    activate();
  else {
    memset(&live, 0, sizeof(live));
    duration = 0;
    strcpy(live_hash, "-");
  }
}
static void brightness(uint64_t v, uint8_t b) {
  if (v <= setting || b > 100)
    return;
#ifdef ESP_PLATFORM
  if (nvs_set_u64(store, "setting", v) == ESP_OK &&
      nvs_set_u8(store, "level", b) == ESP_OK && nvs_commit(store) == ESP_OK)
#endif
  {
    level = b;
    setting = v;
  }
}
static void radio(Packet *p) {
  memcpy(p->magic, "PP1", 3);
  memcpy(p->mac, mac, 6);
  p->boot = session;
  p->serial = ++serial;
  uint8_t digest[32];
  sign(p, offsetof(Packet, tag), digest);
  memcpy(p->tag, digest, 16);
  esp_now_send(all, (const uint8_t *)p, sizeof(*p));
}
enum { BEACON = 1, LARGE_SHOW_BEACON = 6, LEGACY_PLACES = 35 };
static bool is_beacon(const Packet *p) {
  return p->kind == BEACON || p->kind == LARGE_SHOW_BEACON;
}
static bool addressed_to_us(const Packet *p) {
  return is_beacon(p) || !memcmp(p->target, mac, sizeof(mac));
}
static bool clock_source(const uint8_t sender[6]) {
  return memcmp(sender, mac, 6) < 0 &&
         (now() >= leader_until || memcmp(sender, leader, 6) <= 0);
}
#ifdef ESP_PLATFORM
static void receive(const esp_now_recv_info_t *info, const uint8_t *b, int n) {
  if (n == sizeof(Packet)) {
    const Packet *p = (const Packet *)b;
    if (!memcmp(p->magic, "PP1", 3) && !memcmp(p->mac, info->src_addr, 6) &&
        addressed_to_us(p))
      xQueueSend(packets, p, 0);
  }
}
#endif
static void process(Packet *p) {
  uint8_t digest[32];
  sign(p, offsetof(Packet, tag), digest);
  if (!equal(digest, p->tag, 16) || !addressed_to_us(p))
    return;
  if (is_beacon(p) && !p->revision && !p->published && p->setting <= setting)
    return;
  if (is_beacon(p) && playing && !solo_clock && !trial && p->revision == rev(&live) &&
      p->published <= rev(&released) && p->setting <= setting &&
      !clock_source(p->mac))
    return;
  if (p->kind == 4 && !memcmp(p->target, mac, 6)) {
    Packet answer = {.kind = 5, .challenge = p->challenge};
    memcpy(answer.target, p->mac, 6);
    radio(&answer);
    return;
  }
  Peer *peer = &peers[0];
  for (int i = 0; i < MAX_PLACES; i++) {
    if (!memcmp(peers[i].mac, p->mac, 6)) {
      peer = &peers[i];
      break;
    }
    if (peers[i].seen < peer->seen)
      peer = &peers[i];
  }
  if (memcmp(peer->mac, p->mac, 6)) {
    memset(peer, 0, sizeof(*peer));
    memcpy(peer->mac, p->mac, 6);
  }
  if (p->kind == 5 && !memcmp(p->target, mac, 6) && peer->challenge &&
      p->challenge == peer->challenge) {
    peer->challenge = 0;
    peer->boot = p->boot;
    peer->last_serial = p->serial;
    peer->seen = now();
    return;
  }
  if (peer->boot != p->boot || now() - peer->seen > 10000) {
    static int64_t next_challenge;
    if (now() >= next_challenge && (!peer->challenge || now() - peer->asked > 1300)) {
      next_challenge = now() + 550 + esp_random() % 300;
      esp_fill_random(&peer->challenge, sizeof(peer->challenge));
      peer->asked = now();
      Packet ask = {.kind = 4, .challenge = peer->challenge};
      memcpy(ask.target, p->mac, 6);
      radio(&ask);
    }
    if (!peer->boot)
      peer->seen = now();
    return;
  }
  if (p->serial <= peer->last_serial)
    return;
  peer->last_serial = p->serial;
  peer->seen = now();
  if (is_beacon(p)) {
    brightness(p->setting, p->level);
    if (trial)
      return;
    if (p->published > rev(&released) && p->published >= wanted) {
      if (p->published == rev(&stage)) {
        release_show(&stage);
        wanted = 0;
      } else {
        if (p->published != wanted) {
          wanted = p->published;
          seen_bits = 0;
          transfer.n = 0;
        }
        memcpy(source, p->mac, 6);
      }
    }
    if (switching && p->revision == rev(&released) && p->running) {
      activate();
      phase = p->phase % duration;
    }
    if (!live.n || rev(&live) != p->revision || trial ||
        (!playing && wanted > rev(&live)))
      return;
    if ((!playing || solo_clock) && (p->running || memcmp(mac, p->mac, 6) < 0)) {
      if (!solo_clock || p->running)
        phase = p->phase % duration;
      solo_clock = false;
      playing = true;
      fade_start = now();
    }
    if (p->running && playing && clock_source(p->mac)) {
      memcpy(leader, p->mac, 6);
      leader_until = now() + 1900;
      int32_t delta =
          (int32_t)(p->phase % duration) - (int32_t)(phase % duration);
      if (delta > (int32_t)duration / 2)
        delta -= duration;
      if (delta < -(int32_t)duration / 2)
        delta += duration;
      if (abs(delta) > 250) {
        seek_phase = p->phase % duration;
        seek_at = now() + 150;
        correction = 0;
      } else
        correction = delta;
    }
  } else if (!memcmp(p->target, mac, 6) && p->kind == 2 && released.n &&
             p->revision == rev(&released) && p->offset < released.n) {
    Packet reply = {.kind = 3,
                    .revision = p->revision,
                    .offset = p->offset,
                    .size = released.n};
    memcpy(reply.target, p->mac, 6);
    size_t n = released.n - p->offset;
    memcpy(reply.data, released.b + p->offset, n < CHUNK ? n : CHUNK);
    radio(&reply);
  } else if (!memcmp(p->target, mac, 6) && p->kind == 3 && wanted &&
             p->revision == wanted && p->size >= SHOW_HEADER && p->size <= MAX_SHOW &&
             p->offset < p->size && p->offset % CHUNK == 0) {
    if (transfer.n != p->size) {
      transfer.n = p->size;
      seen_bits = 0;
    }
    size_t n = p->size - p->offset;
    memcpy(transfer.b + p->offset, p->data, n < CHUNK ? n : CHUNK);
    seen_bits |= 1u << (p->offset / CHUNK);
    if (seen_bits == (1u << ((p->size + CHUNK - 1) / CHUNK)) - 1) {
      if (rev(&transfer) == wanted && pp_length(transfer.b, transfer.n))
        release_show(&transfer);
      else
        incompatible = true;
      wanted = 0;
      seen_bits = 0;
    }
  }
}
static void tick(int64_t t, uint32_t dt) {
  static int64_t request;
  if (trial && t >= trial_until)
    resume();
  if (!playing && !trial && live.n && solo_start_at && t >= solo_start_at) {
    playing = solo_clock = true;
    fade_start = t;
  }
  if (playing && duration) {
    int step = correction > 0 ? 1 : correction < 0 ? -1 : 0;
    correction -= step;
    phase = (phase + dt + step) % duration;
    if (seek_at && t >= seek_at) {
      phase = (seek_phase + 150) % duration;
      fade_start = t;
      seek_at = 0;
    }
    if (switching) {
      if (dt >= next_switch)
        activate();
      else
        next_switch -= dt;
    }
  }
  if (t >= next_beacon && !trial) {
    Packet b = {.kind = released.b[12] > LEGACY_PLACES ? LARGE_SHOW_BEACON : BEACON,
                .revision = rev(&live),
                .published = rev(&released),
                .phase = phase,
                .level = level,
                .setting = setting,
                .running = playing && !solo_clock};
    radio(&b);
    bool following = playing && t < leader_until;
    next_beacon = t + 440 + esp_random() % 100;
    if (following) {
      unsigned follower_backoff_ms = live.b[12] * 16u;
      next_beacon += follower_backoff_ms + esp_random() % (follower_backoff_ms + 1);
    } else if (!live.n)
      next_beacon += 3000 + esp_random() % 1000;
  }
  if (wanted && t >= request) {
    int i = 0;
    while (seen_bits & (1u << i))
      i++;
    Packet q = {.kind = 2, .revision = wanted, .offset = i * CHUNK};
    memcpy(q.target, source, 6);
    radio(&q);
    request = t + 140 + esp_random() % 100;
  }
}
#ifdef ESP_PLATFORM
static void leds(void) {
  static uint8_t pixels[48];
  memset(pixels, 0, sizeof(pixels));
  const uint8_t *pos = position();
  if (now() < identify_until)
    memset(pixels, (now() / 200) % 2 ? 0 : 55, sizeof(pixels));
  else if (!playing && !incompatible)
    pixels[4 * ((now() / 180) % 12) + 3] = 12;
  else if (pos && !incompatible) {
    uint8_t rgbw[4];
    pp_color(live.b, live.n, pos[0], pos[1], phase, rgbw);
    int gain = level;
    int64_t fade = now() - fade_start;
    if (fade < 300)
      gain = gain * fade / 300;
    if (seek_at) {
      int64_t left = seek_at - now();
      gain = gain * (left > 0 ? left : 0) / 150;
    }
    if (switching && next_switch < 150)
      gain = gain * next_switch / 150;
    uint8_t grbw[] = {rgbw[1], rgbw[0], rgbw[2], rgbw[3]};
    for (int i = 0; i < 48; i++)
      pixels[i] = grbw[i % 4] * gain / 100;
  }
  rmt_transmit_config_t cfg = {0};
  if (rmt_transmit(channel, encoder, pixels, sizeof(pixels), &cfg) == ESP_OK)
    rmt_tx_wait_all_done(channel, 20);
}
static void render(void *arg) {
  int64_t last = now();
  for (;;) {
    xSemaphoreTake(mutex, portMAX_DELAY);
    int64_t t = now();
    uint32_t dt = t - last;
    last = t;
    tick(t, dt);
    Packet p;
    for (int i = 0; i < RX_PER_TICK && xQueueReceive(packets, &p, 0); i++)
      process(&p);
    leds();
    xSemaphoreGive(mutex);
    vTaskDelay(pdMS_TO_TICKS(25));
  }
}
static void wifi_event(void *a, esp_event_base_t base, int32_t id, void *d) {
  if (base == IP_EVENT) {
    online = true;
    connecting = false;
  } else if (id == WIFI_EVENT_STA_DISCONNECTED) {
    online = false;
    connecting = false;
  } else if (id == WIFI_EVENT_SCAN_DONE) {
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
  unsigned held=0;
  bool joined=false;
  for (;;) {
    if (pending_firmware && now() > 120000)
      esp_ota_mark_app_invalid_rollback_and_reboot();
    bool pressed=gpio_get_level(GPIO_NUM_9)==0;
    bool setup_gesture=!pressed && held>=4;
    held=pressed ? held+1 : 0;
    if (online) {
      joined=true;
      wifi_setup_confirm(store,&network);
    }
    xSemaphoreTake(mutex,portMAX_DELAY);
    bool unassigned=!released.n && !live.n;
    xSemaphoreGive(mutex);
    if (!pending_firmware && !pressed && (setup_gesture || (!joined && now()>45000 &&
        (wifi_setup_testing() || unassigned))))
      wifi_setup_request(store);
    if (!online && !connecting && !scanning && now() > scan) {
      wifi_scan_config_t cfg = {.ssid = (uint8_t *)network.ssid, .channel = network.channel};
      scanning = esp_wifi_scan_start(&cfg, false) == ESP_OK;
      scan = now() + 10000;
    }
    if (online) {
      char id[13], msg[512], tag[65];
      uint8_t h[32];
      hex(mac, 6, id);
      xSemaphoreTake(mutex, portMAX_DELAY);
      int n = snprintf(msg, sizeof(msg),
                       "PP1 %s %s %" PRIu64 " %" PRIu64 " %" PRIu64
                       " %d %u %s %" PRIu64 " %d %s %s %s",
                       id, esp_app_get_description()->version, rev(&live),
                       rev(&released), rev(&stage),
                       playing && position() != NULL && !trial, level, token,
                       setting, incompatible, boot_id, build_id, live_hash);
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
  if (r->content_len > (ota ? 0x1e0000 : MAX_SHOW) ||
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
    identify_until = now() + 3000;
  else if (!strcmp(r->uri, "/test")) {
    ok = body.n == 8 && stage.n && !memcmp(stage.b + 4, body.b, 8);
    if (ok) {
      live = stage;
      duration = pp_length(live.b, live.n);
      phase = 0;
      trial = playing = true;
      trial_until = now() + 120000;
      switching = false;
    }
  } else if (!strcmp(r->uri, "/resume")) {
    resume();
  } else if (!strcmp(r->uri, "/confirm")) {
    ok = body.n == 32 &&
         equal(body.b, esp_app_get_description()->app_elf_sha256, 32) &&
         playing && position() && !trial &&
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
  ESP_ERROR_CHECK(nvs_flash_init());
  ESP_ERROR_CHECK(nvs_open("fleet", NVS_READWRITE, &store));
  wifi_setup_load(store,&network);
  load("released", &released);
  load("stage", &stage);
  nvs_get_u8(store, "level", &level);
  nvs_get_u64(store, "setting", &setting);
  hex(esp_app_get_description()->app_elf_sha256, 32, build_id);
  mutex = xSemaphoreCreateMutex();
  packets = xQueueCreate(RX_CAPACITY, sizeof(Packet));
  ESP_ERROR_CHECK(esp_netif_init());
  ESP_ERROR_CHECK(esp_event_loop_create_default());
  wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
  ESP_ERROR_CHECK(esp_wifi_init(&init));
  ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
  ESP_ERROR_CHECK(esp_wifi_get_mac(WIFI_IF_STA,mac));
  char device_name[32];
  wifi_device_name(mac,device_name);
  if (wifi_setup_requested(store)) wifi_setup_run(store,&network,mac,key,device_name);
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
  esp_fill_random(&session, sizeof(session));
  hex((uint8_t *)&session, 8, boot_id);
  ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));
  ESP_ERROR_CHECK(esp_wifi_set_channel(network.channel, WIFI_SECOND_CHAN_NONE));
  esp_wifi_get_mac(WIFI_IF_STA, mac);
  ESP_ERROR_CHECK(esp_now_init());
  esp_now_peer_info_t peer = {.ifidx = WIFI_IF_STA, .channel = network.channel};
  memcpy(peer.peer_addr, all, 6);
  ESP_ERROR_CHECK(esp_now_add_peer(&peer));
  ESP_ERROR_CHECK(esp_now_register_recv_cb(receive));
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
    activate();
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
#endif
