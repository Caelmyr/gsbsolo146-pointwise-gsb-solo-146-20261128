"""Calibrate the matched-photo Lab cast on measured swatches and report colour change."""

import numpy as np

from .colour import rgb_lab
from .registration import fit_registration
from .spatial import read_polygon, warp
from .values import InputError, member, rounded, value_range


SWATCH_MINIMUM = 5


def _matched_planes(first, second, params):
    matrix, fit = fit_registration(first, second, params)
    before = rgb_lab(first.rgb)
    source = rgb_lab(second.rgb)
    planes = []
    measured = np.ones(first.shape, dtype=bool)
    for channel in range(3):
        converted, _ = warp(source[..., channel], second.valid, matrix, first.shape, .98)
        measured &= np.isfinite(converted)
        planes.append(converted)
    return matrix, fit, before, np.stack(planes, axis=-1), measured


def _swatch(before, after, before_valid, after_measured, mask, label):
    common = mask & before_valid & after_measured
    count = int(common.sum())
    if count < SWATCH_MINIMUM:
        raise InputError(
            f"The {label} swatch needs at least {SWATCH_MINIMUM} positions measured in both source photos."
        )
    return np.median(before[common], axis=0), np.median(after[common], axis=0), count


def _residual(before_lab, after_lab, a_offset, b_offset):
    return float(np.hypot((after_lab[1] - a_offset) - before_lab[1], (after_lab[2] - b_offset) - before_lab[2]))


def _calibrate(before, after, before_valid, after_measured, backing_mask, dye_mask, params):
    a_levels = (
        value_range(params.get("a_level_1", -1.5), "First possible a offset", -40, 40),
        value_range(params.get("a_level_2", 1.5), "Second possible a offset", -40, 40),
    )
    b_levels = (
        value_range(params.get("b_level_1", -1.5), "First possible b offset", -40, 40),
        value_range(params.get("b_level_2", 1.5), "Second possible b offset", -40, 40),
    )
    tolerance = value_range(params.get("swatch_tolerance", 1.0), "Allowed swatch residual (Δab)", .01, 40)
    preference = member(params.get("swatch_preference", "backing"), ("backing", "dye"), "Swatch to favour")
    backing_before, backing_after, backing_count = _swatch(
        before, after, before_valid, after_measured, backing_mask, "backing"
    )
    dye_before, dye_after, dye_count = _swatch(before, after, before_valid, after_measured, dye_mask, "dyed")
    rows = []
    qualified = []
    for a_index, a_offset in enumerate(a_levels):
        for b_index, b_offset in enumerate(b_levels):
            backing_residual = _residual(backing_before, backing_after, a_offset, b_offset)
            dye_residual = _residual(dye_before, dye_after, a_offset, b_offset)
            row = {
                "a_offset": a_offset, "b_offset": b_offset,
                "a_level": a_index + 1, "b_level": b_index + 1,
                "backing_residual_ab": backing_residual, "dyed_residual_ab": dye_residual,
                "within_tolerance": bool(backing_residual <= tolerance and dye_residual <= tolerance),
                "order": (a_index, b_index),
            }
            rows.append(row)
            if row["within_tolerance"]:
                qualified.append(row)
    if not qualified:
        closest = min(rows, key=lambda row: max(row["backing_residual_ab"], row["dyed_residual_ab"]))
        raise InputError(
            "Swatch conflict: no single pair of a and b offsets brings both measured swatches within "
            f"{tolerance:g} Δab. The closest pair (a {closest['a_offset']:+g}, b {closest['b_offset']:+g}) "
            f"leaves the backing swatch {closest['backing_residual_ab']:.3g} and the dyed swatch "
            f"{closest['dyed_residual_ab']:.3g} away. Each swatch alone may still accept an offset, but one "
            "pair has to satisfy both."
        )
    favoured_first = "dyed_residual_ab" if preference == "dye" else "backing_residual_ab"
    adopted = min(
        qualified,
        key=lambda row: (row[favoured_first], row["backing_residual_ab"] + row["dyed_residual_ab"], row["order"]),
    )
    for row in rows:
        row["adopted"] = row is adopted
    calibration = {
        "a_offset": adopted["a_offset"], "b_offset": adopted["b_offset"],
        "a_level": adopted["a_level"], "b_level": adopted["b_level"],
        "swatch_preference": preference, "swatch_tolerance": tolerance,
        "qualifying_pairs": len(qualified),
        "backing_residual_ab": adopted["backing_residual_ab"],
        "dyed_residual_ab": adopted["dyed_residual_ab"],
        "backing_measured_pixels": backing_count, "dye_measured_pixels": dye_count,
    }
    swatches = []
    for name, before_lab, after_lab, count in (
        ("backing", backing_before, backing_after, backing_count),
        ("dyed", dye_before, dye_after, dye_count),
    ):
        residual = adopted["backing_residual_ab"] if name == "backing" else adopted["dyed_residual_ab"]
        swatches.append({
            "swatch": name, "measured_pixels": count,
            "before_a": rounded(before_lab[1], 4), "before_b": rounded(before_lab[2], 4),
            "after_a": rounded(after_lab[1], 4), "after_b": rounded(after_lab[2], 4),
            "corrected_a": rounded(after_lab[1] - adopted["a_offset"], 4),
            "corrected_b": rounded(after_lab[2] - adopted["b_offset"], 4),
            "residual_ab": rounded(residual, 4),
        })
    rows = [
        {
            "a_offset": rounded(row["a_offset"], 4), "b_offset": rounded(row["b_offset"], 4),
            "a_level": row["a_level"], "b_level": row["b_level"],
            "backing_residual_ab": rounded(row["backing_residual_ab"], 4),
            "dyed_residual_ab": rounded(row["dyed_residual_ab"], 4),
            "within_tolerance": row["within_tolerance"], "adopted": row["adopted"],
        }
        for row in rows
    ]
    return calibration, swatches, rows


def matched_lab(first,second,params):
    polygon,check=read_polygon(params.get("points"),first.shape)
    matrix,fit,before,after,after_measured=_matched_planes(first,second,params)
    common=check & first.valid & after_measured
    count=int(common.sum())
    if count < 5:
        raise InputError("Colour change needs at least five measured positions from both source photos.")
    old=before
    fresh=after
    shift=fresh-old
    magnitude=np.linalg.norm(shift,axis=-1)
    visibility=value_range(params.get("minimum_delta",8),"Minimum Lab change",.05,90)
    significant=common & (magnitude>=visibility)
    luma=shift[...,0]
    contrast=np.linalg.norm(shift[...,1:],axis=-1)
    purely_light=significant & (contrast<np.abs(luma)*.5)
    many=np.abs(luma)<contrast*.5
    mostly_colour=significant & many
    sample=magnitude[common]
    relative=np.median(shift[common],axis=0)
    changes=[{
        "cue":item,"median":rounded(value,4),
        "p90_absolute":rounded(np.percentile(np.abs(shift[...,n][common]),90),4),
    } for n,(item,value) in enumerate(zip(("Lightness","Green/red","Blue/yellow"),relative,strict=True))]
    report={
        "title":"Matched photo colour change","annotation":polygon.tolist(),
        "statistics":{"common_measured_pixels":count,"measurable_share":rounded(count/max(1,check.sum()),5),
                      "changed_pixels":int(significant.sum()),"largely_light":int(purely_light.sum()),
                      "largely_chromatic":int(mostly_colour.sum()),
                      "median_delta_lab":rounded(np.median(sample),4),"p90_delta_lab":rounded(np.percentile(sample,90),4)},
        "changes":changes,"matrix":matrix.tolist(),"registration":fit,
        "legend":"This is a registered optical comparison; differences in appearance may include changing daylight.",
    }
    planes={"main":np.where(common,magnitude,np.nan),"support":common,"unusual":significant,
            "lightness_delta":luma,"chromatic_delta":contrast,"shade":purely_light}
    backing=params.get("backing")
    dye=params.get("dye")
    if backing is not None or dye is not None:
        if backing is None or dye is None:
            raise InputError("Draw both the backing swatch and the dyed swatch to fix the colour offset.")
        backing_polygon,backing_mask=read_polygon(backing,first.shape)
        dye_polygon,dye_mask=read_polygon(dye,first.shape)
        calibration,swatches,candidates=_calibrate(
            before,after,first.valid,after_measured,backing_mask,dye_mask,params
        )
        report["calibration"]={
            "a_offset":rounded(calibration["a_offset"],4),"b_offset":rounded(calibration["b_offset"],4),
            "a_level":calibration["a_level"],"b_level":calibration["b_level"],
            "swatch_preference":calibration["swatch_preference"],
            "swatch_tolerance":rounded(calibration["swatch_tolerance"],4),
            "qualifying_pairs":calibration["qualifying_pairs"],
        }
        report["statistics"].update({
            "adopted_a_offset":rounded(calibration["a_offset"],4),
            "adopted_b_offset":rounded(calibration["b_offset"],4),
            "adopted_a_level":calibration["a_level"],
            "adopted_b_level":calibration["b_level"],
            "allowed_swatch_residual_ab":rounded(calibration["swatch_tolerance"],4),
            "qualifying_offset_pairs":calibration["qualifying_pairs"],
        })
        report["swatches"]=swatches
        report["offset_candidates"]=candidates
        report["legend"]=(
            "The adopted a and b offsets are the same pair subtracted from the second photo for both measured "
            "swatches. Candidate pairs are tested jointly; offsets that only fit one swatch are not paired."
        )
        report["swatch_outlines"]={"backing":backing_polygon.tolist(),"dye":dye_polygon.tolist()}
        planes["backing"]=backing_mask
        planes["dye"]=dye_mask
    return report,planes
