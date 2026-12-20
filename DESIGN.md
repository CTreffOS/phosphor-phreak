---
name: Phosphor Phreak
colors:
  ink: "#031202"
  paper: "#DFEED5"
  primary: "#75B54B"
  rule: "#3B5831"
  lilac: "#B78FBF"
  dark-workspace: "#10240E"
  dark-control: "#1B3418"
  dark-readout: "#B1CD9E"
  dark-outline: "#719467"
typography:
  heading:
    fontFamily: Jersey 10
    fontSize: 28px
  body:
    fontFamily: Hack
    fontSize: 14px
    lineHeight: 1.4
rounded:
  control: 3px
spacing:
  small: 8px
  medium: 12px
  large: 16px
components:
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
  mast:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
  notice:
    backgroundColor: "{colors.lilac}"
    textColor: "{colors.ink}"
  summary:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.rule}"
  summary-dark:
    backgroundColor: "{colors.dark-workspace}"
    textColor: "{colors.dark-readout}"
  button-outline-dark:
    backgroundColor: "{colors.dark-control}"
    textColor: "{colors.paper}"
  divider-dark:
    backgroundColor: "{colors.dark-outline}"
---

## Overview

The Manager follows the [40C3 visual identity](https://events.ccc.de/congress/2026/infos/styleguide/).
Use the [style guide](https://events.ccc.de/congress/2026/infos/styleguide/latest/Styleguide.pdf),
pages 2 and 3, for type and screen colors. The operator needs to read a stand
number, check a cue and find the next action at a glance.

## Colors

Use ink (B) on paper (A) for the light workspace. Reserve leaf (0) for
primary actions and selection marks. Use rule (9) for borders and secondary
text, and lilac (3) for notices and focus on the dark header. Pair each
status color with a label or symbol.

The four dark tokens are local shades for the Manager. Use paper for
dark-mode text. Keep the header and primary button colors in both themes.
Follow the system by default and respect the Manager's saved override.
Keep the room grid legible in both modes. Cue swatches and simulated LEDs
represent show data and must retain the operator's colors.

## Typography

Use bundled Jersey 10 for the wordmark and section headings. Use bundled
Hack for labels, readings, controls and body copy (14px).
Use bold Hack for emphasis. Keep numbers aligned and allow long names to wrap.

## Layout and components

Keep controls close to the map or preview they affect. Stack the inspector
below the canvas on phones. Use thin borders, compact spacing and a visible
keyboard focus outline. Give standard buttons and tabs at least 40px height.

In the Manager, use shadcn/ui with Base UI. Keep colors in
[manager.css](manager/frontend/src/manager.css) and use semantic utilities
such as `bg-primary` and `text-primary-foreground`. Add variants to shared
components; use `className` for placement and `cn` for conditional classes.

## Verification

When the Congress guide changes, compare its sRGB values and fonts with
these tokens and the Manager stylesheet before updating them together. Run
`pnpm run build` in `manager/frontend` for shadcn lint and type checking.
The Python suite checks these tokens against the Manager stylesheet.
Inspect light and dark views at phone and desktop widths, including focus,
disabled controls and errors.
