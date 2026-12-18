# Firmware updates through the Manager

Type: grilling
Status: open
Blocked by: 05, 08

## Question

How do **stands** get new firmware through the **Manager** in stage 2, keeping today's safeguards (test on one playing stand first, roll back if unconfirmed, roll out one by one)? The protocol reserves a `firmware` {version, sha256, url} response field and `GET /stand/v1/firmware/<sha>` fetched in ranges and signed like a poll (see [Stand ↔ Manager protocol](05-stand-manager-protocol.md)). The firmware rollback check (`pending_firmware`) stays (see [Stand states](06-stand-states.md)). Decide: how a firmware image reaches the Manager (upload in the UI, built on the VPS?); whether images are signed beyond TLS, given the build now holds no secret (see [Per-stand USB provisioning script](08-usb-provisioning-script.md)); how the stand confirms (poll field, while playing a release, within 120 s); how the Manager picks the test stand and paces the rollout; what happens to a stand mid-download when Wi-Fi drops; and what the operator sees on the Stands tab.
