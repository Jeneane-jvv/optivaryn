"""Deterministic one-to-one IoU matching (FR06, AC04, spec 3.9)."""

import random

import pytest

from app.comparison import compare, iou


def det(label, score, box):
    return {"label": label, "score": score, "box": box}


def test_iou_values():
    assert iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert iou([0, 0, 10, 10], [0, 0, 10, 5]) == 0.5
    assert iou([0, 0, 10, 10], [20, 20, 30, 30]) == 0.0
    assert iou([1, 1, 1, 1], [1, 1, 1, 1]) == 0.0  # union 0


def test_identical_detections_all_match_with_no_score_change():
    boxes = [det("person", 0.9, [0, 0, 10, 10]), det("dog", 0.6, [20, 20, 40, 40])]
    result = compare(boxes, boxes)
    assert [(m["baseline_index"], m["experiment_index"], m["iou"], m["score_change"]) for m in result["matched"]] == [
        (0, 0, 1.0, 0.0),
        (1, 1, 1.0, 0.0),
    ]
    assert result["baseline_only"] == [] and result["experiment_only"] == []


def test_empty_inputs():
    result = compare([], [])
    assert result["matched"] == [] and result["baseline_only"] == [] and result["experiment_only"] == []
    assert result["class_counts"] == {} and result["invalid"] == {"baseline": 0, "experiment": 0}
    only_new = compare([], [det("cat", 0.5, [0, 0, 5, 5])])
    assert only_new["experiment_only"] == [0]
    assert only_new["class_counts"] == {"cat": {"baseline": 0, "experiment": 1}}


def test_same_box_different_class_is_not_a_match():
    result = compare([det("cat", 0.9, [0, 0, 10, 10])], [det("dog", 0.9, [0, 0, 10, 10])])
    assert result["matched"] == [] and result["baseline_only"] == [0] and result["experiment_only"] == [0]


def test_iou_threshold_is_inclusive_at_0_5():
    assert len(compare([det("cat", 0.9, [0, 0, 10, 10])], [det("cat", 0.8, [0, 0, 10, 5])])["matched"]) == 1
    assert compare([det("cat", 0.9, [0, 0, 10, 10])], [det("cat", 0.8, [0, 0, 10, 4.9])])["matched"] == []


def test_matching_is_one_to_one_and_higher_baseline_score_goes_first():
    baseline = [det("car", 0.6, [0, 0, 10, 10]), det("car", 0.9, [1, 0, 11, 10])]
    experiment = [det("car", 0.7, [0, 0, 10, 10])]
    result = compare(baseline, experiment)
    assert [(m["baseline_index"], m["experiment_index"]) for m in result["matched"]] == [(1, 0)]
    assert result["baseline_only"] == [0]


def test_highest_iou_wins_then_experiment_score_then_lower_index():
    baseline = [det("car", 0.9, [0, 0, 10, 10])]
    better_overlap = compare(baseline, [det("car", 0.99, [0, 0, 10, 6]), det("car", 0.5, [0, 0, 10, 9])])
    assert better_overlap["matched"][0]["experiment_index"] == 1
    higher_score = compare(baseline, [det("car", 0.5, [0, 0, 10, 10]), det("car", 0.7, [0, 0, 10, 10])])
    assert higher_score["matched"][0]["experiment_index"] == 1
    lower_index = compare(baseline, [det("car", 0.7, [0, 0, 10, 10]), det("car", 0.7, [0, 0, 10, 10])])
    assert lower_index["matched"][0]["experiment_index"] == 0


def test_invalid_boxes_are_excluded_and_counted():
    baseline = [det("cat", 0.9, [5, 5, 5, 10]), det("cat", 0.8, [0, 0, 10, 10])]
    experiment = [det("cat", 0.7, [10, 0, 0, 10]), det("cat", 0.6, [0, 0, 10, 10])]
    result = compare(baseline, experiment)
    assert result["invalid"] == {"baseline": 1, "experiment": 1}
    assert [(m["baseline_index"], m["experiment_index"]) for m in result["matched"]] == [(1, 1)]
    assert result["class_counts"] == {"cat": {"baseline": 1, "experiment": 1}}


def test_score_change_and_class_counts():
    result = compare(
        [det("person", 0.8123, [0, 0, 10, 10]), det("dog", 0.5, [50, 50, 60, 60])],
        [det("person", 0.6, [0, 0, 10, 10]), det("person", 0.4, [80, 80, 90, 90])],
    )
    assert result["matched"][0]["score_change"] == pytest.approx(-0.2123)
    assert result["baseline_only"] == [1] and result["experiment_only"] == [1]
    assert result["class_counts"] == {
        "dog": {"baseline": 1, "experiment": 0},
        "person": {"baseline": 1, "experiment": 2},
    }


def test_result_is_deterministic_regardless_of_input_order():
    rng = random.Random(3)
    boxes = [[x, y, x + 20, y + 20] for x, y in ((0, 0), (5, 5), (40, 40), (42, 41), (90, 10))]
    baseline = [det("person", s, b) for s, b in zip((0.9, 0.9, 0.5, 0.7, 0.3), boxes)]
    experiment = [det("person", s, [v + 1 for v in b]) for s, b in zip((0.8, 0.85, 0.6, 0.6, 0.2), boxes)]
    first = compare(baseline, experiment)
    assert compare(baseline, experiment) == first

    def as_boxes(result, base, exp):
        return sorted((tuple(base[m["baseline_index"]]["box"]), tuple(exp[m["experiment_index"]]["box"]))
                      for m in result["matched"])

    shuffled_base, shuffled_exp = baseline[:], experiment[:]
    rng.shuffle(shuffled_base)
    rng.shuffle(shuffled_exp)
    shuffled = compare(shuffled_base, shuffled_exp)
    assert as_boxes(shuffled, shuffled_base, shuffled_exp) == as_boxes(first, baseline, experiment)
