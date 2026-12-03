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

## Set up

1. In DineCaptain, open **Cameras**, add each camera, then **Add worker**. Copy the token; it is shown once.
2. On the worker computer:

```bash
cd services/vision
uv sync
export DCV_API_URL=https://your-dinecaptain-address
export DCV_TOKEN=dcv_...            # from step 1; keep it out of shell history and files others can read
uv run python -m dcvision run --detector onnx --model /path/to/pose-model.onnx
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
