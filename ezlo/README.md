# Ezlo Hub — Savant profile

Controls Ezlo Atom / Plus / Secure hubs locally (hub API on port 17000) from Savant:
lights, dimmers, locks, thermostats, shades, sensors and the security panel, with a
local cache for fast feedback.

| Folder | Host | File |
|---|---|---|
| `linux/` | Savant Linux hosts | `ezlo_hub-cache-v3-11.xml` |
| `prohost/` | Pro Host (macOS, MacPorts Ruby 3.3) | `ezlo_hub_PROHOST_MACPORTS_RUBY33_CACHE-3-4.xml` + install guide (Spanish, `.docx`) |

**Setup:** install `script-bridge` on the host, add this profile wired to `127.0.0.1`,
then enter the hub's `Username`, `Password` and `Serial_ID` in the State Variables.
Device IDs in the data tables are the Ezlo item/device IDs.

Originally developed by M2 AV Consulting; modified and optimized by José De Jesús (Automatic Homes).
