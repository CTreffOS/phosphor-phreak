# 10: Release tab

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Manager web app: Release; user stories 21–29).

**What to build:** the operator reviews the **draft**, approves it, watches "Release N starts in 0:25" turn into "playing" with how many **stands** have picked it up, and reads the release history.

**Blocked by:** 04 (An approved release reaches stands through the poll), 07 (Web shell and the Stands tab with Identify).

**Status:** ready-for-agent

- [ ] Review lists every included place with its stand and the stand's state; approve disabled with the reason when an included place is unassigned or a stand is assigned twice
- [ ] After approval: countdown to the **start time**, then "playing"; count of stands whose stored revision is the new release
- [ ] Release history
- [ ] Stage 2 controls absent
- [ ] Any new API covered by test-client tests; the tab checked by hand in a browser
