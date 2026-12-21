#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

uint32_t pp_length(const uint8_t *pp01, size_t n);

typedef struct {
  uint64_t storage[8960 / sizeof(uint64_t)];
} Playback;

typedef struct {
  int64_t identify_from, number_from;
  uint16_t number;
  uint8_t level;
  bool hotspot;
} StandDisplay;

typedef struct {
  uint64_t playing, stored;
  int64_t offset, rtt, test_remaining;
  int32_t ppb;
  bool synced, identifying;
} PlaybackReport;

bool pp_playback_init(Playback *player, size_t size, const uint8_t mac[6]);
bool pp_release(Playback *player, const uint8_t *image, size_t size, int64_t start, int64_t local);
void pp_stop(Playback *player);
bool pp_device_test(Playback *player, const uint8_t *image, size_t size, int64_t local);
void pp_time_sample(Playback *player, int64_t t1, int64_t t2, int64_t t3, int64_t t4);
int64_t pp_manager_time(const Playback *player, int64_t local);
int64_t pp_next_frame(const Playback *player, int64_t local);
void pp_report(const Playback *player, const StandDisplay *display, int64_t local, PlaybackReport *out);
void pp_frame(const Playback *player, const StandDisplay *display, int64_t local,
              const uint8_t *status, uint8_t *grbw);
