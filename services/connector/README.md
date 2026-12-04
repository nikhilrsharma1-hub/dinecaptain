# DineCaptain site connector

Brings a restaurant's cameras to DineCaptain's cloud, so camera analysis runs in the cloud (as in SAI Connector) even
when the cameras are on a private network. **Outgoing HTTPS only, no AI, no open ports, no VPN.**

1. In DineCaptain: **Cameras → Site connectors → Add connector**, then **Pair**. You get a short code (valid 15 minutes).
2. On an always-on computer at the restaurant that can reach the cameras (Linux, macOS or Windows with Python 3.10+
   and ffmpeg), run once with the code:
   ```bash
   python3 dcconnector.py --api https://app.dinecaptain.com --pair ABCD-EFGH
   ```
   It saves its own token next to itself (`dcconnector.token`, readable only by you). From then on just run:
   ```bash
   python3 dcconnector.py --api https://app.dinecaptain.com
   ```
   (Set it to start with the computer: a systemd service, a Windows scheduled task, or a launchd job.)
3. Add each camera with **Source: through a site connector** and its local address (for example
   `rtsp://user:pass@192.168.1.64:554/Streaming/Channels/102`; the sub stream is plenty).

## What it sends

- **Pictures (default):** about one JPEG a second per camera (at most 1280 px wide), over HTTPS to DineCaptain. Only the
  newest is kept there. This feeds the cloud camera analysis and the near-live view; roughly 0.3–0.8 Mbit/s per camera.
- **Video (optional):** when DineCaptain's media server takes relayed video (its RTSP(S) port is open), the connector
  relays the compressed stream unchanged instead, which gives smooth live video.

Revoke a connector in DineCaptain and it stops at once. Camera passwords stay on this computer and inside DineCaptain's
sealed storage; they are never logged.
