# Vision evaluation

What has been measured about the camera features, and what has not.

## What this is

`services/vision` turns people detected in a camera picture into two things: who is seated at which table, and
whether someone is holding a hand up. The numbers below come from **scripted scenes**: stick-figure guests that
sit, eat, drink, talk with their hands, touch their hair, stretch and raise a hand at known moments, with noise
added to imitate an imperfect pose model. Because the script is known, every answer can be marked right or wrong.

Run it yourself:

```bash
cd services/vision && uv run python -m dcvision evaluate
```

## Results

| Conditions | Raised hands in the script | Precision | Recall | Median delay | 95th percentile delay | Occupancy right | Empty called occupied | Guest count error (mean) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Baseline: 5 pictures a second, light jitter, 5% missed detections | 404 | 100.0% | 75.7% | 1.5 s | 2.4 s | 99.6% | 0.43% | 0.01 |
| Slow feed: 3 pictures a second | 404 | 100.0% | 77.5% | 1.6 s | 2.9 s | 99.6% | 0.37% | 0.01 |
| Shaky poses: three times the jitter | 404 | 97.0% | 71.8% | 1.9 s | 3.8 s | 99.6% | 0.40% | 0.01 |
| Patchy detector: 20% missed detections | 404 | 100.0% | 75.5% | 1.6 s | 3.1 s | 99.6% | 0.43% | 0.01 |
| Baseline, but counting any hand above the shoulder line by 0.6 torso | 404 | 78.5% | 94.1% | 1.5 s | 1.8 s | 99.6% | 0.43% | 0.01 |

Precision: of the raised hands reported, how many were real. Recall: of the real ones, how many were reported.

## How to read it

- The rule is set to be cautious. It misses about one raised hand in four (mostly brief or low ones) in exchange for
  almost never sending a waiter to a table for nothing. The last row shows the other choice: catching 94% costs one
  false call in five. A missed hand costs little, since the guest can still use the QR "Call waiter" button, while
  false calls teach staff to ignore the camera.
- The rules hold up when the feed is slow, the poses are shaky or detections go missing.

## What this does not show

- **It is not accuracy on real footage.** No real camera, recording or pose model was available while building this.
  Real rooms add occlusion by other guests and furniture, waiters leaning over tables, children, steep ceiling
  angles, low light and lens distortion. Expect real numbers to be worse until tuned.
- The scripted noise is a guess at how a pose model behaves, not a measurement of one.

## Before relying on it in a restaurant

1. Record an hour of ordinary service from each camera, with the restaurant's permission and signage in place.
2. Mark the raised hands and table occupancy by hand.
3. Run the worker with the real pose model on the recording and compare, using the same measures as above.
4. Adjust the thresholds per camera, and keep the feature in "suggest only" use (which is all it does) while staff
   feedback is collected.
