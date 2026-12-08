"""Deterministic one-to-one comparison of two detection lists (FR06, spec 3.9).

A match means two predictions overlap spatially (IoU >= 0.5, same class).
It does not confirm object identity or measure accuracy.
"""

IOU_THRESHOLD = 0.5


def iou(a: list[float], b: list[float]) -> float:
    inter_w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    inter_h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = inter_w * inter_h
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _is_valid(box: list[float]) -> bool:
    return box[2] > box[0] and box[3] > box[1]


def compare(baseline: list[dict], experiment: list[dict], iou_threshold: float = IOU_THRESHOLD) -> dict:
    """Match baseline to experiment detections. Indices refer to the input lists.

    Each detection is a dict with "label", "score" and "box" [x1, y1, x2, y2].
    """
    valid_b = [i for i, d in enumerate(baseline) if _is_valid(d["box"])]
    valid_e = [j for j, d in enumerate(experiment) if _is_valid(d["box"])]
    order = sorted(valid_b, key=lambda i: (-baseline[i]["score"], baseline[i]["label"], *baseline[i]["box"], i))

    unmatched_e = set(valid_e)
    matched = []
    for i in order:
        best = None  # (iou, experiment score, -index) - highest wins
        for j in valid_e:
            if j not in unmatched_e or experiment[j]["label"] != baseline[i]["label"]:
                continue
            overlap = iou(baseline[i]["box"], experiment[j]["box"])
            if overlap >= iou_threshold:
                candidate = (overlap, experiment[j]["score"], -j)
                if best is None or candidate > best:
                    best = candidate
        if best is not None:
            j = -best[2]
            unmatched_e.discard(j)
            matched.append(
                {
                    "label": baseline[i]["label"],
                    "baseline_index": i,
                    "experiment_index": j,
                    "iou": round(best[0], 4),
                    "baseline_score": baseline[i]["score"],
                    "experiment_score": experiment[j]["score"],
                    "score_change": round(experiment[j]["score"] - baseline[i]["score"], 4),
                }
            )

    matched_b = {m["baseline_index"] for m in matched}
    labels = sorted({baseline[i]["label"] for i in valid_b} | {experiment[j]["label"] for j in valid_e})
    return {
        "iou_threshold": iou_threshold,
        "matched": matched,
        "baseline_only": [i for i in order if i not in matched_b],
        "experiment_only": sorted(unmatched_e),
        "invalid": {"baseline": len(baseline) - len(valid_b), "experiment": len(experiment) - len(valid_e)},
        "class_counts": {
            label: {
                "baseline": sum(1 for i in valid_b if baseline[i]["label"] == label),
                "experiment": sum(1 for j in valid_e if experiment[j]["label"] == label),
            }
            for label in labels
        },
    }
