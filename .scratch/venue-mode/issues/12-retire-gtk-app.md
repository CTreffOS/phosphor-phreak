# Retiring the GTK app, enroll.py and hotspot enrollment

Type: grilling
Status: open

## Question

The GTK app was never in use (see [Manager web app design](07-manager-web-app-design.md)), so what goes, and what do README and `AGENTS.md` say afterwards? Decide which of `editor/` goes (`editor.py`, `workbench.py`, `fleet.py`, `releases.py`, `simulation.py`, the Flatpak/bundle files) and which modules stay because the **Manager** imports them (`show.py`, `plan.py`, `stand_name.py`; see [Manager server design](03-manager-server-design.md)), and whether those move into `manager/`. Also `firmware/enroll.py`, hotspot enrollment in `wifi_setup.c` beyond the **test network** page, `rollout.sh`, `flotte.example.txt`, and the tests that cover removed code. Then how the README (German today) and the `AGENTS.md` verification steps describe the new flow: deploy the Manager, provision stands, test on the travel router, check on site.
