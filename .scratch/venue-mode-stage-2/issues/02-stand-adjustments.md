# 02: Stand adjustments

Spec: [Stage 2](../spec.md), stories 17–20.

**What to build:** An operator can dim an individual stand and see its effective output. The adjustment travels with the hardware when assignments change.

**Blocked by:** 01 (Fleet brightness)

**Status:** resolved

- [x] On Stands, save a 0–100% adjustment on slider release, default 100%. Persist by hardware identity. Display the product of fleet brightness and adjustment: 25% × 80% gives 20%.
- [x] Recompute on either change, confirm the effective level through polls and preserve it on offline reboot. Reassignment never transfers a correction to replacement hardware.
- [x] Check phone-sized controls and test two stands through the Manager: independent levels, changing the fleet slider, zero, persistence, reassignment, a new release and delayed confirmation. Preserve the dedicated white channel and fixed indicator levels.

## Comments

Verification on `s2-02`: `FleetBrightness` passed with two native stands,
signed polls, swapped places, Manager restart and simulated offline boot.
The existing integer level uses nearest-percent rounding (halves up).
Playwright Chromium at 360 × 800 with a temporary Manager and two synthetic
stands verified both 01 and 02 sliders: touch drags survived a refresh,
each release saved once, 25% × 80% showed 20%, changing fleet to 50% showed
40%, and a zero adjustment survived reload. Checked pending, confirmed and
unsupported states, 44 px controls and no horizontal overflow. No hardware
was flashed or tested.

After merging `c36a735`, rebuilt native and WebAssembly engines, reran the
phone check and passed all 311 Python tests and the `stands.js` syntax check.

Stage 2 review follow-up: new databases declare the adjustment default and
range in the stand schema. The same migration still adds the column to
existing databases that lack it.
