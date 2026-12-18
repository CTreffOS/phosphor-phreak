# Testing before and at the event

Type: grilling
Status: open

## Question

What must be proven before 26 Dec, and how? Stands can already poll the **Manager** over a home **test network** (see [Stand states](06-stand-states.md)), but the 40C3 network itself (WPA3 802.1X with EAP-TTLS/PAP, IPv6-mostly with NAT64) only exists at the event. Decide whether to build a local stand-in (hostapd + FreeRADIUS with TTLS/PAP and a Let's Encrypt-style chain to ISRG Root X1, an IPv6-only network with NAT64/DNS64) or rely on on-site checks, and what each must prove. Also decide the on-site checklist and its order: which channels 40C3 uses on 2.4 GHz, whether `outboundonly` offers IPv4, how the router advertises IPv6, whether RADIUS sends the intermediate certificate, heap headroom while a show runs, round-trip times to the Manager, each stand's crystal error, the spread between stands filmed at 240 fps. And the Manager's own readiness: DNS records for `manager.phosphor-phreak.de` (AAAA at minimum), the Let's Encrypt RSA chain, chrony on the host.
