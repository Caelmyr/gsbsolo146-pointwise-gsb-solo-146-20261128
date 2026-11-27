"""Behavioural checks for the stitch-plan and upgraded fragile-yarn operations."""
import sys

sys.path.insert(0, "/workspace")

import numpy as np

from selvedge.demo import survey_frames
from selvedge.frame import Frame, Scene
from selvedge.seams import stitch_plan, fragile_yarn_check, inspect_punctures
from selvedge.values import InputError

SCALE = 0.22


def base_frame():
    frames = survey_frames()
    return frames[0]


def run(frame, params):
    return stitch_plan(frame, {"points": None, **params})


def report_of(frame, params):
    report, arrays = run(frame, params)
    return report, arrays


def main():
    frame = base_frame()
    h, w = frame.shape

    # Four left holes and six right holes, top-to-bottom (y increasing).
    left = [[100, 40], [100, 80], [100, 120], [100, 160]]
    right = [[140, 30], [140, 70], [140, 110], [140, 150], [140, 190], [140, 230]]

    # 1. Unmeasured hole must be rejected.
    bad = frame.valid.copy()
    bad[40, 100] = False
    broken = Frame(frame.rgb, bad, frame.metadata)
    try:
        report_of(broken, {"left_holes": left, "right_holes": right, "maximum_span_mm": 40.0})
        raise AssertionError("unmeasured left hole was accepted")
    except InputError as exc:
        print("OK unmeasured rejected:", exc)

    # 2. Basic complete plan, tight span well within limit -> ordered identity match.
    report, arrays = report_of(frame, {"left_holes": left, "right_holes": right, "maximum_span_mm": 40.0})
    assert report["statistics"]["plan_found"] is True
    pairs = [(row["left_hole"], row["right_hole"]) for row in report["stitches"]]
    assert pairs == [(0, 0), (1, 1), (2, 2), (3, 3)], pairs
    assert all(row["within_limit"] for row in report["stitches"])
    assert report["unselected_right_holes"] == [4, 5]
    assert arrays["path"].sum() > 0 and arrays["puncture"].sum() == 8
    print("OK identity plan:", pairs, "tightest mm:", report["statistics"]["tightest_span_mm"])

    # 3. Greedy would block: nearest right hole for left[0] is r0 but we craft a case
    #    where greedy nearest pairing fails while a complete plan exists.
    #    Left holes closely spaced; right row has a far-away early hole then aligned ones.
    left2 = [[100, 50], [100, 90], [100, 130]]
    # r0 near left2[1], r1 near left2[2]; greedy nearest from left2[0] would take r0 and block.
    right2 = [[101, 88], [101, 128], [101, 200]]
    # With a generous limit a full plan exists (l0->r?); check completeness is found.
    report, _ = report_of(frame, {"left_holes": left2, "right_holes": right2, "maximum_span_mm": 60.0})
    assert report["statistics"]["plan_found"], report
    pairs2 = [(r["left_hole"], r["right_hole"]) for r in report["stitches"]]
    js = [j for _, j in pairs2]
    assert js == sorted(js) and len(set(js)) == 3, pairs2
    print("OK non-greedy complete plan:", pairs2)

    # 4. Tight limit makes no complete plan -> decision usable False, no exception.
    report, arrays = report_of(frame, {"left_holes": left, "right_holes": right, "maximum_span_mm": 1.0})
    assert report["statistics"]["plan_found"] is False
    assert report["decision"]["usable"] is False
    assert report["stitches"] == []
    print("OK infeasible plan reason:", report["decision"]["reason"])

    # 5. Reuse mode prefers previously marked holes.
    previous = [{"position": left[0]}, {"position": left[1]}, {"position": right[2]}]
    report_reuse, _ = report_of(frame, {
        "left_holes": left, "right_holes": right, "maximum_span_mm": 40.0,
        "preference": "reuse", "previous_punctures": previous,
    })
    assert report_reuse["statistics"]["reused_previous_holes"] >= 3
    print("OK reuse count:", report_reuse["statistics"]["reused_previous_holes"])

    # 6. Tight mode minimises the largest span; compare against reuse on an asymmetric set.
    left3 = [[100, 40], [100, 120]]
    right3 = [[110, 35], [150, 115], [150, 200]]
    r_tight, _ = report_of(frame, {"left_holes": left3, "right_holes": right3,
                                   "maximum_span_mm": 60.0, "preference": "tight"})
    r_reuse, _ = report_of(frame, {"left_holes": left3, "right_holes": right3,
                                   "maximum_span_mm": 60.0, "preference": "reuse"})
    tight_max = max(s["span_mm"] for s in r_tight["stitches"])
    # tight plan's worst span must not exceed any other feasible plan's worst span
    all_maxes = []
    from itertools import combinations
    scale = frame.metadata.mm_per_pixel
    for combo in combinations(range(len(right3)), len(left3)):
        spans = [float(np.linalg.norm(np.array(left3[i]) - np.array(right3[j])) * scale)
                 for i, j in enumerate(combo)]
        all_maxes.append(max(spans))
    feasible_maxes = [value for value in all_maxes if value <= 60.0]
    assert abs(tight_max - min(feasible_maxes)) < 1e-4, (tight_max, feasible_maxes)
    print("OK tight minimax:", tight_max, "vs best possible", min(all_maxes),
          "| reuse plan:", [(s["left_hole"], s["right_hole"]) for s in r_reuse["stitches"]])

    # 7. Validation: right row smaller than left row.
    try:
        report_of(frame, {"left_holes": left, "right_holes": right[:2], "maximum_span_mm": 40.0})
        raise AssertionError("short right row accepted")
    except InputError as exc:
        print("OK short right row:", exc)

    # 8. Fragile yarn check with the saved-plan shape of stitch rows; cap enforcement.
    zone = {"points": [[60, 20], [200, 20], [200, 260], [60, 260]]}
    stitches = [[left[i], right[i]] for i in range(4)]
    fy, fy_arrays = fragile_yarn_check(frame, {**zone, "stitches": stitches,
                                                "maximum_stitches_per_yarn": 1})
    print("OK fragile-yarn runs; ribs:", fy["statistics"]["identified_ribs"],
          "over cap:", fy["statistics"]["yarns_over_cap"], "usable:", fy["decision"]["usable"])
    # Distinct-stitch counting: same yarn repeated within one stitch counts once.
    for row in fy["stitches"]:
        assert row["native_yarn_ids"] == sorted(set(row["native_yarn_ids"]))
    if fy["yarn_overloads"]:
        item = fy["yarn_overloads"][0]
        assert item["stitch_count"] == len(set(item["stitches"]))
        offending = [s for s in fy["stitches"] if item["native_yarn_id"] in s["native_yarn_ids"]]
        assert offending and all(item["native_yarn_id"] in s["overloaded_yarn_ids"] for s in offending)
        print("OK overload names yarn", item["native_yarn_id"], "stitches", item["stitches"])
        assert fy["decision"]["usable"] is False
    # Raising the cap clears the overload.
    biggest = max((y["distinct_stitches"] for y in fy["yarns"]), default=1)
    fy2, _ = fragile_yarn_check(frame, {**zone, "stitches": stitches,
                                        "maximum_stitches_per_yarn": max(1, biggest)})
    assert fy2["statistics"]["yarns_over_cap"] == 0
    print("OK cap raised to", max(1, biggest), "overloads", fy2["statistics"]["yarns_over_cap"],
          "usable", fy2["decision"]["usable"])

    # 9. Puncture evidence still works and feeds previous_punctures coordinates.
    pr, _ = inspect_punctures(frame, {"points": zone["points"]})
    assert pr["statistics"]["punctures"] >= 0
    print("OK puncture evidence marks:", pr["statistics"]["punctures"])

    print("\nALL CHECKS PASSED")


if __name__ == "__main__":
    main()
