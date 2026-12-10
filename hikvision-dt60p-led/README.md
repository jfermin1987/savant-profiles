# Hikvision DT60P / Savant — Fixed Profile v1.4.0

## What was fixed
- HDMI selection actions now live under `custom_component_actions`, which is the location Savant resolves for actions referenced by `action_to_select`.
- `always_repeat_input_selection` is enabled, so a second source-selection request is not suppressed.
- Power commands moved to `universal_component_actions`, with a valid power state variable.
- The analog output is declared as `rca_stereo`, a valid Savant StandardWire stereo media type.
- The profile no longer contains `QueryPowerStatus`; that was the reason you were repeatedly seeing only `GET /screen/status`.
- The updated bridge preserves the existing Hikvision API and Digest flow but adds inbound request logging, threaded handling, real HTTP failure propagation for status, and `/input/hdmi1`/`/input/hdmi2` aliases.

## Important audio caveat
The profile creates a valid analog stereo output in Blueprint. A physical Sonos Arc has no analog line-level input, so it cannot be connected directly to the DT60P analog output. Use a Sonos Port/Amp or a compatible analog-to-HDMI/eARC path for actual audio.

## Credentials (required)
The bridge no longer stores the controller password in the code. Set it in the service:

```bash
sudo systemctl edit hikvision-dt60p-bridge
# add:
[Service]
Environment=DT60P_HOST=<controller IP>
Environment=DT60P_PASS=<controller password>
```

Then `sudo systemctl daemon-reload`. Program IDs in `PROGRAMS` are specific to each
DT60P (recreated programs get new IDs).

## Install
1. Update the bridge on the Pro Host:
   `chmod +x update_dt60p_bridge_linux.sh && ./update_dt60p_bridge_linux.sh`
2. Verify the bridge directly:
   `curl -i -X POST http://127.0.0.1:8095/program/release/appletv`
   `curl -i -X POST http://127.0.0.1:8095/program/release/firestick`
3. In Blueprint import the new XML as a new component (do not overwrite the existing component in place).
4. Rewire Apple TV to HDMI IN 1 and Fire TV to HDMI IN 2, and wire the new `ANALOG AUDIO OUT (RCA Stereo)` to a compatible analog stereo destination.
5. Generate Services, deploy, then test by selecting the source from the Savant app or a Room service.

## Diagnostics
`sudo journalctl -u hikvision-dt60p-bridge -f`

A successful Savant source selection must now generate:
`INBOUND POST /program/release/appletv`
or
`INBOUND POST /program/release/firestick`

If the line appears but the screen does not change, the remaining fault is the DT60P program ID or the Hikvision API response—not the Savant profile action binding.
