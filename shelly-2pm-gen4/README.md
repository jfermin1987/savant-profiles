# Shelly 2PM Gen4 — Savant profile (Digest auth)

Two independent light/relay outputs (Address1 `0` and `1`) with the Shelly kept
**password protected**. The Ruby bridge embedded in the XML does HTTP Digest SHA-256.

**Requirements:** `script-bridge` profile on the same host, `/usr/bin/ruby`, Savant 10.5+.

**Setup**
1. Copy the file to the host's `componentProfiles` with this exact name: `shelly_ah2pmgen4digestbridge.xml`.
2. In Blueprint wire the component's Ethernet to `127.0.0.1`.
3. State Variables: `ShellyIP` (IPv4) and `ShellyPassword` (user is always `admin`).
4. Lighting data table: Address1 = `0` or `1`.

Feedback is polled every 15 s and after each command. Shade Up/Down map to on/off only.
Note: State Variables and RPM Terminal can show the password to authorized installers.
