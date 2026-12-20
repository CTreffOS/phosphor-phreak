#pragma once
/* The shared effect engine, firmware/engine.rs. PP01 is validated by
 * pp_length (0 = invalid); pp_color expects a validated show. Times are ms. */
#include <stddef.h>
#include <stdint.h>

uint32_t pp_length(const uint8_t *pp01, size_t n);
uint64_t pp_revision(const uint8_t *pp01, size_t n);
/* Returns x,y within pp01 or NULL. A device test requires a single place. */
const uint8_t *pp_place(const uint8_t *pp01, size_t n, const uint8_t mac[6]);
const uint8_t *pp_test_place(const uint8_t *pp01, size_t n, const uint8_t mac[6]);
void pp_offline(int64_t local_ms, uint8_t rgbw[4]);
void pp_color(const uint8_t *pp01, size_t n, uint8_t x, uint8_t y, uint32_t t,
              uint8_t rgbw[4]);
