# DineCaptain site connector (developer notes)

Restaurants never see this file. In DineCaptain they press **Cameras → Find my cameras automatically** (or **Add
connector**), download the program for their computer and open it. Its file name carries a one-time pairing code, so it
connects by itself. It then finds the cameras and recorders on its own network (ONVIF, Hikvision SADP and Dahua probes;
a port check of its own /24 only if those find nothing), the owner types a recorder's login once in DineCaptain, ticks
cameras, and the connector sends them to the cloud: about one picture a second over HTTPS, or the video unchanged when
the cloud media server takes it. Outgoing HTTPS only; no AI; no open ports; no administrator rights.

- `dcconnector.py`: pairing, self-install and start-with-the-computer (Windows Run key, macOS LaunchAgent, systemd user
  unit), the status page on http://127.0.0.1:47123 (this computer only), check-ins, jobs and the camera relays (PyAV).
- `dcdiscovery.py`: the network search and the one-attempt recorder login (ported from SAI Offline's search).
- `build/build.sh <platform>`: PyInstaller build; `.github/workflows/connector.yml` builds all four on GitHub and
  publishes the release `connector-v<VERSION>`; `infra/deploy/fetch-connector.sh` puts them where the API serves them.
  Bump `VERSION` in `dcconnector.py` for every change, so servers fetch the new build.

Run from source: `pip install av`, then `python3 dcconnector.py --no-install --api http://localhost:8000` (or
`--search` to list what it finds). Tests: `python3 -m unittest discover -s services/connector/tests`.

The downloads are not code-signed yet: Windows SmartScreen and macOS Gatekeeper warn the first time (the Cameras page
explains the clicks). Signing needs a Windows code-signing certificate and an Apple Developer ID.
