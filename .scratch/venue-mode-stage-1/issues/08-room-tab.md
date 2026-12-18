# 08: Room tab

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Manager web app: Room; Draft handling; user stories 3–12).

**What to build:** the operator lays out **places** on the room plan, names them, assigns **stands** by **stand number**, and identifies a stand from the side panel; every edit autosaves to the **draft**.

**Blocked by:** 04 (An approved release reaches stands through the poll), 07 (Web shell and the Stands tab with Identify).

**Status:** ready-for-agent

- [ ] Canvas plan with grid and 0–1 coordinates (ported from the GTK room map): select, drag to move, add places, include/exclude
- [ ] Side panel: editable **place name**, assigned stand picked by stand number, Identify for that stand
- [ ] Assigning a stand that's at another place moves it, leaves the old place unassigned, and shows a notice; swapping a stand keeps the place's identity and name
- [ ] Autosave debounced about 500 ms; a 409 reloads the draft with a notice
- [ ] "Reset draft to current release" with a confirm
- [ ] API rules covered by test-client tests; the canvas checked by hand in a browser
