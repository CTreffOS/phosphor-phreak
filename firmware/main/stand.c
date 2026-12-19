#include "stand.h"

#include <string.h>

#include "engine.h"

enum { HEADER = 14, PLACE_BYTES = 8, FADE_IN_US = 300000, IDENTIFY_US = 3000000 };
/* A poll slower than this says little about the time. */
enum { MAX_RTT_US = 200000 };
/* The frequency is fitted over the last 10 min once samples span 2 min, and
 * a crystal is trusted to within 100 ppm. */
enum { FIT_SPAN_US = 600000000, FIT_MIN_SPAN_US = 120000000, MAX_DRIFT_PPB = 100000 };
/* Errors under 125 ms are slewed at 1.6 %; larger ones step, fading out over
 * 150 ms first while a show plays. */
enum { SLEW_LIMIT_US = 125000, SLEW_PPB = 16000000, SEEK_FADE_US = 150000 };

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

void stand_stop(Stand *s) { s->show_size = 0; }

/* Least squares of offset against local time over the last 10 min. */
static void fit_drift(Stand *s, const StandSample *newest) {
  double n = 0, sx = 0, sy = 0, sxx = 0, sxy = 0, oldest = 0;
  for (int i = 0; i < s->fit_count; i++) {
    const StandSample *p = &s->fit[i];
    double x = (double)(p->mid - newest->mid); /* µs, <= 0 */
    if (x < -FIT_SPAN_US)
      continue;
    double y = (double)(p->offset - newest->offset);
    n += 1, sx += x, sy += y, sxx += x * x, sxy += x * y;
    if (x < oldest)
      oldest = x;
  }
  double spread = n * sxx - sx * sx;
  if (oldest > -FIT_MIN_SPAN_US || spread <= 0)
    return;
  double ppb = (n * sxy - sx * sy) / spread * 1e9;
  s->drift_ppb = ppb > MAX_DRIFT_PPB    ? MAX_DRIFT_PPB
                 : ppb < -MAX_DRIFT_PPB ? -MAX_DRIFT_PPB
                                        : (int32_t)ppb;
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
  if (now < s->switch_at) {
    /* A step is under way: step to the newer estimate instead. */
    s->after = clock_from(s, s->switch_at);
    return;
  }
  s->before = s->after;
  int64_t error = estimate(s, now) - clock_at(&s->before, now);
  /* Nothing shows the jump unless a show plays here. */
  bool showing = place(s) != NULL;
  if (showing && error > -SLEW_LIMIT_US && error < SLEW_LIMIT_US) {
    int64_t size = error < 0 ? -error : error;
    s->after = (StandClock){.local = now, .manager = clock_at(&s->before, now),
                            .drift_ppb = s->drift_ppb,
                            .slew_ppb = error < 0 ? -SLEW_PPB : SLEW_PPB,
                            .slew_until = now + size * 1000000000 / SLEW_PPB};
    s->switch_at = now;
    s->seek_fade = false;
  } else {
    s->switch_at = showing ? now + SEEK_FADE_US : now;
    s->seek_fade = showing;
    s->after = clock_from(s, s->switch_at);
    if (!showing)
      s->before = s->after;
  }
}

void stand_time_sample(Stand *s, int64_t t1, int64_t t2, int64_t t3,
                       int64_t t4, bool new_connection) {
  StandSample sample = {.mid = t1 + (t4 - t1) / 2,
                        .offset = ((t2 - t1) + (t3 - t4)) / 2,
                        .rtt = (t4 - t1) - (t3 - t2)};
  if (new_connection || sample.rtt < 0 || sample.rtt > MAX_RTT_US)
    return;
  s->window[s->window_next] = sample;
  s->window_next = (s->window_next + 1) % STAND_CLOCK_WINDOW;
  if (s->window_count < STAND_CLOCK_WINDOW)
    s->window_count++;
  const StandSample *best = &s->window[0];
  for (int i = 1; i < s->window_count; i++)
    if (s->window[i].rtt < best->rtt)
      best = &s->window[i];
  s->best = *best;
  if (sample.rtt <= 2 * best->rtt) {
    s->fit[s->fit_next] = sample;
    s->fit_next = (s->fit_next + 1) % STAND_FIT_SAMPLES;
    if (s->fit_count < STAND_FIT_SAMPLES)
      s->fit_count++;
    fit_drift(s, &sample);
  }
  correct(s, t4);
}

int64_t stand_manager_time(const Stand *s, int64_t local) {
  return clock_at(local < s->switch_at ? &s->before : &s->after, local);
}

int64_t stand_next_frame(const Stand *s, int64_t local) {
  int64_t manager = stand_manager_time(s, local);
  int64_t grid = manager - manager % STAND_FRAME_US + STAND_FRAME_US;
  /* The clock runs within a few % of the timer: two corrections land on it. */
  int64_t at = local + (grid - manager);
  for (int i = 0; i < 2; i++)
    at += grid - stand_manager_time(s, at);
  return at > local ? at : local + 1;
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
    /* No place in a release: a dim white pixel walks along the strip until
     * the offline animation replaces it (ticket 13). */
    grbw[4 * ((local / 180000) % STAND_PIXELS) + 3] = 12;
    return;
  }
  uint8_t rgbw[4];
  pp_color(s->show, s->show_size, xy[0], xy[1], position_ms(s, local), rgbw);
  int64_t gain = s->level, fade = local - s->faded_in_at;
  if (fade < FADE_IN_US)
    gain = fade > 0 ? gain * fade / FADE_IN_US : 0;
  if (s->seek_fade) {
    int64_t to_step = s->switch_at - local;
    if (to_step > 0 && to_step < SEEK_FADE_US)
      gain = gain * to_step / SEEK_FADE_US;
    else if (to_step <= 0 && -to_step < FADE_IN_US)
      gain = gain * -to_step / FADE_IN_US;
  }
  const uint8_t pixel[4] = {rgbw[1], rgbw[0], rgbw[2], rgbw[3]};
  for (int i = 0; i < STAND_PIXELS * 4; i++)
    grbw[i] = pixel[i % 4] * gain / 100;
}

void stand_poll_fields(const Stand *s, int64_t local, StandPollFields *out) {
  out->playing = place(s) ? revision(s) : 0;
  out->clock_offset = stand_manager_time(s, local) - local;
  out->clock_rtt = s->best.rtt;
  /* The offset shrinks as fast as the timer gains. */
  out->clock_ppb = -s->drift_ppb;
}
