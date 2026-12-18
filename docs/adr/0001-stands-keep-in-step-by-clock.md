# Stands keep in step by clock, not by talking to each other

At 40C3 the stands must join the venue's 802.1X network. There they may connect to access points on different channels, devices may not be able to reach each other, and the venue asks for no extra airtime. ESP-NOW group sync needs every stand on one fixed channel and broadcasts several times a second, so we removed it. Each stand now derives its show position from a shared clock (time from NTP or the **Manager**) and gets releases by polling the Manager.

## Considered Options

- **Keep ESP-NOW as an extra layer:** rejected. It costs airtime the venue asked us not to use, and it only works when stands happen to share a channel.
- **Stands talk to each other over the venue network:** rejected. The venue may isolate devices from each other.
