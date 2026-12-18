#pragma once
/* The shared effect engine, firmware/engine.rs. PP01 is validated by
 * pp_length (0 = invalid); pp_color expects a validated show. Times are ms. */
#include <stddef.h>
#include <stdint.h>

uint32_t pp_length(const uint8_t *pp01, size_t n);
void pp_color(const uint8_t *pp01, size_t n, uint8_t x, uint8_t y, uint32_t t,
              uint8_t rgbw[4]);
