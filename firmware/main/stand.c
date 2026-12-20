#include "stand.h"

#include <inttypes.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>


bool stand_trial_expired(int64_t local) { return local >= 120000000; }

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

/* 40C3 gets this long to give an address before the test network takes over,
 * and is tried again this often from the test network. */
enum { WIFI_JOIN_US = 60000000, WIFI_RETRY_US = 300000000 };
/* Polls back off to this while the Manager can't be reached, and wait this
 * long after a refusal. */
enum { MAX_BACKOFF_US = 60000000 };
/* With no network to join, scan again this often. */
enum { WIFI_SCAN_US = 10000000 };
/* BOOT held this long, then released, opens the setup hotspot. */
enum { HOTSPOT_HOLD_US = 4000000 };

size_t stand_size(void) { return sizeof(Stand); }

uint32_t stand_trial_recover(uint32_t phase, bool verified, bool previous, bool target,
                            bool pending, bool valid, bool rollback_possible, bool new_boot) {
  if ((phase == TRIAL_PREPARED || phase == TRIAL_PROOF || phase == TRIAL_CONFIRMING || phase == TRIAL_MARKING) &&
      verified && previous && !pending && valid && new_boot)
    return TRIAL_ROLLBACK;
  if (phase == TRIAL_PREPARED && verified && target && pending && rollback_possible && new_boot)
    return TRIAL_PROOF;
  if (phase == TRIAL_CONFIRMING && verified && target && !pending && valid)
    return TRIAL_CONFIRMED;
  return phase;
}

bool stand_trial_reconcile(StandTrialRecord *record, bool verified, const char *running_hash,
                           bool pending, bool valid, bool rollback_possible, const char *boot,
                           bool (*save)(void *, const StandTrialRecord *), void *context) {
  if (!record || !running_hash || !boot || !*boot || strlen(boot) > 16 || !save) return false;
  uint32_t phase = stand_trial_recover(record->phase, verified,
      !strcmp(running_hash, record->previous_hash), !strcmp(running_hash, record->trial.sha256),
      pending, valid, rollback_possible, strcmp(boot, record->trial.previous_boot) != 0);
  if (record->phase == TRIAL_MARKING && verified && !strcmp(running_hash, record->trial.sha256) &&
      !pending && valid)
    phase = strcmp(boot, record->trial.boot) ? TRIAL_ROLLBACK : TRIAL_CONFIRMED;
  if (phase == record->phase) return true;
  StandTrialRecord candidate = *record;
  candidate.phase = phase;
  if (phase == TRIAL_PROOF) strcpy(candidate.trial.boot, boot);
  if (!save(context, &candidate)) return false;
  *record = candidate;
  return true;
}

bool stand_trial_rollback_needed(const StandTrialRecord *record, bool verified,
                                 const char *running_hash, bool rollback_possible, bool fallback_verified) {
  return record && record->phase == TRIAL_ROLLBACK && verified && running_hash &&
         !strcmp(running_hash, record->trial.sha256) && rollback_possible && fallback_verified;
}

bool stand_trial_rollback_reportable(const StandTrialRecord *record, bool verified,
                                     const char *running_hash, bool pending, bool valid, const char *boot) {
  return record && record->phase == TRIAL_ROLLBACK && verified && running_hash &&
         !strcmp(running_hash, record->previous_hash) && !pending && valid && boot && *boot &&
         strcmp(boot, record->trial.previous_boot);
}

bool stand_trial_timeout(StandTrialRecord *record, bool pending, int64_t local,
                         bool (*save)(void *, const StandTrialRecord *), void *context) {
  if (!pending || !stand_trial_expired(local)) return false;
  if (record && save && (record->phase == TRIAL_PROOF || record->phase == TRIAL_CONFIRMING ||
                         record->phase == TRIAL_MARKING)) {
    StandTrialRecord candidate = *record;
    candidate.phase = TRIAL_ROLLBACK;
    if (save(context, &candidate)) *record = candidate;
  }
  return true;
}

bool stand_usb_erased(const uint8_t *bytes, size_t size) {
  if (!bytes || !size) return false;
  for (size_t i = 0; i < size; i++) if (bytes[i] != 0xff) return false;
  return true;
}

bool stand_usb_initial_selector(const uint8_t *bytes, size_t size) {
  if (!bytes || size < 32) return false;
  if (stand_usb_erased(bytes, size)) return true;
  /* IDF 5.5 bootloader's first ota_0 entry after two erased sectors. */
  static const uint8_t entry[32] = {
    1, 0, 0, 0, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff,
    0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff,
    2, 0, 0, 0, 0x9a, 0x98, 0x43, 0x47
  };
  return !memcmp(bytes, entry, sizeof(entry)) &&
         (size == sizeof(entry) || stand_usb_erased(bytes + sizeof(entry), size - sizeof(entry)));
}

bool stand_usb_receipt_matches(const uint8_t *marker, size_t marker_size,
                               const uint8_t *receipt, size_t receipt_size) {
  return marker && receipt && marker_size == USB_TRIAL_MARKER_SIZE && receipt_size == USB_TRIAL_RECEIPT_SIZE &&
         !memcmp(marker + 4, receipt, USB_TRIAL_RECEIPT_SIZE);
}

int stand_usb_trial_bootstrap_v4(const uint8_t *marker, size_t size, bool verified, const char *running_hash,
                                 bool selectors_initial, bool running_ota0, bool receipt_match, bool trial_state_clean,
                                 bool (*erase)(void *, const char *), bool (*save_receipt)(void *, const uint8_t *, size_t),
                                 bool (*commit)(void *), bool (*consume)(void *), void *context) {
  if (!marker || size != USB_TRIAL_MARKER_SIZE) return USB_TRIAL_BLOCKED;
  if (marker[0] == 0) return USB_TRIAL_NONE;
  if (marker[0] == 0xff) return stand_usb_erased(marker, size) ? USB_TRIAL_NONE : USB_TRIAL_BLOCKED;
  bool legacy = !memcmp(marker + 1, "PR3", 3) && stand_usb_erased(marker + 68, 16);
  if ((marker[0] != 'P' && marker[0] != 0x40 && marker[0] != 0x10) ||
      (!legacy && memcmp(marker + 1, "PR4", 3)) ||
      !verified || !running_hash || strlen(running_hash) != 64 || memcmp(marker + 4, running_hash, 64) ||
      !selectors_initial || !running_ota0 || !erase || !save_receipt || !commit || !consume)
    return USB_TRIAL_BLOCKED;
  /* The legacy installer consumed the marker only after committing both erases. */
  if (legacy && marker[0] != 'P') return consume(context) ? USB_TRIAL_DONE : USB_TRIAL_BLOCKED;
  if (receipt_match) {
    if (!trial_state_clean) return USB_TRIAL_BLOCKED;
  } else {
    if (marker[0] != 'P' || !erase(context, "fw_trial") || !erase(context, "ota_seed") ||
        !save_receipt(context, marker + 4, USB_TRIAL_RECEIPT_SIZE) || !commit(context))
      return USB_TRIAL_BLOCKED;
  }
  if (!consume(context))
    return USB_TRIAL_BLOCKED;
  return USB_TRIAL_DONE;
}

bool stand_trial_begin_confirmation(StandTrialRecord *record, const Stand *stand,
                                    const StandTrial *ack, bool pending, bool rollback_possible,
                                    int64_t local, bool (*save)(void *, const StandTrialRecord *), void *context) {
  if (!record || !pending || !rollback_possible || !save ||
      (record->phase != TRIAL_PROOF && record->phase != TRIAL_CONFIRMING && record->phase != TRIAL_MARKING) ||
      !stand_trial_confirmable(stand, &record->trial, ack, local)) return false;
  if (record->phase == TRIAL_MARKING) return true;
  StandTrialRecord candidate = *record;
  candidate.phase = TRIAL_MARKING;
  if (!save(context, &candidate)) return false;
  *record = candidate;
  return true;
}

int stand_trial_finish_confirmation(StandTrialRecord *record, bool marked, int64_t local,
                                    bool (*save)(void *, const StandTrialRecord *), void *context) {
  if (!record || record->phase != TRIAL_MARKING || !marked || !save) return TRIAL_MARK_FAILED;
  bool expired = stand_trial_expired(local);
  StandTrialRecord candidate = *record;
  candidate.phase = expired ? TRIAL_ROLLBACK : TRIAL_CONFIRMED;
  if (save(context, &candidate)) *record = candidate;
  return expired ? TRIAL_MARK_ROLLBACK : TRIAL_MARK_CONFIRMED;
}

int stand_trial_prepare(StandTrialRecord *record, const StandTrial *offer, const char *previous_hash,
                        bool eligible, bool (*save)(void *, const StandTrialRecord *), void *context) {
  if (!record || record->phase || !offer || !previous_hash || strlen(previous_hash) != 64 ||
      !eligible || !save) return TRIAL_NOT_PREPARED;
  record->version = 1;
  record->phase = TRIAL_PREPARED;
  record->trial = *offer;
  memcpy(record->previous_hash, previous_hash, 65);
  return save(context, record) ? TRIAL_PREPARE_SAVED : TRIAL_PREPARE_UNSAVED;
}

bool stand_trial_authorization_valid(int64_t ttl, int64_t request_start, int64_t local) {
  return ttl > 0 && ttl <= 5000000 && request_start >= 0 && local >= request_start &&
         local - request_start < ttl;
}

bool stand_trial_restart_authorized(bool switched, bool target_selected, int64_t ttl,
                                    int64_t request_start, int64_t local) {
  return switched && target_selected && stand_trial_authorization_valid(ttl, request_start, local);
}

int stand_trial_restore_step(StandTrialRecord *record, const char *boot, bool running_previous_verified,
                             bool running_target_verified, bool previous_slot_verified,
                             bool selected_running, bool marked_this_boot,
                             bool (*save)(void *, const StandTrialRecord *), void *context, bool selected_valid) {
  if (!record || !boot || !*boot || !save) return TRIAL_RESTORE_WAIT;
  if (record->phase == TRIAL_RESTORING && running_target_verified && previous_slot_verified)
    return TRIAL_RESTORE_RESCUE_PREVIOUS;
  if (!running_previous_verified) return TRIAL_RESTORE_WAIT;
  if (record->phase == TRIAL_PREPARED) {
    StandTrialRecord candidate = *record;
    candidate.phase = TRIAL_RESTORING;
    if (!save(context, &candidate)) return TRIAL_RESTORE_WAIT;
    *record = candidate;
  }
  if (record->phase != TRIAL_RESTORING) return TRIAL_RESTORE_WAIT;
  if (!selected_running) return TRIAL_RESTORE_SELECT;
  if (!marked_this_boot || !selected_valid) return TRIAL_RESTORE_MARK;
  if (!strcmp(boot, record->trial.previous_boot)) return TRIAL_RESTORE_CLEAR;
  StandTrialRecord candidate = *record;
  candidate.phase = TRIAL_ROLLBACK;
  if (save(context, &candidate)) *record = candidate;
  return TRIAL_RESTORE_WAIT;
}

bool stand_trial_outcome_matches(const StandTrial *trial, const StandTrial *ack,
                                 uint32_t phase, bool confirmed, const char *boot) {
  return trial && ack && boot && *boot &&
         phase == (confirmed ? TRIAL_CONFIRMED : TRIAL_ROLLBACK) &&
         ack->id == trial->id && ack->revision == trial->revision &&
         !memcmp(ack->mac, trial->mac, sizeof(trial->mac)) &&
         !strcmp(ack->sha256, trial->sha256) &&
         !strcmp(ack->previous_boot, trial->previous_boot) && !strcmp(ack->boot, boot);
}

bool stand_download_offer(Stand *s, const char *boot, const char *offered_boot,
                          uint32_t id, uint32_t size, int64_t local) {
  if (!boot || !offered_boot || strcmp(boot, offered_boot) || !id ||
      id <= s->download_seen || size < 8192 || size > 0x1e0000 || size % 4096)
    return false;
  s->download_seen = id;
  s->download_size = size;
  s->download_offset = 0;
  s->download_progress_at = local;
  s->downloading = true;
  return true;
}

bool stand_download_expire(Stand *s, int64_t local) {
  if (!s->downloading || local < s->download_progress_at ||
      local - s->download_progress_at < 300000000) return false;
  s->downloading = false;
  return true;
}

bool stand_download_chunk(Stand *s, uint32_t id, uint32_t offset, uint32_t size,
                          int64_t local) {
  if (stand_download_expire(s, local) || !s->downloading || id != s->download_seen ||
      local < s->download_progress_at) {
    return false;
  }
  if (!size || offset != s->download_offset || size > s->download_size - offset)
    return false;
  s->download_offset += size;
  s->download_progress_at = local;
  return true;
}

void stand_download_cancel(Stand *s, uint32_t id) {
  if (id >= s->download_seen) {
    s->download_seen = id;
    s->downloading = false;
  }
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
  if (strcmp(boot, offered_boot) || id < s->test_seen)
    return;
  if (pp01 && (id == s->test_seen || ttl <= 0 || ttl > 15000000 ||
               local < t1 || local - t1 >= ttl))
    return;
  if (pp_device_test(&s->playback, pp01, n, local))
    s->test_seen = id;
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
  s->has_key = has_key;
  s->display.number = stored ? stored : provisioned;
  if (s->display.number)
    s->display.number_from = local;
}

void stand_network(Stand *s, StandNetwork network) {
  if (network != s->network) {
    s->unreachable = 0;
    if (s->poll != STAND_POLL_REFUSED)
      s->poll = STAND_POLL_NONE;
  }
  s->network = network;
  if (network == STAND_NETWORK_NONE)
    stand_addresses(s, false, false, STAND_DNS_NONE);
}

void stand_addresses(Stand *s, bool ipv4, bool ipv6_global, StandDns dns) {
  s->ipv4 = ipv4;
  s->ipv6_global = ipv6_global;
  s->dns = dns;
}

void stand_poll_failed(Stand *s, bool refused) {
  s->poll = refused ? STAND_POLL_REFUSED : STAND_POLL_UNREACHABLE;
  if (!refused && s->unreachable < UINT8_MAX)
    s->unreachable++;
}

bool stand_poll_answer(Stand *s, uint16_t number, uint32_t identify, int64_t local) {
  s->poll = STAND_POLL_ANSWERED;
  s->unreachable = 0;
  if (s->answered && identify > s->identify_seen)
    stand_identify(s, local);
  s->identify_seen = identify;
  s->answered = true;
  if (!number || number == s->display.number)
    return false;
  /* Show a new number once, so its sticker can be fixed; Identify, if it
   * runs, shows it anyway. */
  s->display.number = number;
  s->display.number_from = local;
  return true;
}

/* The status pixel's colour as R, G, B, W at full level, or NULL when all is
 * well: red without a key or when refused, lilac without Wi-Fi, amber while
 * the Manager doesn't answer. */
static const uint8_t *status_color(const Stand *s) {
  static const uint8_t lilac[4] = {0xB7, 0x8F, 0xBF, 0}, amber[4] = {0xE0, 0x9A, 0x2A, 0},
                       red[4] = {0xFF, 0, 0, 0};
  if (!s->has_key)
    return red;
  if (s->network == STAND_NETWORK_NONE)
    return lilac;
  switch (s->poll) {
  case STAND_POLL_ANSWERED:
    return NULL;
  case STAND_POLL_REFUSED:
    return red;
  default:
    return amber;
  }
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
  pp_frame(&s->playback, &s->display, local, status_color(s), grbw);
}

static PlaybackReport poll_fields(const Stand *s, int64_t local, StandPollFields *out) {
  PlaybackReport report;
  pp_report(&s->playback, &s->display, local, &report);
  out->playing = report.playing;
  out->stored = report.stored;
  out->clock_offset = report.offset;
  out->clock_rtt = report.rtt;
  out->clock_ppb = report.ppb;
  out->stand_number = s->display.number;
  out->network = s->network;
  out->ipv4 = s->ipv4;
  out->ipv6_global = s->ipv6_global;
  out->dns = s->dns;
  return report;
}

void stand_poll_fields(const Stand *s, int64_t local, StandPollFields *out) {
  poll_fields(s, local, out);
}

bool stand_can_download(const Stand *s, int64_t local, uint64_t revision) {
  PlaybackReport report;
  pp_report(&s->playback, &s->display, local, &report);
  return revision && report.playing == revision && !s->display.hotspot &&
         !report.test_remaining && !report.identifying;
}

bool stand_trial_switchable(const Stand *s, const StandTrial *offer, const StandTrial *held,
                            bool verified, bool fallback, int64_t local) {
  if (!s || !offer || !held || !verified || !fallback || local < 0 || !offer->id ||
      !offer->revision || offer->id != held->id || offer->revision != held->revision ||
      memcmp(s->mac, offer->mac, sizeof(offer->mac)) ||
      memcmp(offer->mac, held->mac, sizeof(offer->mac)) || !offer->previous_boot[0] ||
      !memchr(offer->previous_boot, 0, sizeof(offer->previous_boot)) ||
      !memchr(held->previous_boot, 0, sizeof(held->previous_boot)) ||
      strcmp(offer->previous_boot, held->previous_boot) || offer->sha256[64] || held->sha256[64] ||
      memcmp(offer->sha256, held->sha256, sizeof(offer->sha256))) return false;
  for (int i = 0; i < 64; i++)
    if (!((offer->sha256[i] >= '0' && offer->sha256[i] <= '9') ||
          (offer->sha256[i] >= 'a' && offer->sha256[i] <= 'f'))) return false;
  return stand_can_download(s, local, offer->revision);
}

bool stand_trial_confirmable(const Stand *s, const StandTrial *trial,
                             const StandTrial *ack, int64_t local) {
  if (!s || !trial || !ack || local < 0 || stand_trial_expired(local) || !trial->id ||
      !trial->revision || memcmp(s->mac, trial->mac, sizeof(trial->mac)) ||
      memcmp(trial->mac, ack->mac, sizeof(trial->mac)) || trial->id != ack->id ||
      trial->revision != ack->revision || !trial->previous_boot[0] || !trial->boot[0] ||
      !memchr(trial->previous_boot, 0, sizeof(trial->previous_boot)) ||
      !memchr(trial->boot, 0, sizeof(trial->boot)) ||
      !memchr(ack->previous_boot, 0, sizeof(ack->previous_boot)) ||
      !memchr(ack->boot, 0, sizeof(ack->boot)) ||
      strcmp(trial->previous_boot, trial->boot) == 0 ||
      strcmp(trial->previous_boot, ack->previous_boot) || strcmp(trial->boot, ack->boot) ||
      trial->sha256[64] || ack->sha256[64] || memcmp(trial->sha256, ack->sha256, 65)) return false;
  for (int i = 0; i < 64; i++)
    if (!((trial->sha256[i] >= '0' && trial->sha256[i] <= '9') ||
          (trial->sha256[i] >= 'a' && trial->sha256[i] <= 'f'))) return false;
  return stand_can_download(s, local, trial->revision);
}

/* A poll body being written: `n` bytes so far, or more than `cap` once it
 * doesn't fit. */
typedef struct {
  char *out;
  size_t cap, n;
} Json;

static void add(Json *j, const char *format, ...) {
  va_list args;
  va_start(args, format);
  size_t room = j->n < j->cap ? j->cap - j->n : 0;
  int n = vsnprintf(room ? j->out + j->n : NULL, room, format, args);
  va_end(args);
  j->n += n < 0 ? j->cap + 1 : (size_t)n;
}

/* `value` as a JSON string, or null. */
static void add_string(Json *j, const char *value) {
  if (!value) {
    add(j, "null");
    return;
  }
  add(j, "\"");
  for (const unsigned char *c = (const unsigned char *)value; *c; c++)
    add(j, *c == '"' || *c == '\\' ? "\\%c" : *c < 0x20 ? "\\u%04x" : "%c", *c);
  add(j, "\"");
}

/* A revision, or null for none. */
static void add_revision(Json *j, uint64_t revision) {
  if (revision)
    add(j, "%" PRIu64, revision);
  else
    add(j, "null");
}

size_t stand_poll_body(const Stand *s, int64_t local, const StandPollStatus *status,
                       char *out, size_t cap) {
  static const char *const networks[] = {NULL, "40C3", "test"};
  static const char *const dns[] = {NULL, "dhcp", "ra", "dhcpv6"};
  StandPollFields f;
  PlaybackReport report = poll_fields(s, local, &f);
  Json j = {out, cap, 0};
  add(&j, "{\"mac\":\"");
  for (int i = 0; i < 6; i++)
    add(&j, "%02x", s->mac[i]);
  add(&j, "\",\"stand_number\":");
  add(&j, f.stand_number ? "%u" : "null", f.stand_number);
  add(&j, ",\"level\":%u", s->display.level);
  add(&j, ",\"firmware\":");
  add_string(&j, status->firmware);
  add(&j, ",\"build\":");
  add_string(&j, status->build);
  add(&j, ",\"boot_id\":");
  add_string(&j, status->boot_id);
  add(&j, ",\"test_seen\":%" PRIu32 ",\"test_remaining\":%" PRId64,
      s->test_seen, report.test_remaining);
  const char *display = s->display.hotspot ? "setup" : report.identifying ? "identify" :
      report.test_remaining ? "test" : f.playing ? "show" : "offline";
  add(&j, ",\"identify_seen\":%" PRIu32 ",\"display\":\"%s\"", s->identify_seen, display);
  /* Uptime in whole seconds, for reading; t1 carries the µs. */
  add(&j, ",\"counter\":%" PRIu32 ",\"uptime\":%" PRId64 ",\"stored_revision\":",
      status->counter, local / 1000000);
  add_revision(&j, f.stored);
  add(&j, ",\"playing\":");
  add_revision(&j, f.playing);
  if (status->channel) {
    const uint8_t *b = status->bssid;
    add(&j, ",\"rssi\":%d,\"bssid\":\"%02x:%02x:%02x:%02x:%02x:%02x\",\"channel\":%u",
        status->rssi, b[0], b[1], b[2], b[3], b[4], b[5], status->channel);
  } else {
    add(&j, ",\"rssi\":null,\"bssid\":null,\"channel\":null");
  }
  add(&j, ",\"free_heap\":%" PRIu32 ",\"clock\":", status->free_heap);
  if (report.synced) {
    /* ppm with three decimals, in integers: printf may lack floats. */
    int32_t ppb = f.clock_ppb, size = ppb < 0 ? -ppb : ppb;
    add(&j, "{\"offset\":%" PRId64 ",\"ppm\":%s%" PRId32 ".%03" PRId32 ",\"rtt\":%" PRId64 "}",
        f.clock_offset, ppb < 0 ? "-" : "", size / 1000, size % 1000, f.clock_rtt);
  } else {
    add(&j, "null");
  }
  add(&j, ",\"t1\":%" PRId64 ",\"network\":", local);
  add_string(&j, networks[f.network]);
  add(&j, ",\"ipv4\":%s,\"ipv6_global\":%s,\"dns_source\":", f.ipv4 ? "true" : "false",
      f.ipv6_global ? "true" : "false");
  add_string(&j, dns[f.dns]);
  if (f.ipv4 && status->ipv4_address[0]) {
    add(&j, ",\"ipv4_address\":");
    add_string(&j, status->ipv4_address);
  }
  if (f.ipv6_global && status->ipv6_address[0]) {
    add(&j, ",\"ipv6_address\":");
    add_string(&j, status->ipv6_address);
  }
  add(&j, "}");
  return j.n < cap ? j.n : 0;
}

int64_t stand_poll_wait(const Stand *s, uint32_t random) {
  int64_t limit = MAX_BACKOFF_US;
  if (s->has_key && s->poll != STAND_POLL_REFUSED) {
    if (s->poll == STAND_POLL_NONE)
      return 0;
    if (s->poll == STAND_POLL_ANSWERED)
      return STAND_POLL_US;
    /* Doubling from 5 s; past 60 s nothing changes, so stop counting. */
    int doublings = s->unreachable > 0 ? s->unreachable - 1 : 0;
    limit = doublings >= 4 ? MAX_BACKOFF_US : (int64_t)STAND_POLL_US << doublings;
    if (limit > MAX_BACKOFF_US)
      limit = MAX_BACKOFF_US;
  }
  return limit - limit / 4 + limit / 4 * random / UINT32_MAX;
}

/* CRC-32 as zlib computes it (reflected, polynomial 0xEDB88320). */
static uint32_t crc32(const uint8_t *p, size_t n) {
  uint32_t crc = 0xFFFFFFFF;
  for (size_t i = 0; i < n; i++) {
    crc ^= p[i];
    for (int bit = 0; bit < 8; bit++)
      crc = crc >> 1 ^ (0xEDB88320 & -(crc & 1));
  }
  return ~crc;
}

static bool valid_crc(const uint8_t *record, size_t size) {
  const uint8_t *p = record + size - 4;
  return crc32(record, size - 4) ==
         (p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24);
}

bool stand_usb_wifi(const uint8_t *record, size_t n, uint8_t tag[STAND_USB_WIFI_TAG],
                    char ssid[33], char password[64]) {
  enum { SSID_SIZE = 33, PASSWORD_SIZE = 64 };
  if (n < STAND_USB_WIFI_OFFSET + STAND_USB_WIFI_SIZE) return false;
  const uint8_t *p = record + STAND_USB_WIFI_OFFSET;
  const uint8_t *name = p + 4, *secret = name + SSID_SIZE;
  const uint8_t *incoming = secret + PASSWORD_SIZE;
  if (memcmp(p, "PPW1", 4) || !valid_crc(p, STAND_USB_WIFI_SIZE) ||
      !name[0] || name[SSID_SIZE - 1] || memchr(secret, 0, 8) || secret[PASSWORD_SIZE - 1] ||
      !memcmp(tag, incoming, STAND_USB_WIFI_TAG))
    return false;
  memcpy(tag, incoming, STAND_USB_WIFI_TAG);
  memcpy(ssid, name, SSID_SIZE);
  memcpy(password, secret, PASSWORD_SIZE);
  return true;
}

bool stand_identity(const uint8_t *record, size_t n, uint16_t *number,
                    uint8_t key[32]) {
  if (n < STAND_IDENTITY_RECORD || memcmp(record, "PPID", 4) || record[4] != 1 ||
      !valid_crc(record, STAND_IDENTITY_RECORD))
    return false;
  *number = record[5];
  memcpy(key, record + 6, 32);
  return true;
}

size_t stand_wifi_size(void) { return sizeof(StandWifi); }

void stand_wifi_init(StandWifi *w, bool has_test, int64_t local) {
  memset(w, 0, sizeof(*w));
  w->has_test = has_test;
  w->scan_at = local;
}

bool stand_wifi_scan_due(const StandWifi *w, int64_t local) {
  return w->target != STAND_NETWORK_40C3 && local >= w->scan_at;
}

static StandNetwork join(StandWifi *w, StandNetwork network, int64_t local) {
  w->target = network;
  w->addressed = false;
  w->since = local;
  if (network == STAND_NETWORK_TEST)
    w->scan_at = local + WIFI_RETRY_US;
  return network;
}

StandNetwork stand_wifi_scanned(StandWifi *w, bool sees_40c3, int64_t local) {
  if (sees_40c3)
    return join(w, STAND_NETWORK_40C3, local);
  if (w->has_test && w->target != STAND_NETWORK_TEST)
    return join(w, STAND_NETWORK_TEST, local);
  w->scan_at = local + (w->has_test ? WIFI_RETRY_US : WIFI_SCAN_US);
  return STAND_NETWORK_NONE;
}

void stand_wifi_address(StandWifi *w, bool addressed, int64_t local) {
  if (w->addressed && !addressed)
    w->since = local;
  w->addressed = addressed;
}

StandNetwork stand_wifi_check(StandWifi *w, int64_t local) {
  if (w->target == STAND_NETWORK_40C3 && !w->addressed && w->has_test &&
      local - w->since >= WIFI_JOIN_US)
    return join(w, STAND_NETWORK_TEST, local);
  return STAND_NETWORK_NONE;
}

bool stand_button(StandButton *b, bool pressed, int64_t local) {
  bool released = b->pressed && !pressed;
  if (pressed && !b->pressed)
    b->pressed_at = local;
  b->pressed = pressed;
  return released && local - b->pressed_at >= HOTSPOT_HOLD_US;
}

uint8_t stand_hotspot_channel(const uint8_t *heard, size_t n) {
  /* 20 MHz channels 5 MHz apart overlap when fewer than 4 apart. */
  static const uint8_t allowed[] = {1, 5, 9};
  uint8_t best = allowed[0];
  size_t fewest = SIZE_MAX;
  for (size_t i = 0; i < sizeof(allowed) / sizeof(allowed[0]); i++) {
    size_t overlapping = 0;
    for (size_t j = 0; j < n; j++)
      overlapping += abs(heard[j] - allowed[i]) < 4;
    if (overlapping < fewest) {
      fewest = overlapping;
      best = allowed[i];
    }
  }
  return best;
}
