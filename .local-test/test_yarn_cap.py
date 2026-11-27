"""Controlled-frame checks for per-yarn stitch caps and the saved-plan Flask flow."""
import sys

sys.path.insert(0, "/workspace")

import numpy as np

from selvedge.colour import rgb_lab
from selvedge.frame import Frame, Scene
from selvedge.seams import fragile_yarn_check
from selvedge.values import InputError

SCALE = 0.22


def scene():
    return Scene(
        name="controlled", captured_at="2026-11-27T10:00:00+00:00", instrument="test",
        orientation="warp-vertical", sky="diffuse", illumination_lux=400,
        mm_per_pixel=SCALE, notes="synthetic controlled frame",
    )


def warm_frame():
    height, width = 120, 160
    rgb = np.full((height, width, 3), 150, dtype=np.uint8)
    # Two warm vertical yarn bands; find a colour whose Lab cue b - 0.18a >= 35.
    warm = np.array([214, 150, 78], dtype=np.uint8)
    lab = rgb_lab(warm.reshape(1, 1, 3))[0, 0]
    cue = float(lab[2] - 0.18 * lab[1])
    assert cue >= 35, f"warm colour cue only {cue}"
    rgb[:, 40:48] = warm
    rgb[:, 104:112] = warm
    valid = np.ones((height, width), dtype=bool)
    return Frame(rgb, valid, scene()), cue


def main():
    frame, cue = warm_frame()
    print("warm yarn cue:", round(cue, 2))
    zone = {"points": [[0, 0], [159, 0], [159, 119], [0, 119]]}

    # Two horizontal stitches both cross the left band (x ~40-48) at different rows.
    stitches = [
        [[20, 30], [80, 30]],
        [[20, 60], [80, 60]],
    ]
    report, arrays = fragile_yarn_check(frame, {**zone, "stitches": stitches,
                                                "maximum_stitches_per_yarn": 1})
    band_labels = sorted({int(v) for v in np.unique(arrays["yarn_labels"]) if v > 0})
    print("identified yarn labels:", band_labels)
    assert report["statistics"]["identified_ribs"] >= 1

    # The left band must be reached by two distinct stitches and therefore over cap.
    overloaded = {item["native_yarn_id"]: item for item in report["yarn_overloads"]}
    assert overloaded, "expected an over-cap yarn"
    first = next(iter(overloaded.values()))
    assert first["stitch_count"] == 2 and first["stitches"] == [1, 2], first
    assert report["decision"]["usable"] is False
    print("OK over-cap:", first, "reason:", report["decision"]["reason"])

    # Each stitch row names the overloaded yarn and still reports its own support.
    for row in report["stitches"]:
        assert row["adequate_support"] is True
        assert first["native_yarn_id"] in row["overloaded_yarn_ids"]
    print("OK stitches reference offending yarn:",
          [row["overloaded_yarn_ids"] for row in report["stitches"]])

    # Same yarn sampled many times within ONE stitch still counts as a single stitch.
    single = fragile_yarn_check(frame, {**zone, "stitches": [stitches[0]],
                                        "maximum_stitches_per_yarn": 1})[0]
    assert single["statistics"]["yarns_over_cap"] == 0
    yarn_row = next(y for y in single["yarns"] if y["distinct_stitches"] == 1)
    assert yarn_row["over_cap"] is False and yarn_row["samples"] >= 4
    print("OK single-stitch yarn not over cap; samples:", yarn_row["samples"])

    # Raising the cap to 2 makes the two-stitch plan signable.
    lifted = fragile_yarn_check(frame, {**zone, "stitches": stitches,
                                        "maximum_stitches_per_yarn": 2})[0]
    assert lifted["statistics"]["yarns_over_cap"] == 0
    assert lifted["decision"]["usable"] is True
    print("OK cap 2 usable:", lifted["decision"]["usable"])

    # Photo support still gates sign-off even when the cap is satisfied.
    bad_valid = frame.valid.copy()
    bad_valid[30, 20:81] = False
    unsupported = Frame(frame.rgb, bad_valid, frame.metadata)
    gated = fragile_yarn_check(unsupported, {**zone, "stitches": stitches,
                                             "maximum_stitches_per_yarn": 2})[0]
    assert gated["decision"]["usable"] is False
    assert any(not row["adequate_support"] for row in gated["stitches"])
    print("OK support gating:", gated["decision"]["reason"])

    # Invalid cap values are rejected.
    for bad_value in (0, 25):
        try:
            fragile_yarn_check(frame, {**zone, "stitches": stitches,
                                       "maximum_stitches_per_yarn": bad_value})
            raise AssertionError(f"cap {bad_value} accepted")
        except InputError as exc:
            print("OK cap rejected", bad_value, ":", exc)

    print("\nCONTROLLED-FRAME CHECKS PASSED")


if __name__ == "__main__":
    main()
