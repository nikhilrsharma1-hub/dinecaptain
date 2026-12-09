"""Command line: `python -m dcvision run|make-fixture|evaluate`."""

import argparse
import logging
import os
import sys
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(prog="dcvision", description="DineCaptain vision worker")
    sub = ap.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="read the cameras and report to the API")
    run.add_argument("--api", default=os.environ.get("DCV_API_URL", "http://localhost:8000"), help="where DineCaptain runs")
    run.add_argument("--fixtures", type=Path, default=None, help="folder of test clips made with make-fixture")
    run.add_argument("--detector", choices=["replay", "onnx", "yolox"], default="replay",
                     help="yolox: the S0 -> S1 ladder with a YOLOX person model (add --pose-model for raised hands)")  # fmt: skip
    run.add_argument("--model", type=Path, default=None, help="model file: pose model for onnx, YOLOX model for yolox")
    run.add_argument("--pose-model", type=Path, default=None, help="with --detector yolox: pose model, run only for people at tables")
    run.add_argument("--threads", type=int, default=2, help="CPU threads per model (a fixed budget per worker)")
    fx = sub.add_parser("make-fixture", help="draw the demonstration clip and its pose data")
    fx.add_argument("--out", type=Path, required=True)
    fx.add_argument("--name", default="demo")
    sub.add_parser("evaluate", help="measure the table and raised-hand rules on scripted scenes")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.cmd == "make-fixture":
        from .synth import demo_scene, render

        render(demo_scene(), args.out, args.name)
        print(f"Wrote {args.out / (args.name + '.avi')}")
        return 0
    if args.cmd == "evaluate":
        from .evaluate import report

        print(report())
        return 0

    token = os.environ.get("DCV_TOKEN", "")  # from the environment, so it never shows up in a process list
    cloud = os.environ.get("DCV_CLOUD_TOKEN", "")  # DineCaptain's own cloud worker: every restaurant's relayed cameras
    if not token and not cloud:
        print("Set DCV_TOKEN to the worker token from DineCaptain (Cameras, Add worker).", file=sys.stderr)
        return 2
    from .detectors import LadderDetector, OnnxPoseDetector, ReplayDetector, YoloxDetector
    from .worker import Api, CloudWorker, Worker

    if args.detector == "yolox":
        if not args.model:
            print("--detector yolox needs --model <yolox_s.onnx or yolox_nano.onnx>", file=sys.stderr)
            return 2
        pose = OnnxPoseDetector(args.pose_model, threads=args.threads) if args.pose_model else None
        detector = LadderDetector(YoloxDetector(args.model, threads=args.threads), pose)
    elif args.detector == "onnx":
        if not args.model:
            print("--detector onnx needs --model <file.onnx>", file=sys.stderr)
            return 2
        detector = OnnxPoseDetector(args.model)
    else:
        if not args.fixtures:
            print("The replay detector only sees people in test clips: pass --fixtures <folder>.", file=sys.stderr)
            return 2
        detector = ReplayDetector(args.fixtures)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per picture fetched is noise
    if cloud:
        CloudWorker(args.api, cloud, detector).run()
        return 0
    Worker(Api(args.api, token), detector, args.fixtures).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
