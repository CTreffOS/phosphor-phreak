/* Run the production packet handler and clock with in-memory flash and radio.
 */
#include <assert.h>
#include <openssl/hmac.h>
#include <openssl/rand.h>
#include <openssl/sha.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#define ESP_NOW_MAX_DATA_LEN 250
static int64_t sim_ms;
static int64_t now(void) { return sim_ms; }
static void esp_fill_random(void *b, size_t n) {
  assert(RAND_bytes(b, n) == 1);
}
static unsigned esp_random(void) {
  unsigned v;
  esp_fill_random(&v, sizeof(v));
  return v;
}
static void sign(const void *p, size_t n, uint8_t out[32]) {
  HMAC(EVP_sha256(), "test fleet", 10, p, n, out, NULL);
}
#define mbedtls_sha256(p, n, h, mode) SHA256(p, n, h)
static void (*transmit)(const uint8_t *, size_t);
static void esp_now_send(const uint8_t *mac, const uint8_t *p, size_t n);
#include "../firmware/main/node.c"
static int beacons;
static void esp_now_send(const uint8_t *mac, const uint8_t *p, size_t n) {
  if (is_beacon((const Packet *)p))
    beacons++;
  transmit(p, n);
}
int beacon_count(void) { return beacons; }
static Show flash;
static Packet inbox[RX_CAPACITY];
static unsigned head, queued;
static bool save(const char *k, Show *s) {
  flash = *s;
  return true;
}
void init(int id, void (*send)(const uint8_t *, size_t)) {
  mac[5] = id;
  esp_fill_random(&session, 8);
  transmit = send;
}
void advance(int dt) {
  sim_ms += dt;
  tick(now(), dt);
  for (int i = 0; i < RX_PER_TICK && queued; i++) {
    process(&inbox[head]);
    head = (head + 1) % RX_CAPACITY;
    queued--;
  }
}
void deliver(const void *bytes) {
  Packet p;
  memcpy(&p, bytes, sizeof(p));
  if (addressed_to_us(&p) && queued < RX_CAPACITY) {
    inbox[(head + queued) % RX_CAPACITY] = p;
    queued++;
  }
}
uint64_t active_version(void) { return rev(&live); }
int running(void) { return playing; }
int clock_ms(void) { return phase; }
void publish(const uint8_t *b, int n) {
  Show s = {.n = n};
  memcpy(s.b, b, n);
  assert(pp_length(b, n));
  assert(release_show(&s));
}
