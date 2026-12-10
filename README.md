# Savant Profiles — Automatic Homes

Custom Savant (RacePoint Blueprint) component profiles and helper bridges built and
maintained by **José De Jesús — [Automatic Homes](https://automatichomesrd.com)**
(Punta Cana, Dominican Republic). All of them run in production installs.

| Folder | Device | How it talks to Savant |
|---|---|---|
| [`ezlo/`](ezlo) | Ezlo Atom / Plus / Secure Z-Wave hubs | Embedded Ruby via the script bridge (Linux host and Pro Host/macOS versions) |
| [`shelly-2pm-gen4/`](shelly-2pm-gen4) | Shelly 2PM Gen4 (switch mode, password protected) | Embedded Ruby via the script bridge, HTTP Digest SHA-256 |
| [`hikvision-intercom-ds-k1t342/`](hikvision-intercom-ds-k1t342) | Hikvision DS-K1T342 face terminal / door station | Local Python bridge (Entry + Door Lock + live MJPEG) |
| [`hikvision-dt60p-led/`](hikvision-dt60p-led) | Hikvision DS-DT60P LED wall controller | Local Python bridge (HDMI program switching) |
| [`script-bridge/`](script-bridge) | M2 script-bridge v2 | Launches the Ruby scripts embedded in the profiles above |

Related projects:
- [savant_home_assistant_update](https://github.com/jfermin1987/savant_home_assistant_update) — Home Assistant ↔ Savant proxy (lighting, HVAC, shades, locks, scenes).
- [Ezlo-hub-profile](https://github.com/jfermin1987/Ezlo-hub-profile) — earlier Ezlo profile releases.

## Quick start (profiles that use the script bridge)

1. Add `script-bridge/m2_script-bridge v2.xml` to the Savant host in Blueprint (one per host).
   On a Pro Host with MacPorts Ruby 3.3 use `m2_script-bridge_v2_PROHOST_MACPORTS_RUBY33.xml`.
2. Add the device profile (Ezlo, Shelly…) and wire its Ethernet to **127.0.0.1**.
3. Fill the device IP / credentials in the component's **State Variables** — never inside the XML.
4. Generate services and deploy.

## Security

No credentials are stored in this repository. Bridges read secrets from environment
variables (see each folder's README). If you fork this, keep it that way.

## Credits

- Script bridge based on [benumc/rubi](https://github.com/benumc/rubi) (MIT License, © 2022 benumc).
- Ezlo profile originally developed by M2 AV Consulting; modified and optimized by Automatic Homes.

Issues and pull requests are welcome.
