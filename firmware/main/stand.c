#include "stand.h"

#include <stdlib.h>
#include <string.h>

_Static_assert(sizeof(StandTrial) == 128 && offsetof(StandTrial, revision) == 8,
               "StandTrial layout changed");
_Static_assert(sizeof(StandTrialRecord) == 208 && offsetof(StandTrialRecord, previous_hash) == 136,
               "Stored trial layout changed");

bool stand_verify_firmware(const uint8_t *image, size_t size,
                           bool (*verify)(const uint8_t *, size_t)) {
  enum { SECTOR = 4096, SLOT = 0x1e0000, APP_DESC = 24 + 8 };
  if (!verify || !image || size < 2 * SECTOR || size > SLOT || size % SECTOR ||
      image[0] != 0xe9 || image[12] != 5 || image[13] != 0 || image[23] != 1 ||
      memcmp(image + APP_DESC, "\x32\x54\xcd\xab", 4) ||
      memcmp(image + APP_DESC + 48, "phosphor_phreak", sizeof("phosphor_phreak")))
    return false;
  /* Match the Manager's single v2 RSA block. IDF checks the first block;
   * don't leave room for additional keys in the next running image. */
  const uint8_t *sig = image + size - SECTOR;
  if (memcmp(sig, "\xe7\x02\0\0", 4)) return false;
  for (size_t i = 1200; i < SECTOR; i++)
    if (sig[i] != (i < 1216 ? 0 : 0xff)) return false;
  return verify(image, size);
}

bool stand_verify_download(const uint8_t *image, size_t size, const char *expected,
                           bool (*sha256)(const uint8_t *, size_t, uint8_t[32]),
                           bool (*verify)(const uint8_t *, size_t)) {
  static const char hex[] = "0123456789abcdef";
  uint8_t digest[32];
  if (!expected || strlen(expected) != 64 || !sha256 ||
      !stand_verify_firmware(image, size, verify)) return false;
  static const char recovery[] = "PP-RECOVERY-PROTOCOL-4";
  bool capable = false;
  size_t end = size - 4096, offset = 24;
  if (!image[1] || image[1] > 16) return false;
  for (unsigned segment = 0; segment < image[1]; segment++) {
    if (offset > end || end - offset < 8) return false;
    const uint8_t *header = image + offset;
    uint32_t length = (uint32_t)header[4] | (uint32_t)header[5] << 8 |
                      (uint32_t)header[6] << 16 | (uint32_t)header[7] << 24;
    offset += 8;
    if (length > end - offset || length % 4 || (!segment && length < 256)) return false;
    for (size_t i = 0; i + sizeof(recovery) - 1 <= length; i++)
      if (!memcmp(image + offset + i, recovery, sizeof(recovery) - 1)) capable = true;
    offset += length;
  }
  if (!capable || !sha256(image, size, digest)) return false;
  for (size_t i = 0; i < sizeof(digest); i++)
    if (expected[2 * i] != hex[digest[i] >> 4] || expected[2 * i + 1] != hex[digest[i] & 15])
      return false;
  return true;
}

size_t stand_size(void) { return sizeof(Stand); }

bool stand_download_offer(Stand *s, const char *boot, const char *offered_boot,
                          uint32_t id, uint32_t size, int64_t local) {
  return pp_download_offer(&s->download, boot, offered_boot, id, size, local);
}

bool stand_download_expire(Stand *s, int64_t local) {
  return pp_download_expire(&s->download, local);
}

bool stand_download_chunk(Stand *s, uint32_t id, uint32_t offset, uint32_t size,
                          int64_t local) {
  return pp_download_chunk(&s->download, id, offset, size, local);
}

void stand_download_cancel(Stand *s, uint32_t id) {
  pp_download_cancel(&s->download, id);
}

void stand_init(Stand *s, const uint8_t mac[6]) {
  memset(s, 0, sizeof(*s));
  memcpy(s->mac, mac, 6);
  s->display.level = 25;
  s->display.number_from = s->display.identify_from = INT64_MIN / 2;
  if (!pp_playback_init(&s->playback, sizeof(s->playback), mac))
    abort();
}

bool stand_release(Stand *s, const uint8_t *pp01, size_t n, int64_t start_time,
                   int64_t local) {
  return pp_release(&s->playback, pp01, n, start_time, local);
}

void stand_stop(Stand *s) { pp_stop(&s->playback); }

void stand_device_test(Stand *s, const char *boot, const char *offered_boot,
                       uint32_t id, const uint8_t *pp01, size_t n,
                       int64_t ttl, int64_t t1, int64_t local) {
  pp_offer_test(&s->playback, &s->test_seen, boot, offered_boot, id, pp01, n, ttl, t1, local);
}

size_t stand_storage_size(void) { return sizeof(StandStorage); }

void stand_restore(Stand *s, StandStorage *storage, StandRead read, int64_t local) {
  storage->level = s->display.level;
  pp_restore(&s->playback, storage, read, local);
}

void stand_apply_reply(Stand *s, StandStorage *storage, const StandReply *reply, int64_t local) {
  pp_apply_reply(&s->playback, &s->display, &s->connection, &s->test_seen, storage, reply, local);
}

void stand_time_sample(Stand *s, int64_t t1, int64_t t2, int64_t t3,
                       int64_t t4, bool new_connection) {
  if (!new_connection)
    pp_time_sample(&s->playback, t1, t2, t3, t4);
}

int64_t stand_manager_time(const Stand *s, int64_t local) {
  return pp_manager_time(&s->playback, local);
}

int64_t stand_next_frame(const Stand *s, int64_t local) {
  return pp_next_frame(&s->playback, local);
}

void stand_boot_identity(Stand *s, uint16_t provisioned, bool has_key,
                         uint16_t stored, int64_t local) {
  pp_boot_identity(&s->connection, &s->display, provisioned, has_key, stored, local);
}

void stand_network(Stand *s, StandNetwork network) {
  pp_network(&s->connection, network);
}

void stand_addresses(Stand *s, bool ipv4, bool ipv6_global, StandDns dns) {
  s->connection.ipv4 = ipv4;
  s->connection.ipv6_global = ipv6_global;
  s->connection.dns = dns;
}

void stand_poll_failed(Stand *s, bool refused) {
  pp_poll_failed(&s->connection, refused);
}

bool stand_poll_answer(Stand *s, uint16_t number, uint32_t identify, int64_t local) {
  return pp_poll_answer(&s->connection, &s->display, number, identify, local);
}

void stand_identify(Stand *s, int64_t local) { s->display.identify_from = local; }

void stand_hotspot(Stand *s) {
  stand_stop(s);
  s->display.hotspot = true;
}

void stand_set_level(Stand *s, uint8_t percent) {
  if (percent <= 100)
    s->display.level = percent;
}

void stand_frame(const Stand *s, int64_t local, uint8_t grbw[STAND_PIXELS * 4]) {
  pp_frame(&s->playback, &s->display, local, &s->connection, grbw);
}

void stand_poll_fields(const Stand *s, int64_t local, StandPollFields *out) {
  PlaybackReport report;
  pp_report(&s->playback, &s->display, local, &report);
  out->playing = report.playing;
  out->stored = report.stored;
  out->clock_offset = report.offset;
  out->clock_rtt = report.rtt;
  out->clock_ppb = report.ppb;
  out->stand_number = s->display.number;
  out->network = s->connection.network;
  out->ipv4 = s->connection.ipv4;
  out->ipv6_global = s->connection.ipv6_global;
  out->dns = s->connection.dns;
}

bool stand_can_download(const Stand *s, int64_t local, uint64_t revision) {
  return pp_can_download(&s->playback, &s->display, local, revision);
}

bool stand_trial_switchable(const Stand *s, const StandTrial *offer, const StandTrial *held,
                            bool verified, bool fallback, int64_t local) {
  return s && offer && held && pp_trial_switchable(s->mac, offer, held, verified, fallback, local) &&
         stand_can_download(s, local, offer->revision);
}

bool stand_trial_confirmable(const Stand *s, const StandTrial *trial,
                             const StandTrial *ack, int64_t local) {
  return s && trial && ack && pp_trial_confirmable(s->mac, trial, ack, local) &&
         stand_can_download(s, local, trial->revision);
}

bool stand_trial_begin_confirmation(StandTrialRecord *record, const Stand *stand,
                                    const StandTrial *ack, bool pending, bool rollback_possible,
                                    int64_t local, bool (*save)(void *, const StandTrialRecord *), void *context) {
  return record && stand_trial_confirmable(stand, &record->trial, ack, local) &&
         pp_trial_begin_confirmation(record, pending, rollback_possible, save, context);
}

size_t stand_poll_body(const Stand *s, int64_t local, const StandPollStatus *status,
                       char *out, size_t cap) {
  PlaybackReport report;
  pp_report(&s->playback, &s->display, local, &report);
  return pp_poll_body(s->mac, &s->display, &s->connection, &report, s->test_seen,
                      local, status, out, cap);
}

int64_t stand_poll_wait(const Stand *s, uint32_t random) {
  return pp_poll_wait(&s->connection, random);
}

size_t stand_wifi_size(void) { return sizeof(StandWifi); }
