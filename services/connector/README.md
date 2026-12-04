# DineCaptain site connector

Relays a restaurant's cameras to DineCaptain's cloud, so camera analysis runs in the cloud (as in SAI) even when the
cameras are on a private network. **Outbound only, no AI**: it copies the compressed stream unchanged, and nothing at
the restaurant is opened to the internet.

1. In DineCaptain: **Cameras → Site connectors → Add connector**. Copy the token (shown once).
2. On an always-on computer at the restaurant that can reach the cameras (Linux, macOS or Windows with Python 3.10+
   and ffmpeg):
   ```bash
   export DCC_TOKEN=dcc_...        # keep it out of shell history and shared files
   python3 dcconnector.py --api https://app.dinecaptain.com
   ```
3. Add each camera with **Source: through the site connector** and its local address (for example
   `rtsp://user:pass@192.168.1.64:554/Streaming/Channels/102`, the sub stream is plenty). The connector picks it up
   within a minute; the camera's row shows "Relaying to the cloud".

Revoke a connector in DineCaptain and it stops at once. It needs the cloud's relay port to be open (see the deploy
guide); until then it reports "The cloud isn't accepting relayed cameras yet".
