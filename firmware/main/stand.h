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
  STAND_FRAME_US = 25000,
  /* A stand polls the Manager every 5 s. */
  STAND_POLL_US = 5000000,
  STAND_CLOCK_WINDOW = 8,
  /* The frequency fit's samples: 10 min of polls and a margin. */
  STAND_FIT_SAMPLES = 600000000 / STAND_POLL_US + 8,
  STAND_MAX_PLACES = 255,
  STAND_MAX_CUES = 32,
  STAND_MAX_SHOW = 14 + 8 * STAND_MAX_PLACES + 13 * STAND_MAX_CUES,
  /* The offline animation: a PP01 show of one place and 24 cues. */
  STAND_OFFLINE_CUES = 24,
  STAND_OFFLINE_SHOW = 14 + 8 + 13 * STAND_OFFLINE_CUES,
};

/* The network a stand is on: none (not joined, or no address), or an address
 * on 40C3 or on the test network. */
typedef enum { STAND_NETWORK_NONE, STAND_NETWORK_40C3, STAND_NETWORK_TEST } StandNetwork;

/* How the stand's last poll went, for the status pixel. */
typedef enum {
  STAND_POLL_NONE, /* none answered on this network yet */
  STAND_POLL_ANSWERED,
  STAND_POLL_UNREACHABLE,
  STAND_POLL_REFUSED,
} StandPoll;

/* One poll exchange: Manager − local time at the local midpoint `mid`. */
typedef struct {
  int64_t mid, offset, rtt;
} StandSample;

/* The clock a stand plays by, from local time `local` on: Manager time
 * `manager` there, running `drift_ppb` off the local timer, plus a slew of
 * `slew_ppb` until local time `slew_until`. */
typedef struct {
  int64_t local, manager, slew_until;
  int32_t drift_ppb, slew_ppb;
} StandClock;

/* A release the stand holds: PP01 bytes and its start time (Manager µs). It
 * takes over the strip at `takes_over` (Manager µs): its start time, or when
 * it arrived if that had passed. Once `started`, it stays on even if the clock
 * steps back. Empty while `size` is 0. */
typedef struct {
  uint8_t pp01[STAND_MAX_SHOW];
  uint16_t size;
  uint32_t length_ms;
  int64_t start_time, takes_over;
  bool started;
} StandRelease;

typedef struct {
  uint8_t mac[6];
  /* The release playing, and the newest one, which takes over from it. */
  StandRelease playing, next;
  /* Identify runs from local time `identify_from`. `identify_seen` is the
   * Manager's counter as last seen, once `answered` since boot. */
  int64_t identify_from;
  uint32_t identify_seen;
  bool answered;
  /* The stand number (0 without one), shown from local time `number_from`. */
  uint16_t number;
  int64_t number_from;
  /* Whether a time sample has set the clock since boot. */
  bool synced;
  /* The last eight exchanges under 200 ms, oldest overwritten first. One
   * over 2x the window's minimum keeps only its round trip, so a lasting rise
   * in latency becomes the new minimum; `usable` marks the others. */
  StandSample window[STAND_CLOCK_WINDOW];
  uint8_t window_count, window_next;
  bool usable[STAND_CLOCK_WINDOW];
  /* 2x the window's minimum round trip: the slowest exchange accepted next. */
  int64_t rtt_limit;
  /* Samples for the frequency fit: those within 2x the window's minimum,
   * the most recent kept however old, so a fit spans an outage. */
  StandSample fit[STAND_FIT_SAMPLES];
  uint8_t fit_count, fit_next;
  /* How fast the offset changes, in ns per second of local time (ppb). */
  int32_t drift_ppb;
  bool fitted; /* whether drift_ppb has been fitted yet */
  /* The window's best sample. */
  StandSample best;
  /* The clock played by: `before` until local time `change_at`, then `after`.
   * The latest step, at `stepped_at`, faded out before and in after it if
   * `seek_fade`. */
  StandClock before, after;
  int64_t change_at, stepped_at;
  bool seek_fade;
  uint8_t level; /* percent */
  /* Whether the identity record holds a key; the network; the last poll. */
  bool has_key;
  StandNetwork network;
  StandPoll poll;
  /* The offline animation, built at stand_init. */
  uint8_t offline[STAND_OFFLINE_SHOW];
} Stand;

/* Fields of the next poll's body that the core decides. */
typedef struct {
  uint64_t playing; /* revision on the strip; 0 while no release plays here */
  uint64_t stored;  /* the newest release's revision; 0 without one */
  int64_t clock_offset, clock_rtt;
  int32_t clock_ppb; /* how fast the stand's timer runs against the Manager's */
  uint16_t stand_number; /* 0 without one */
} StandPollFields;

size_t stand_size(void);
void stand_init(Stand *s, const uint8_t mac[6]);

/* The release the Manager names, to play from `start_time` (Manager µs), even
 * one older than what plays; `local` is the time of the call. Until then the
 * current release keeps playing; a start time already passed plays at once at
 * the matching position. Naming the newest release again changes nothing.
 *
 * Before the first time sample, the first release (at boot, from storage)
 * keeps the strip on the offline animation for up to 30 s, then plays from its
 * beginning on the stand's own clock. A later one is timed by that clock until
 * the first sample, then by the Manager's: hand over a stored previous release
 * before the newest. Returns false, keeping what it has, if the PP01 is
 * invalid. */
bool stand_release(Stand *s, const uint8_t *pp01, size_t n, int64_t start_time,
                   int64_t local);

/* Drop the releases; the clock estimate stays. */
void stand_stop(Stand *s);

/* One poll's four timestamps: t1 sent and t4 received (local), t2 received and
 * t3 sent (Manager). Call it as soon as the answer arrives: a correction
 * starts at t4. `new_connection` is set for the first poll over a new
 * connection, whose handshake makes its round trip meaningless. */
void stand_time_sample(Stand *s, int64_t t1, int64_t t2, int64_t t3, int64_t t4,
                       bool new_connection);

/* Manager time for local time `local`, as the stand currently estimates it. */
int64_t stand_manager_time(const Stand *s, int64_t local);

/* The local time of the next frame after `local`: frames fall every
 * STAND_FRAME_US of Manager time, so every stand shows them together. */
int64_t stand_next_frame(const Stand *s, int64_t local);

/* At boot: the identity record's stand number and whether it holds a key
 * (0 and false without a valid record), and a number the Manager sent before,
 * from NVS (0 if none), which wins. */
void stand_boot_identity(Stand *s, uint16_t provisioned, bool has_key,
                         uint16_t stored, int64_t local);

/* The network changed: polls start over on it, though a refusal stands until
 * the Manager answers. */
void stand_network(Stand *s, StandNetwork network);

/* A poll failed: the Manager couldn't be reached, or `refused` the stand. */
void stand_poll_failed(Stand *s, bool refused);

/* The Manager's answer to a poll: the stand's number (0 if none) and its
 * Identify counter. A rise in the counter runs Identify, except on the first
 * answer after boot, which takes the counter over. Returns true if the stand
 * number changed, for the shell to store. */
bool stand_poll_answer(Stand *s, uint16_t number, uint32_t identify, int64_t local);

/* Identify, from `local`: blink, stand number, blink, stand number, 14 s in
 * all, over whatever shows, which then shows again. */
void stand_identify(Stand *s, int64_t local);
void stand_set_level(Stand *s, uint8_t percent);

/* The strip at local time `local`: 12 pixels of G, R, B, W. */
void stand_frame(const Stand *s, int64_t local, uint8_t grbw[STAND_PIXELS * 4]);

/* The poll fields at local time `local`. */
void stand_poll_fields(const Stand *s, int64_t local, StandPollFields *out);
