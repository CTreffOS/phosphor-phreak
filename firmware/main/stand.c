#include "stand.h"

#include <inttypes.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "engine.h"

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

enum { HEADER = 14, PLACE_BYTES = 8, CUE_BYTES = 13, FADE_IN_US = 300000 };
/* A release fades in over FADE_IN_US, after the one before fades out over
 * SWITCH_FADE_US. At boot the strip waits up to SYNC_WAIT_US for time. */
enum { SWITCH_FADE_US = 150000, SYNC_WAIT_US = 30000000 };
/* A poll slower than this says little about the time. */
enum { MAX_RTT_US = 200000, WINDOW_SPAN_US = STAND_CLOCK_WINDOW * STAND_POLL_US };
/* The frequency is fitted over the last 10 min of polls once they span 3 min:
 * a shorter span can't tell 100 ppm from a few ms of queueing, and would throw
 * away a frequency learned before an outage. A crystal is trusted to within
 * 100 ppm. */
enum { FIT_MIN_SPAN_US = 180000000, MAX_DRIFT_PPB = 100000 };
/* How far a fitted frequency is trusted, for weighing a sample's age. */
enum { FITTED_DRIFT_PPB = 2000 };
/* Errors under 125 ms are slewed at 1.6 %; larger ones step, fading out over
 * 150 ms first while a show plays. */
enum { SLEW_LIMIT_US = 125000, SLEW_PPB = 16000000, SEEK_FADE_US = 150000 };

/* The offline animation breathes between these levels (of 255), 4 s up and
 * 4 s down, taking the next of 12 hues round the colour wheel each breath. */
enum { OFFLINE_FLOOR = 8, OFFLINE_PEAK = 46, OFFLINE_HUES = 12, BREATH_DS = 40 };
_Static_assert(2 * OFFLINE_HUES == STAND_OFFLINE_CUES &&
                   HEADER + PLACE_BYTES + CUE_BYTES * STAND_OFFLINE_CUES == STAND_OFFLINE_SHOW,
               "the offline animation fills Stand.offline");

/* The status pixel blinks 1 s in every 3 s at about 35 %. */
enum { STATUS_PIXEL = STAND_PIXELS - 1, STATUS_US = 3000000, STATUS_ON_US = 1000000 };

/* The stand number fills in from pixel 1, the ones bit, one bit every
 * 120 ms, then holds: 5.5 s in all. Fewer than 50 stands need 6 bits. */
enum { NUMBER_BIT_US = 120000, NUMBER_US = 5500000, NUMBER_BITS = 6 };
/* Identify: the whole strip blinks at 55, 200 ms on and off, for 1.5 s, then
 * the stand number shows; all that twice. */
enum { BLINK_US = 1500000, BLINK_HALF_US = 200000, BLINK_LEVEL = 55,
       IDENTIFY_US = 2 * (BLINK_US + NUMBER_US) };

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

/* Hue `n` (30° steps from red) at `level`, as R, G, B. */
static void hue(int n, uint8_t level, uint8_t rgb[3]) {
  /* In half sextants: full within a sextant of the channel's own hue, half a
   * sextant further on half, then off. */
  static const int own[3] = {0, 4, 8};
  for (int c = 0; c < 3; c++) {
    int d = ((n % OFFLINE_HUES) - own[c] + OFFLINE_HUES) % OFFLINE_HUES;
    int away = d < OFFLINE_HUES - d ? d : OFFLINE_HUES - d;
    rgb[c] = away <= 2 ? level : away == 3 ? level / 2 : 0;
  }
}

/* The offline animation as a PP01 show: one place at x = y = 0 (no MAC), then
 * a Fade from the floor to the peak of each hue and one from that peak to the
 * floor of the next hue, so the colour changes while the strip is dim. */
static void build_offline(uint8_t show[STAND_OFFLINE_SHOW]) {
  memset(show, 0, STAND_OFFLINE_SHOW);
  memcpy(show, "PP01", 4);
  show[12] = 1; /* places */
  show[13] = STAND_OFFLINE_CUES;
  uint8_t *cue = show + HEADER + PLACE_BYTES;
  for (int n = 0; n < STAND_OFFLINE_CUES; n++, cue += CUE_BYTES) {
    cue[0] = 1; /* Fade */
    cue[1] = BREATH_DS;
    cue[4] = 1; /* width, unused by Fade */
    bool up = n % 2 == 0;
    hue(n / 2, up ? OFFLINE_FLOOR : OFFLINE_PEAK, cue + 5);
    hue((n + 1) / 2, up ? OFFLINE_PEAK : OFFLINE_FLOOR, cue + 9);
  }
}

void stand_init(Stand *s, const uint8_t mac[6]) {
  memset(s, 0, sizeof(*s));
  memcpy(s->mac, mac, 6);
  s->level = 25;
  s->rtt_limit = MAX_RTT_US;
  s->number_from = s->identify_from = INT64_MIN / 2;
  build_offline(s->offline);
}

static uint64_t revision(const StandRelease *r) {
  uint64_t v = 0;
  if (r && r->size)
    memcpy(&v, r->pp01 + 4, 8);
  return v;
}

/* This stand's x, y in release `r`, or NULL without a place. */
static const uint8_t *place(const Stand *s, const StandRelease *r) {
  if (!r || !r->size)
    return NULL;
  for (int i = 0; i < r->pp01[12]; i++) {
    const uint8_t *p = r->pp01 + HEADER + PLACE_BYTES * i;
    if (!memcmp(p, s->mac, 6))
      return p + 6;
  }
  return NULL;
}

static int64_t clock_at(const StandClock *c, int64_t local);

/* The release on the strip at Manager time `manager`. Before the first time
 * sample, the stand's own clock reaches a release's start time only once the
 * boot wait is over (see stand_release). */
static const StandRelease *shown(const Stand *s, int64_t manager) {
  if (s->next.size && manager >= s->next.takes_over)
    return &s->next;
  if (s->playing.size && manager >= s->playing.takes_over)
    return &s->playing;
  return NULL;
}

/* Settle what has happened by `local`: a release that took over is started,
 * and the next one becomes the one playing. */
static void settle(Stand *s, int64_t local) {
  int64_t manager = stand_manager_time(s, local);
  if (s->next.size && manager >= s->next.takes_over) {
    s->playing = s->next;
    s->next.size = 0;
    s->playing.started = true;
  } else if (s->playing.size && manager >= s->playing.takes_over) {
    s->playing.started = true;
  }
}

/* Whether this stand shows a release at `local`, rather than no release. */
static bool showing(const Stand *s, int64_t local) {
  return place(s, shown(s, stand_manager_time(s, local))) != NULL;
}

/* When a release starting at `start_time`, named at `local`, takes over. */
static int64_t takeover(const Stand *s, int64_t start_time, int64_t local) {
  /* Manager time as now known, even while a step waits to be shown. */
  int64_t manager = clock_at(&s->after, local);
  if (start_time >= manager)
    return start_time;
  if (!showing(s, local))
    return manager;
  /* Fade out first, or finish a fade-out already under way. */
  int64_t faded = manager + SWITCH_FADE_US;
  if (s->next.size && s->next.takes_over > manager && s->next.takes_over < faded)
    return s->next.takes_over;
  return faded;
}

static void hold(StandRelease *r, const uint8_t *pp01, size_t n, uint32_t length,
                 int64_t start_time, int64_t takes_over) {
  memcpy(r->pp01, pp01, n);
  r->size = (uint16_t)n;
  r->length_ms = length;
  r->start_time = start_time;
  r->takes_over = takes_over;
  r->started = false;
}

bool stand_release(Stand *s, const uint8_t *pp01, size_t n, int64_t start_time,
                   int64_t local) {
  uint32_t length = n <= STAND_MAX_SHOW ? pp_length(pp01, n) : 0;
  if (!length)
    return false;
  const StandRelease *newest = s->next.size ? &s->next : &s->playing;
  if (newest->size == n && newest->start_time == start_time &&
      !memcmp(newest->pp01, pp01, n))
    return true;
  settle(s, local);
  if (!s->synced && !s->playing.size && !s->next.size) {
    /* No time yet: play it from its beginning once the boot wait is over,
     * on the stand's own clock, until a time sample steps it into place. */
    int64_t begin = local > SYNC_WAIT_US ? local : SYNC_WAIT_US;
    s->before = s->after = (StandClock){.local = begin, .manager = start_time,
                                        .slew_until = begin};
    s->change_at = 0;
    hold(&s->playing, pp01, n, length, start_time, start_time);
    return true;
  }
  hold(&s->next, pp01, n, length, start_time, takeover(s, start_time, local));
  return true;
}

void stand_stop(Stand *s) { s->playing.size = s->next.size = 0; }

void stand_device_test(Stand *s, const char *boot, const char *offered_boot,
                       uint32_t id, const uint8_t *pp01, size_t n,
                       int64_t ttl, int64_t t1, int64_t local) {
  if (strcmp(boot, offered_boot) || id < s->test_seen)
    return;
  if (!pp01) {
    s->test_seen = id;
    s->test_size = 0;
    return;
  }
  /* Charge the whole round trip against the offer, even before clock sync. */
  if (id == s->test_seen || ttl <= 0 || ttl > 15000000 || local < t1 ||
      local - t1 >= ttl || n > sizeof(s->test))
    return;
  uint32_t length = pp_length(pp01, n);
  if (!length || pp01[12] != 1 || memcmp(pp01 + HEADER, s->mac, 6))
    return;
  memcpy(s->test, pp01, n);
  s->test_size = n;
  s->test_length_ms = length;
  s->test_seen = id;
  s->test_from = local;
  s->test_release = revision(shown(s, stand_manager_time(s, local)));
}

static int64_t test_remaining(const Stand *s, int64_t local) {
  int64_t elapsed = local - s->test_from;
  return s->test_size && elapsed >= 0 && elapsed < 120000000 &&
         revision(shown(s, stand_manager_time(s, local))) == s->test_release
             ? 120000000 - elapsed : 0;
}

/* Each exchange bounds the offset by its midpoint +/- half its RTT.
 * Project those intervals to the newest poll. The width of their intersection
 * is concave in drift: its slope is the age of the tightest upper bound
 * minus the age of the tightest lower bound. Find the middle of the range
 * maximizing this width, so queuing on either path has little influence. */
static int32_t fit_edge(const Stand *s, const StandSample *newest, bool upper_end) {
  int32_t lo = -MAX_DRIFT_PPB, hi = MAX_DRIFT_PPB;
  while (lo < hi) {
    int32_t slope = lo + (hi - lo) / 2;
    int64_t upper = INT64_MAX, lower = INT64_MIN, up_age = 0, down_age = 0;
    for (int i = 0; i < s->fit_count; i++) {
      const StandSample *p = &s->fit[i];
      int64_t age = newest->mid - p->mid;
      /* 100 ppm drifts 1 s in 2.7 h: anything further apart is a clock
       * discontinuity, or too old to trust. Also keeps the scaling in range. */
      int64_t delta = p->offset - newest->offset;
      if (delta < -1000000 || delta > 1000000)
        continue;
      int64_t offset = delta * 1000000000 + age * slope;
      int64_t radius = p->rtt * 500000000;
      if (offset + radius < upper) {
        upper = offset + radius;
        up_age = age;
      }
      if (offset - radius > lower) {
        lower = offset - radius;
        down_age = age;
      }
    }
    if (up_age > down_age || (upper_end && up_age == down_age))
      lo = slope + 1;
    else
      hi = slope;
  }
  return lo;
}

static void fit_drift(Stand *s, const StandSample *newest) {
  for (int i = 0; i < s->fit_count; i++) {
    int64_t age = newest->mid - s->fit[i].mid;
    if (age >= FIT_MIN_SPAN_US) {
      s->drift_ppb = (fit_edge(s, newest, false) + fit_edge(s, newest, true)) / 2;
      s->fitted = true;
      return;
    }
  }
}

static int64_t scaled(int64_t us, int32_t ppb) { return us * ppb / 1000000000; }

static int64_t clock_at(const StandClock *c, int64_t local) {
  int64_t since = local - c->local;
  int64_t slew_for = c->slew_until - c->local;
  int64_t slewed = since < 0 ? 0 : since < slew_for ? since : slew_for;
  return c->manager + since + scaled(since, c->drift_ppb) + scaled(slewed, c->slew_ppb);
}

/* Manager time at `local` as the best sample and the fitted drift say. */
static int64_t estimate(const Stand *s, int64_t local) {
  return local + s->best.offset + scaled(local - s->best.mid, s->drift_ppb);
}

static StandClock clock_from(const Stand *s, int64_t local) {
  return (StandClock){.local = local, .manager = estimate(s, local),
                      .slew_until = local, .drift_ppb = s->drift_ppb};
}

/* Bring the clock played by toward the estimate, from local time `now`. */
static void correct(Stand *s, int64_t now) {
  if (now < s->change_at) {
    /* A step is under way: step to the newer estimate instead. */
    s->after = clock_from(s, s->change_at);
    return;
  }
  s->before = s->after;
  int64_t error = estimate(s, now) - clock_at(&s->before, now);
  /* Nothing shows the jump unless a release plays here. */
  bool visible = showing(s, now);
  if (visible && error > -SLEW_LIMIT_US && error < SLEW_LIMIT_US) {
    int64_t size = error < 0 ? -error : error;
    s->after = (StandClock){.local = now, .manager = clock_at(&s->before, now),
                            .drift_ppb = s->drift_ppb,
                            .slew_ppb = error < 0 ? -SLEW_PPB : SLEW_PPB,
                            .slew_until = now + size * 1000000000 / SLEW_PPB};
    s->change_at = now;
  } else {
    s->change_at = s->stepped_at = visible ? now + SEEK_FADE_US : now;
    s->seek_fade = visible;
    s->after = clock_from(s, s->change_at);
    if (!visible)
      s->before = s->after;
    /* The seek fade covers the step: a release that took over doesn't fade
     * in again if the clock passes its takeover once more. */
    if (s->playing.started)
      s->playing.takes_over = INT64_MIN / 2;
  }
}

static void push_sample(StandSample *samples, uint8_t capacity, uint8_t *next,
                        uint8_t *count, StandSample sample) {
  samples[*next] = sample;
  *next = (*next + 1) % capacity;
  if (*count < capacity)
    ++*count;
}

void stand_time_sample(Stand *s, int64_t t1, int64_t t2, int64_t t3,
                       int64_t t4, bool new_connection) {
  StandSample sample = {.mid = t1 + (t4 - t1) / 2,
                        .offset = ((t2 - t1) + (t3 - t4)) / 2,
                        .rtt = (t4 - t1) - (t3 - t2)};
  if (new_connection || sample.rtt < 0 || sample.rtt > MAX_RTT_US)
    return;
  /* Age the reference even when a poll is too slow. Only the RTT of a
   * rejected exchange participates in the next window's delay threshold. */
  bool accepted = sample.rtt <= s->rtt_limit;
  s->usable[s->window_next] = accepted;
  push_sample(s->window, STAND_CLOCK_WINDOW, &s->window_next, &s->window_count,
              accepted ? sample : (StandSample){.rtt = sample.rtt});
  /* The best sample has the tightest bound on the offset now: half its round
   * trip, plus what an unknown frequency error adds over its age. Once the
   * frequency is fitted, that is the smallest round trip. */
  const StandSample *best = NULL;
  int64_t minimum = MAX_RTT_US, tightest = INT64_MAX;
  int32_t unknown_ppb = s->fitted ? FITTED_DRIFT_PPB : MAX_DRIFT_PPB;
  for (int i = 0; i < s->window_count; i++) {
    const StandSample *p = &s->window[i];
    if (p->rtt < minimum)
      minimum = p->rtt;
    int64_t age = sample.mid - p->mid;
    /* Expire old offsets after eight poll periods, retaining RTT screening. */
    if (!s->usable[i] || age > WINDOW_SPAN_US)
      continue;
    int64_t bound = p->rtt / 2 + scaled(age, unknown_ppb);
    if (bound < tightest) {
      tightest = bound;
      best = p;
    }
  }
  s->rtt_limit = 2 * minimum;
  if (!accepted)
    return;
  s->best = *best;
  push_sample(s->fit, STAND_FIT_SAMPLES, &s->fit_next, &s->fit_count, sample);
  fit_drift(s, &sample);
  settle(s, t4);
  bool first = !s->synced, was_showing = showing(s, t4);
  correct(s, t4);
  if (first) {
    s->synced = true;
    /* A release held back through the boot wait fades in now. */
    int64_t manager = clock_at(&s->after, t4);
    if (!was_showing && s->playing.size && s->playing.takes_over < manager)
      s->playing.takes_over = manager;
  }
}

int64_t stand_manager_time(const Stand *s, int64_t local) {
  return clock_at(local < s->change_at ? &s->before : &s->after, local);
}

/* Solve for a grid deadline within one continuous clock segment. */
static int64_t next_on_grid(const StandClock *clock, int64_t local) {
  int64_t manager = clock_at(clock, local);
  int64_t grid = manager - manager % STAND_FRAME_US + STAND_FRAME_US;
  int64_t at = local + (grid - manager);
  for (int i = 0; i < 2; i++)
    at += grid - clock_at(clock, at);
  /* Integer scaling can skip or repeat a microsecond. Render on the
   * first tick reaching the grid, never just before the cue changes. */
  while (clock_at(clock, at) < grid)
    at++;
  while (at > local + 1 && clock_at(clock, at - 1) >= grid)
    at--;
  return at;
}

int64_t stand_next_frame(const Stand *s, int64_t local) {
  if (local < s->change_at) {
    int64_t at = next_on_grid(&s->before, local);
    if (at < s->change_at)
      return at;
    /* A step can skip or repeat grid times. Include the change itself. */
    if (s->after.manager % STAND_FRAME_US == 0)
      return s->change_at;
    local = s->change_at;
  }
  return next_on_grid(&s->after, local);
}

void stand_boot_identity(Stand *s, uint16_t provisioned, bool has_key,
                         uint16_t stored, int64_t local) {
  s->has_key = has_key;
  s->number = stored ? stored : provisioned;
  if (s->number)
    s->number_from = local;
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
  if (!number || number == s->number)
    return false;
  /* Show a new number once, so its sticker can be fixed; Identify, if it
   * runs, shows it anyway. */
  s->number = number;
  s->number_from = local;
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

void stand_identify(Stand *s, int64_t local) { s->identify_from = local; }

void stand_hotspot(Stand *s) {
  stand_stop(s);
  s->hotspot = true;
}

void stand_set_level(Stand *s, uint8_t percent) {
  if (percent <= 100)
    s->level = percent;
}

/* Set strip pixel `p` (G, R, B, W) to `rgbw` at `percent`. */
static void put(uint8_t *p, const uint8_t rgbw[4], int64_t percent) {
  p[0] = (uint8_t)(rgbw[1] * percent / 100);
  p[1] = (uint8_t)(rgbw[0] * percent / 100);
  p[2] = (uint8_t)(rgbw[2] * percent / 100);
  p[3] = (uint8_t)(rgbw[3] * percent / 100);
}

/* The stand number, `since` µs into its display: 1 is leaf green at 90 %,
 * 0 the white LED at 20/255. */
static void show_number(const Stand *s, int64_t since, uint8_t grbw[STAND_PIXELS * 4]) {
  static const uint8_t leaf[4] = {0x75, 0xB5, 0x4B, 0}, white[4] = {0, 0, 0, 20};
  for (int i = 0; i < NUMBER_BITS && s->number >> i; i++) {
    if (since < i * NUMBER_BIT_US)
      break;
    if (s->number >> i & 1)
      put(grbw + 4 * i, leaf, 90);
    else
      put(grbw + 4 * i, white, 100);
  }
}

/* Position in release `r` at Manager time `manager`: (Manager time − start time) mod length. */
static uint32_t position_ms(const StandRelease *r, int64_t manager) {
  int64_t length = (int64_t)r->length_ms * 1000;
  int64_t since = (manager - r->start_time) % length;
  return (uint32_t)((since < 0 ? since + length : since) / 1000);
}

void stand_frame(const Stand *s, int64_t local, uint8_t grbw[STAND_PIXELS * 4]) {
  memset(grbw, 0, STAND_PIXELS * 4);
  if (s->hotspot) {
    show_number(s, NUMBER_US, grbw);
    return;
  }
  int64_t manager = stand_manager_time(s, local);
  const StandRelease *r = shown(s, manager);
  const uint8_t *xy = place(s, r);
  int64_t identifying = local - s->identify_from;
  if (local >= s->identify_from && identifying < IDENTIFY_US) {
    int64_t since = identifying % (BLINK_US + NUMBER_US);
    if (since >= BLINK_US)
      show_number(s, since - BLINK_US, grbw);
    else if (since / BLINK_HALF_US % 2 == 0)
      memset(grbw, BLINK_LEVEL, STAND_PIXELS * 4);
    return;
  }
  uint8_t rgbw[4];
  if (test_remaining(s, local)) {
    uint32_t ms = ((local - s->test_from) / 1000) % s->test_length_ms;
    pp_color(s->test, s->test_size, s->test[HEADER + 6], s->test[HEADER + 7], ms, rgbw);
    for (int i = 0; i < STAND_PIXELS; i++)
      put(grbw + 4 * i, rgbw, s->level);
    return;
  }
  if (local >= s->number_from && local - s->number_from < NUMBER_US) {
    show_number(s, local - s->number_from, grbw);
    return;
  }
  if (!xy) {
    /* No release here: the offline animation, at absolute levels, on the
     * stand's own timer, since stands needn't agree on it. */
    uint32_t length = STAND_OFFLINE_CUES * BREATH_DS * 100;
    pp_color(s->offline, STAND_OFFLINE_SHOW, 0, 0, (uint32_t)((local / 1000) % length), rgbw);
    for (int i = 0; i < STAND_PIXELS; i++)
      put(grbw + 4 * i, rgbw, 100);
    const uint8_t *status = status_color(s);
    if (status && local % STATUS_US < STATUS_ON_US)
      put(grbw + 4 * STATUS_PIXEL, status, 35);
    return;
  }
  pp_color(r->pp01, r->size, xy[0], xy[1], position_ms(r, manager), rgbw);
  int64_t gain = s->level, since = manager - r->takes_over;
  if (since >= 0 && since < FADE_IN_US)
    gain = gain * since / FADE_IN_US;
  if (r == &s->playing && s->next.size) {
    int64_t to_next = s->next.takes_over - manager;
    if (to_next < SWITCH_FADE_US)
      gain = gain * to_next / SWITCH_FADE_US;
  }
  if (s->seek_fade) {
    int64_t to_step = s->stepped_at - local;
    if (to_step > 0 && to_step < SEEK_FADE_US)
      gain = gain * to_step / SEEK_FADE_US;
    else if (to_step <= 0 && -to_step < FADE_IN_US)
      gain = gain * -to_step / FADE_IN_US;
  }
  for (int i = 0; i < STAND_PIXELS; i++)
    put(grbw + 4 * i, rgbw, gain);
}

void stand_poll_fields(const Stand *s, int64_t local, StandPollFields *out) {
  const StandRelease *r = shown(s, stand_manager_time(s, local));
  out->playing = place(s, r) ? revision(r) : 0;
  out->stored = revision(s->next.size ? &s->next : &s->playing);
  out->clock_offset = stand_manager_time(s, local) - local;
  out->clock_rtt = s->best.rtt;
  /* The offset shrinks as fast as the timer gains. */
  out->clock_ppb = -s->drift_ppb;
  out->stand_number = s->number;
  out->network = s->network;
  out->ipv4 = s->ipv4;
  out->ipv6_global = s->ipv6_global;
  out->dns = s->dns;
}

bool stand_can_download(const Stand *s, int64_t local, uint64_t revision) {
  StandPollFields f;
  stand_poll_fields(s, local, &f);
  return revision && f.playing == revision && !s->hotspot && !test_remaining(s, local) &&
         !(local >= s->identify_from && local - s->identify_from < IDENTIFY_US);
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
  stand_poll_fields(s, local, &f);
  Json j = {out, cap, 0};
  add(&j, "{\"mac\":\"");
  for (int i = 0; i < 6; i++)
    add(&j, "%02x", s->mac[i]);
  add(&j, "\",\"stand_number\":");
  add(&j, f.stand_number ? "%u" : "null", f.stand_number);
  add(&j, ",\"level\":%u", s->level);
  add(&j, ",\"firmware\":");
  add_string(&j, status->firmware);
  add(&j, ",\"build\":");
  add_string(&j, status->build);
  add(&j, ",\"boot_id\":");
  add_string(&j, status->boot_id);
  add(&j, ",\"test_seen\":%" PRIu32 ",\"test_remaining\":%" PRId64,
      s->test_seen, test_remaining(s, local));
  const char *display = s->hotspot ? "setup" :
      local >= s->identify_from && local - s->identify_from < IDENTIFY_US ? "identify" :
      test_remaining(s, local) ? "test" : f.playing ? "show" : "offline";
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
  if (s->synced) {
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
