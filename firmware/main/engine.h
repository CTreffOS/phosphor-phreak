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
  uint32_t network, dns, identify_seen;
  uint8_t poll, unreachable;
  bool answered, has_key, ipv4, ipv6_global;
} StandConnection;

void pp_boot_identity(StandConnection *connection, StandDisplay *display, uint16_t provisioned,
                      bool has_key, uint16_t stored, int64_t local);
void pp_network(StandConnection *connection, uint32_t network);
void pp_poll_failed(StandConnection *connection, bool refused);
bool pp_poll_answer(StandConnection *connection, StandDisplay *display, uint16_t number,
                    uint32_t identify, int64_t local);
int64_t pp_poll_wait(const StandConnection *connection, uint32_t random);

typedef struct {
  uint64_t playing, stored;
  int64_t offset, rtt, test_remaining;
  int32_t ppb;
  bool synced, identifying;
} PlaybackReport;

bool pp_playback_init(Playback *player, size_t size, const uint8_t mac[6]);
bool pp_release(Playback *player, const uint8_t *image, size_t size, int64_t start, int64_t local);
void pp_stop(Playback *player);
void pp_offer_test(Playback *player, uint32_t *seen, const char *boot, const char *target,
                   uint32_t id, const uint8_t *image, size_t size, int64_t ttl,
                   int64_t t1, int64_t local);
void pp_time_sample(Playback *player, int64_t t1, int64_t t2, int64_t t3, int64_t t4);
int64_t pp_manager_time(const Playback *player, int64_t local);
int64_t pp_next_frame(const Playback *player, int64_t local);
void pp_report(const Playback *player, const StandDisplay *display, int64_t local, PlaybackReport *out);
bool pp_can_download(const Playback *player, const StandDisplay *display, int64_t local,
                     uint64_t revision);
void pp_frame(const Playback *player, const StandDisplay *display, int64_t local,
              const StandConnection *connection, uint8_t *grbw);
