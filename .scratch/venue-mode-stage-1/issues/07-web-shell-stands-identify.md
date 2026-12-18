# 07: Web shell and the Stands tab with Identify

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Manager web app; user stories 30–40).

**What to build:** the operator opens the **Manager** in a browser, sees the four-tab page in the 40C3 style, and on the Stands tab (designed for a phone) watches every **stand** live and presses Identify; the stand gets the raised counter on its next poll.

**Blocked by:** 03 (Manager answers signed stand polls).

**Status:** ready-for-agent

- [ ] Static files served by Starlette: plain HTML, CSS, ES modules, no framework, no build step, no third-party requests; Hack and Jersey 10 from the editor's fonts; studio palette as CSS variables; English UI
- [ ] Four tabs (Room, Timeline, Stands, Release); tabs not built yet may be empty
- [ ] Stand list API and tab: stand number with a renumbered badge, place number and place name, what it plays (release N / offline animation / waiting for start), last seen, network and address families, signal, free heap, clock offset and ppm, firmware; MAC and boot ID in an expandable row
- [ ] Problems first (not seen, refused, renumbered); refresh every 2 s with a plain fetch; dead stands stay listed as not seen
- [ ] Identify per row raises that stand's counter (JSON + `X-Manager: 1`)
- [ ] Tests through the test client for the stand list and Identify APIs; the page checked by hand in a browser at phone width
