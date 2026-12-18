#pragma once
/* Stand logic core: the stand's decisions in plain C, with no ESP-IDF calls.
 * The firmware shell forwards events into it and sends the frames it renders
 * to the strip; the host tests load the same code (tests/stand_harness.py).
 *
 * Times are µs. "Local" is the stand's own timer (esp_timer); "Manager" time is
 * Unix time as the Manager reports it. Not thread-safe: the shell serialises
 * calls. */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum {
  STAND_PIXELS = 12,
  STAND_MAX_PLACES = 255,
  STAND_MAX_CUES = 32,
  STAND_MAX_SHOW = 14 + 8 * STAND_MAX_PLACES + 13 * STAND_MAX_CUES,
};

typedef struct {
  uint8_t mac[6];
  /* The release being played: PP01 bytes and its start time (Manager µs). */
  uint8_t show[STAND_MAX_SHOW];
  uint16_t show_size;
  uint32_t length_ms;
  int64_t start_time;
  int64_t faded_in_at, identify_until; /* local µs */
  /* Manager time = local time + offset. */
  int64_t offset, rtt;
  uint8_t level; /* percent */
} Stand;

/* Fields of the next poll's body that the core decides. */
typedef struct {
  uint64_t playing; /* revision on the strip; 0 while no release plays here */
  int64_t clock_offset, clock_rtt;
} StandPollFields;

size_t stand_size(void);
void stand_init(Stand *s, const uint8_t mac[6]);

/* A release to play from `start_time` (Manager µs); `local` is the time of the
 * call. Returns false, keeping the current release, if the PP01 is invalid. */
bool stand_release(Stand *s, const uint8_t *pp01, size_t n, int64_t start_time,
                   int64_t local);

/* Drop the current release; the clock estimate stays. */
void stand_stop(Stand *s);

/* One poll's four timestamps: t1 sent and t4 received (local), t2 received and
 * t3 sent (Manager). */
void stand_time_sample(Stand *s, int64_t t1, int64_t t2, int64_t t3, int64_t t4);

/* Manager time for local time `local`, as the stand currently estimates it. */
int64_t stand_manager_time(const Stand *s, int64_t local);

void stand_identify(Stand *s, int64_t local);
void stand_set_level(Stand *s, uint8_t percent);

/* The strip at local time `local`: 12 pixels of G, R, B, W. */
void stand_frame(const Stand *s, int64_t local, uint8_t grbw[STAND_PIXELS * 4]);

void stand_poll_fields(const Stand *s, StandPollFields *out);
