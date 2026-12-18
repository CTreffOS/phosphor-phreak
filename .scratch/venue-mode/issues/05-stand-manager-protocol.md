# Stand ↔ Manager protocol

Type: grilling
Status: open
Blocked by: 01, 02, 03

## Question

How do **stands** talk to the **Manager**? Decide the transport (HTTPS polling, long polling, or another protocol that works through `outboundonly` and NAT64), the poll interval, and what a poll returns: current **release** (or only its revision, then a download), time, and commands such as Identify. Also decide how stands report status (firmware version, boot ID, revision playing, signal), how a stand proves it is genuine (reuse the fleet key HMAC from `node.c`?), and how the stand verifies the server (TLS certificate pinning vs. CA bundle). A poll also reports the stand's stored **stand number**, and the response carries the Manager's, using the authority rules in [Manager server design](03-manager-server-design.md); stand paths sit under one prefix, outside the operator's basicauth. The Manager's certificate chains to ISRG Root X1 (RSA key). Stage 2's firmware updates must fit in later without redesign.
