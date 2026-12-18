#include "stand.h"

#include <string.h>

extern uint32_t pp_length(const uint8_t *, size_t);
extern void pp_color(const uint8_t *, size_t, uint8_t, uint8_t, uint32_t,
                     uint8_t *);

enum { HEADER = 14, PLACE_BYTES = 8, FADE_IN_US = 300000, IDENTIFY_US = 3000000 };

size_t stand_size(void) { return sizeof(Stand); }

void stand_init(Stand *s, const uint8_t mac[6]) {
  memset(s, 0, sizeof(*s));
  memcpy(s->mac, mac, 6);
  s->level = 25;
}

static uint64_t revision(const Stand *s) {
  uint64_t v = 0;
  if (s->show_size)
    memcpy(&v, s->show + 4, 8);
  return v;
}

/* This stand's x, y in the release, or NULL without a place. */
static const uint8_t *place(const Stand *s) {
  if (!s->show_size)
    return NULL;
  for (int i = 0; i < s->show[12]; i++) {
    const uint8_t *p = s->show + HEADER + PLACE_BYTES * i;
    if (!memcmp(p, s->mac, 6))
      return p + 6;
  }
  return NULL;
}

bool stand_release(Stand *s, const uint8_t *pp01, size_t n, int64_t start_time,
                   int64_t local) {
  uint32_t length = n <= STAND_MAX_SHOW ? pp_length(pp01, n) : 0;
  if (!length)
    return false;
  memcpy(s->show, pp01, n);
  s->show_size = n;
  s->length_ms = length;
  s->start_time = start_time;
  s->faded_in_at = local;
  return true;
}

void stand_time_sample(Stand *s, int64_t t1, int64_t t2, int64_t t3,
                       int64_t t4) {
  s->offset = ((t2 - t1) + (t3 - t4)) / 2;
  s->rtt = (t4 - t1) - (t3 - t2);
}

int64_t stand_manager_time(const Stand *s, int64_t local) {
  return local + s->offset;
}

void stand_identify(Stand *s, int64_t local) {
  s->identify_until = local + IDENTIFY_US;
}

void stand_set_level(Stand *s, uint8_t percent) {
  if (percent <= 100)
    s->level = percent;
}

/* Position in the show at local time `local`: (Manager time - start) mod length. */
static uint32_t position_ms(const Stand *s, int64_t local) {
  int64_t length = (int64_t)s->length_ms * 1000;
  int64_t since = (stand_manager_time(s, local) - s->start_time) % length;
  return (uint32_t)((since < 0 ? since + length : since) / 1000);
}

void stand_frame(const Stand *s, int64_t local, uint8_t grbw[STAND_PIXELS * 4]) {
  memset(grbw, 0, STAND_PIXELS * 4);
  const uint8_t *xy = place(s);
  if (local < s->identify_until) {
    if ((local / 200000) % 2 == 0)
      memset(grbw, 55, STAND_PIXELS * 4);
    return;
  }
  if (!xy) {
    /* No release here yet: one dim white pixel walks along the strip. */
    grbw[4 * ((local / 180000) % STAND_PIXELS) + 3] = 12;
    return;
  }
  uint8_t rgbw[4];
  pp_color(s->show, s->show_size, xy[0], xy[1], position_ms(s, local), rgbw);
  int64_t gain = s->level, fade = local - s->faded_in_at;
  if (fade < FADE_IN_US)
    gain = fade > 0 ? gain * fade / FADE_IN_US : 0;
  const uint8_t pixel[4] = {rgbw[1], rgbw[0], rgbw[2], rgbw[3]};
  for (int i = 0; i < STAND_PIXELS * 4; i++)
    grbw[i] = pixel[i % 4] * gain / 100;
}

void stand_poll_fields(const Stand *s, StandPollFields *out) {
  out->stored_revision = revision(s);
  out->playing = place(s) ? revision(s) : 0;
  out->clock_offset = s->offset;
  out->clock_rtt = s->rtt;
}
