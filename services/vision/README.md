# DineCaptain vision worker

Reads the restaurant's cameras and tells DineCaptain what it sees at each table: how many guests are seated, and
whether someone has a hand raised. It sends short structured readings, never video.

**Status: pilot.** The table logic is tested and measured on scripted scenes ([results](../../docs/VISION_EVAL.md)).
It has not yet been run against a real camera or real footage.

## How it fits together

```
cameras (RTSP) --> vision worker --> DineCaptain API --> tasks for staff, live floor, E-Operator
                   (this program)    (HTTPS, outbound only)
```

- The worker only makes outbound HTTPS calls. Run it on a small computer inside the restaurant, next to the
  recorder, and no camera or port needs to be opened to the internet.
- It can also run in the cloud for cameras that are meant to be reached from outside ("Over the internet" in the
  camera's settings). Private addresses are refused in that mode.
- Faces are never detected or stored. A still picture is sent only when a manager presses "Take a picture" to draw
  table areas, and only the latest one is kept.

## The ladder: cheap checks first, models only when they matter

Modelled on SAI's tiered approach. Each camera frame climbs only as far as it needs to:

| Stage | What runs | When |
|---|---|---|
| S0 | Change watcher: a 160×90 grey picture compared with a slowly adapting background, per table area | Every frame. Costs almost nothing. Lights going on or off re-baseline instead of waking every table. |
| S1 | YOLOX person detector (Apache-2.0, ONNX on CPU) | Only when S0 sees change at a table, a table is seated (about once a second), or the 20-second sentinel check. A quiet empty room runs it about 3 times a minute instead of 4 times a second. |
| S1b | Pose model | Only for people S1 found inside a table area, and only when raised hands are switched on for that camera. |
| S2 | The table rules (seated, raised hand, not greeted) with smoothing and thresholds | On every S1 result. |
| S3 | A person | Every camera reading is a suggestion: staff confirm, nothing opens, closes or bills a table. |

The worker reports, per camera, how many frames S0 looked at, how many times S1 ran and S1's speed (95th
percentile). The Cameras page shows this as "Detector ran on N of M pictures".

```bash
uv run python -m dcvision run --detector yolox --model ./models/yolox_s.onnx --pose-model ./models/pose.onnx --threads 2
```

YOLOX weights come from the Megvii YOLOX releases (Apache-2.0). `yolox_nano` (416×416) suits small computers;
`yolox_s` (640×640) is more accurate. The decoder is tested on a synthetic ONNX model with the real output layout,
but has **not yet been benchmarked on real weights or real footage.**

## Cameras on the restaurant's network, read in the cloud

If there is no computer for a worker at the restaurant, a **site connector** can relay the cameras to the cloud
instead (`services/connector`). It runs no AI: it reads each camera on the local network and pushes it outward to
the DineCaptain media server. The cloud worker then reads the relayed stream. Managers and captains can also watch
a relayed camera live from the Cameras page; each view is recorded in the audit log.

## Set up

1. In DineCaptain, open **Cameras**, add each camera, then **Add worker**. Copy the token; it is shown once.
2. On the worker computer:

```bash
cd services/vision
uv sync
export DCV_API_URL=https://your-dinecaptain-address
export DCV_TOKEN=dcv_...            # from step 1; keep it out of shell history and files others can read
uv run python -m dcvision run --detector yolox --model /path/to/yolox_nano.onnx --pose-model /path/to/pose-model.onnx
```

3. Back in **Cameras**, wait for "Live", open the camera, take a picture, draw each table's seating area, check the
   readings against the room, and confirm. Nothing reaches staff before that.

To revoke a worker, press **Revoke** next to it. Its token stops working at once.

## Trying it without a camera

A drawn demonstration clip stands in for a camera (available outside production only):

```bash
uv run python -m dcvision make-fixture --out ./clips
DCV_TOKEN=dcv_... uv run python -m dcvision run --api http://localhost:8000 --fixtures ./clips
```

In DineCaptain add a camera with source "Recorded test clip". The clip's table areas are in `clips/demo.zones.json`.

## The pose model

`--detector onnx` expects a single-stage multi-person pose model in ONNX form that outputs boxes with scores and 17
COCO keypoints per person (the format RTMO publishes). **This adapter is experimental and unverified:** it was
written from the published format and has not been run against a real model file. The first job on real hardware is
to run it on recorded footage and compare with `docs/VISION_EVAL.md`.

Use a permissively licensed model (for example Apache-2.0 RTMO/RTMPose). Do not use Ultralytics YOLO weights
without a commercial licence: they are AGPL-3.0.

`uv sync --extra onnx` installs the ONNX runtime.

## Develop

```bash
uv run pytest -q                       # 18 tests, about 30 seconds
uv run ruff check . && uv run ruff format --check .
uv run python -m dcvision evaluate     # the table in docs/VISION_EVAL.md
```

`dcvision/core.py` holds all table logic and takes time as an input, so it is tested without cameras or clocks.
