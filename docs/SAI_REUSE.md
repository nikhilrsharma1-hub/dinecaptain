# SAI reuse review

A read-only review of the existing SAI repository (no changes made to it), to decide what DineCaptain reuses.

## Summary

SAI is a demo-grade cash-van security MVP. Its value for DineCaptain is the **architecture pattern** (separate
media gateway, vision workers and event engine; structured observations instead of video through the web API),
not its code. DineCaptain will re-implement the vision path with restaurant-specific, tested components.

| SAI concept | Decision for DineCaptain |
| --- | --- |
| Per-camera worker loop with reconnect | Reuse the pattern; run as a separate `services/vision` process, never inside the API |
| Shared person detector behind one global lock | Replace with a bounded scheduler (fair per-camera queues, drop stale frames) |
| Centroid tracker | Replaced in phase 5 with an overlap (IoU) tracker plus table polygons, dwell and hysteresis. ByteTrack remains the upgrade if crowded scenes need it |
| Stream URL normaliser | Replace with a validated stream registry: protocol allowlist, SSRF and DNS-rebinding protection, credentials by reference |
| Face detection/recognition models (OpenCV zoo) | Optional, consented staff entry/exit only (phase 7); never for guests |
| Event engine and WebSocket fan-out | Reuse the idea; implement tenant-aware events with the blueprint's envelope and an outbox |
| Database schema and demo data | Reference only; no tables, credentials or demo assumptions carried over |

## Licensing

- SAI uses Ultralytics YOLO weights. Ultralytics models are AGPL-3.0 unless commercially licensed, which does not fit a hosted proprietary product. DineCaptain will use permissively licensed detection and pose models (for example Apache-2.0 RTMDet/RTMPose via ONNX) or a purchased licence. Decision recorded before phase 5.
- The SAI repository has no licence file; reused ideas are re-implemented, not copied.

## Phase 5 outcome

`services/vision` was written from scratch for restaurants. Nothing was copied from SAI and the SAI repository was
not changed. What carried over is the shape: a worker per site that reads cameras and reports structured readings,
kept apart from the web API. Model choice stays as decided above (permissive licence only); the pose-model adapter
is still unverified, see `services/vision/README.md`.
