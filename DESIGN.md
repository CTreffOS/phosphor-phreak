---
name: Phosphor Phreak
colors:
  ink: "#031202"
  paper: "#DFEED5"
  primary: "#75B54B"
  rule: "#3B5831"
  lilac: "#B78FBF"
  grid: "#243B21"
  scale: "#87AB82"
  ring: "#7DAD82"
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
  room-grid:
    backgroundColor: "{colors.grid}"
    textColor: "{colors.scale}"
  place-ring:
    backgroundColor: "{colors.ring}"
---

## Overview

The Manager uses [40C3 fonts and colors](https://events.ccc.de/congress/2026/infos/styleguide/).
See pages 2 and 3 of the [style guide](https://events.ccc.de/congress/2026/infos/styleguide/latest/Styleguide.pdf).
Keep stand numbers and cue names visible beside their controls.

## Colors

| 40C3 color | Manager name | Use |
| --- | --- | --- |
| B | Ink | Light theme text and the header background |
| A | Paper | Light workspace, dark theme text and header text |
| 0 | Leaf | Primary actions, selected cues, included places and positive status marks |
| 9 | Rule | Light theme borders and secondary text |
| 3 | Lilac | Notices and keyboard focus in the header |

The Manager adds four dark shades for the workspace, controls, readouts
and outlines. Keep the header and primary button colors the same in both
themes. Follow the system theme unless the operator saved an override.

The room map uses three fixed shades on ink for grid lines, scale labels
and place rings. Use leaf for the landmark and lilac for unassigned places.
Pair each status color with a label or symbol. Keep the room grid legible
in both themes. Theme changes must preserve cue swatches and simulated LED colors.

## Typography

Use the bundled fonts. Set the wordmark and section headings in Jersey 10.
Use 14px Hack for labels, readings, controls and body text. Use bold Hack for
emphasis. Align numbers and let long names wrap.

## Layout and components

Keep controls close to the map or preview they affect. Stack the inspector
below the canvas on phones. Use thin borders, compact spacing and a visible
keyboard focus outline. Make standard buttons and tabs at least 40px tall.

Use shadcn/ui with Base UI. Define colors in
[manager.css](manager/frontend/src/manager.css) and use semantic utilities
such as `bg-primary` and `text-primary-foreground`. Add variants to shared
components. Use `className` for placement and `cn` for conditional classes.

## Verification

When the Congress guide changes, update the sRGB colors and fonts here
and in the Manager stylesheet together. The Python tests compare the
stylesheet's color values and font families with this file.

In `manager/frontend`, run `pnpm run lint:design` to validate this file.
Run `pnpm run build` to check component styles and TypeScript before bundling.
Check keyboard focus, disabled controls and errors in both themes at phone
and desktop widths.
