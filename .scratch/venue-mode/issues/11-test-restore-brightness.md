# Test on device, Restore previous and brightness

Type: grilling
Status: open
Blocked by: 05, 07

## Question

How do the remaining stage-2 controls work? **Test on device:** the protocol reserves `test` {revision, until} (see [Stand ↔ Manager protocol](05-stand-manager-protocol.md)). What is tested (the **draft**, as an unapproved image?), on which **stand**, for how long, whether the clock still applies, and how a test ends (End test, timeout, new **release**). **Restore previous:** every release is kept, and the Manager names the revision a stand plays (ADR 0002). Is restoring a new approval of an old release's content under a new revision, with its own **start time**, and what happens to the draft? **Brightness:** the protocol reserves `level`. Is it per stand or for the whole fleet, does it belong to a release or stand apart from it, and does the offline animation stay absolute (see [Stand states](06-stand-states.md))? Where each control sits in the four tabs (see [Manager web app design](07-manager-web-app-design.md)).
