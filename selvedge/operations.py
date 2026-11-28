"""Workbench operation metadata, dispatch and numerical reproduction."""

from collections import OrderedDict
from dataclasses import dataclass

import numpy as np

from . import colour, colour_change, cover, contours, cloth_grid, inlets, repeat_conditions, lineaments, mosaic, native_check, objects, optical_quality, quality, reflectance, registration, render, routes, scale, seams, texture, transects, fibres
from .store import hash_data, json_text
from .values import InputError, mapping, record_id, sequence


@dataclass(frozen=True)
class Operation:
    title: str
    group: str
    minimum: int
    maximum: int
    drawing: str
    handler: object
    defaults: dict
    layer: str | None
    unit: str

    def public(self):
        return {
            "title": self.title, "group": self.group, "minimum": self.minimum,
            "maximum": self.maximum, "drawing": self.drawing, "defaults": self.defaults,
            "layer": self.layer, "unit": self.unit,
        }


TOOLS = OrderedDict([
    ("transect", Operation("Cross-seam profile", "Seams and loss", 1, 1, "line", transects.transect,
                          {"spacing_mm": .065, "half_width_mm": .12, "loss_threshold": .02, "min_change": .019}, "edge", "relative cue")),
    ("seam-compare", Operation("Compare seam transects", "Seams and loss", 2, 2, "line", transects.seam_difference,
                               {"second_shift_x":0,"second_shift_y":0,"loss_threshold":.02,"half_width_mm":.12}, None, "relative cue")),
    ("channel", Operation("Tear opening continuity", "Seams and loss", 1, 1, "pair", inlets.check_channel,
                         {"loss_threshold":.018}, "path", "relative cue")),
    ("basin", Operation("Loss opening connectivity", "Seams and loss", 1, 1, "polygon", inlets.classify_basins,
                       {"loss_threshold":.025,"minimum_pixels":14}, "loss", "relative cue")),
    ("cloth-point", Operation("Cloth material point check", "Seams and loss", 1, 1, "point", transects.cloth_pin,
                              {"radius":1,"threshold":.02}, None, "relative cue")),
    ("punctures", Operation("Needle puncture evidence", "Seams and loss", 1, 1, "polygon", seams.inspect_punctures,
                           {"background_radius":5.4,"needle_depth":.065,"mark_separation_px":6}, "puncture", "local luma departure")),
    ("stitch-spacing", Operation("Stitch spacing record", "Seams and loss", 1, 1, "line", seams.seam_spacing,
                                {"spacing_mm":.11,"maximum_gap_mm":3.6}, "path", "mm")),
    ("fragile-yarn", Operation("Fragile yarn check", "Seams and loss", 1, 1, "polygon", seams.fragile_yarn_check,
                              {"vulnerable_chroma":35,"minimum_stitch_support":.83}, "yarn", "Lab yarn cue")),
    ("stitch-pitch", Operation("Repeat stitch pitch", "Seams and loss", 1, 1, "line", seams.stitch_repeat,
                               {"needle_depth":.058,"minimum_gap_mm":.48}, "puncture", "mm")),
    ("fray", Operation("Frayed edge margin", "Seams and loss", 1, 1, "polygon", seams.fray_margin,
                      {"thread_threshold":.25,"minimum_border_mm":.44}, "edge", "mm")),
    ("area", Operation("Cloth area ledger", "Material", 1, 1, "polygon", cover.area_ledger,
                      {"dye_green":.10,"loss_tint":.06,"minimum_cover":.75}, "dye", "green ratio")),
    ("classify", Operation("Material by reference colour", "Material", 1, 1, "polygon", cover.classify_cover,
                          {"distance_cutoff":5,"ambiguity":1.1}, "uncertain", "colour score")),
    ("support", Operation("Original coverage gaps", "Material", 1, 1, "polygon", cover.survey_gap,
                         {"reliable_margin_mm":1.0}, "gaps", "mm")),
    ("patch", Operation("Colour patch readings", "Photometry", 1, 1, "polygon", colour.patch_colour,
                       {"maximum_chroma":10.5}, "unusual", "L*")),
    ("neutral", Operation("Neutral-panel balance", "Photometry", 1, 1, "polygon", colour.neutral_balance,
                         {"gain_limit":1.55}, "clipping", "L*")),
    ("exposure", Operation("Broad exposure consistency", "Photometry", 1, 1, "polygon", colour.exposure_falloff,
                          {"radius":12,"limit":.18}, "shade", "relative luma")),
    ("tone", Operation("Image tone clipping", "Photometry", 1, 1, "none", render.histogram_review,
                      {"palette":"linen","low":.06,"high":.55}, None, "linear luma")),
    ("glint", Operation("Specular glint", "Photometry", 1, 1, "polygon", reflectance.glint_map,
                       {"light_limit":.65,"departure":.17,"minimum_pixels":6}, "glint", "linear luma")),
    ("shadow", Operation("Shadow interpretation", "Photometry", 1, 1, "polygon", reflectance.shadows,
                        {"reference_radius":12,"shadow_ratio":.67,"blue_change":.19}, "shade", "relative luma")),
    ("hue", Operation("Local hue departure", "Photometry", 1, 1, "polygon", reflectance.glare_gradient,
                     {"radius":4.2,"minimum":.15}, "unusual", "degrees")),
    ("registration", Operation("Specimen photo registration", "Repeat examination", 2, 2, "none", registration.registration_report,
                               {"model":"translation","shift_x":0,"shift_y":0}, None, "linear luma")),
    ("light-compare", Operation("Paired image luminance", "Repeat examination", 2, 2, "polygon", registration.paired_light,
                               {"model":"translation","shift_x":0,"shift_y":0,"delta_light":.12}, "selection", "linear luma difference")),
    ("overlay", Operation("Optical layer overlay", "Repeat examination", 2, 2, "none", registration.overlay_payload,
                         {"shift_x":0,"shift_y":0,"weight":.5}, None, "linear luma")),
    ("lab-pair", Operation("Matched photo colour change", "Repeat examination", 2, 2, "polygon", colour_change.matched_lab,
                          {"model":"translation","shift_x":0,"shift_y":0,"minimum_delta":8,
                           "a_level_1":-1.5,"a_level_2":1.5,"b_level_1":-1.5,"b_level_2":1.5,
                           "swatch_tolerance":1.0,"swatch_preference":"backing"}, "unusual", "ΔE Lab")),
    ("overlap", Operation("Adjacent fragment overlap", "Repeat examination", 2, 9, "none", mosaic.assemble_survey,
                         {"max_conflict":.12,"feather_px":10}, "uncertain", "linear luma")),
    ("exposure-pair", Operation("Paired opening changes", "Repeat examination", 2, 2, "polygon", repeat_conditions.pair_exposure_operation,
                               {"loss_threshold":.02,"threshold_margin":.012}, "loss", "relative cue change")),
    ("condition-series", Operation("Recorded surface condition", "Repeat examination", 3, 12, "polygon", repeat_conditions.surface_condition_series,
                              {"loss_threshold":.02}, "loss", "observed fraction")),
    ("illumination-response", Operation("Illuminance response check", "Repeat examination", 3, 12, "polygon", repeat_conditions.illuminance_consistency,
                             {"minimum_change":.018}, "uncertain", "agreement ratio")),
    ("texture", Operation("Weave microtexture", "Weave", 1, 1, "polygon", texture.surface_roughness,
                         {"radius":2.4,"rough_limit":.04}, "ripple", "local luma departure")),
    ("direction", Operation("Thread direction", "Weave", 1, 1, "polygon", texture.surface_direction,
                           {"confidence":.61,"radius":4.5}, "ripple", "degrees")),
    ("spectrum", Operation("Cloth thread spacing", "Weave", 1, 1, "polygon", texture.ripple_spectrum,
                          {"minimum_cycle_pixels":4,"maximum_cycle_pixels":50}, "selection", "linear luma")),
    ("edge-density", Operation("Image edge density", "Weave", 1, 1, "polygon", texture.edge_density,
                              {"radius":2.5,"threshold":.07}, "edge", "local luma gradient")),
    ("scale", Operation("Cloth scale cross-check", "Scale", 1, 1, "none", scale.scale_crosscheck,
                       {"min_coverage":.88,"relative_tolerance":.055}, "path", "linear luma")),
    ("known-area", Operation("Known-area calibration check", "Scale", 1, 1, "polygon", scale.polygon_scale,
                            {"reference_area_mm2":10,"minimum_coverage":.75}, "selection", "linear luma")),
    ("distance", Operation("Measured cloth distance", "Scale", 1, 1, "line", scale.distance_read,
                          {"spacing_mm":.065}, None, "linear luma")),
    ("objects", Operation("Measured footprint shapes", "Material", 1, 1, "polygon", objects.outlines,
                          {"descriptor":"loss","threshold":.041,"min_pixels":12}, "selection", "relative cue")),
    ("margin", Operation("Footprint inner support", "Material", 1, 1, "polygon", objects.footprint_core,
                         {"descriptor":"loss","margin_mm":.35}, "selection", "mm")),
    ("cover-grid", Operation("Cloth-square cover", "Material", 1, 1, "polygon", cloth_grid.cover_grid,
                             {"spacing_mm":2.0,"minimum_support":.73}, "loss", "fraction")),
    ("square-colour", Operation("Cloth-square colour agreement", "Material", 1, 1, "polygon", cloth_grid.patch_consistency,
                               {"spacing_mm":2.0,"departure":12}, "unusual", "Lab distance")),
    ("edges", Operation("Connected image edges", "Weave", 1, 1, "polygon", lineaments.measured_edge_network,
                        {"strong_edge":.082,"near_edge":.026,"smoothing":1.2}, "edge", "luma gradient")),
    ("landmarks", Operation("Specimen landmark density", "Weave", 1, 1, "polygon", lineaments.survey_distinctness,
                            {"footprint_px":9,"strong":.05}, "selection", "gradient interaction")),
    ("flatness", Operation("Flat target consistency", "Photometry", 1, 1, "polygon", quality.flatness_grid,
                          {"cell_px":24,"maximum_deviation":.09}, "uncertain", "linear luma")),
    ("focus", Operation("Optical focus field", "Photometry", 1, 1, "polygon", quality.focus_grid,
                       {"cell_px":32,"minimum_structure":.025}, "uncertain", "relative support")),
    ("edge-resolution", Operation("Optical edge resolution", "Photometry", 1, 1, "pair", optical_quality.inspect_edge,
                                  {"half_width_px":6.5,"minimum_contrast":.10}, "selection", "linear luma")),
    ("symmetry", Operation("Opposite-side contrast", "Photometry", 1, 1, "polygon", quality.symmetry_check,
                           {"delta_light":.065}, "uncertain", "linear luma")),
    ("contours", Operation("Luminance contour paths", "Weave", 1, 1, "polygon", contours.draw_contours,
                           {"smoothing":.85}, "path", "linear luma")),
    ("dye", Operation("Dyed fibre density", "Material", 1, 1, "polygon", fibres.dye_density,
                            {"dye_hue_degrees":174,"hue_half_width_degrees":23,"minimum_chroma":9,"density_radius":5}, "dye", "dye coverage")),
    ("dye-border", Operation("Dye boundary reserve", "Material", 1, 1, "polygon", fibres.dye_border,
                              {"inner_width_mm":.33,"outer_width_mm":.66}, "edge", "mm")),
    ("dye-match", Operation("Dye reference match", "Material", 1, 2, "polygon", fibres.match_dye_patch,
                               {"pigment_margin":3,"lightness_span":14}, "dye", "Lab dye difference")),
    ("route", Operation("Continuous fabric trace", "Seams and loss", 1, 1, "pair", routes.photo_route,
                       {"maximum_loss_cue":.027,"minimum_clearance_mm":.07}, "path", "mm")),
    ("clearance", Operation("Seam clearance profile", "Seams and loss", 1, 1, "pair", routes.line_of_sight,
                           {"min_clearance_mm":.08}, None, "mm")),
    ("transport", Operation("Portable photo fidelity", "Photometry", 1, 1, "none", native_check.transport,
                           {"delta_limit":.05}, "unusual", "Lab distance")),
    ("colour-variation", Operation("Local colour variability", "Photometry", 1, 1, "polygon", native_check.contextual_colour_spread,
                                  {"averaging":3.5,"limit":5}, "unusual", "Lab chroma")),
])


def known_operation(name):
    if not isinstance(name, str) or name not in TOOLS:
        raise InputError("Choose an available measurement operation.")
    return TOOLS[name]


def _carry_swatch_calibration(store, workspace_id, frame_ids, options):
    """Use the a/b offsets actually adopted by the matched-photo result on these same two captures."""
    if "calibrated_a_offset" in options and "calibrated_b_offset" in options:
        return
    saved = options.get("calibration_result")
    if saved is not None:
        chosen = store.find_result(record_id(saved, "calibration result"))
        if chosen.workspace_id != workspace_id:
            raise InputError("The chosen calibration result belongs to another survey.")
        if chosen.operation != "lab-pair":
            raise InputError("The chosen result is not a Matched photo colour change.")
        matches = [chosen.public()]
    else:
        matches = [
            result for result in store.list_results(workspace_id)
            if result["operation"] == "lab-pair"
            and sorted(result["captures"]) == sorted(frame_ids)
            and "calibration" in result["report"]
        ]
    if not matches:
        raise InputError(
            "Save a Matched photo colour change on these same two captures with both swatches first, "
            "then choose that calibration result."
        )
    if len(matches) > 1:
        raise InputError("More than one swatch calibration exists for these captures; choose the calibration result to use.")
    chosen = matches[0]
    if sorted(chosen["captures"]) != sorted(frame_ids):
        raise InputError("The chosen calibration was not measured on these same two source photos.")
    calibration = chosen["report"].get("calibration")
    if not isinstance(calibration, dict) or "a_offset" not in calibration or "b_offset" not in calibration:
        raise InputError("The chosen matched-photo result has no adopted swatch offsets.")
    options.pop("calibration_result", None)
    options["calibrated_a_offset"] = calibration["a_offset"]
    options["calibrated_b_offset"] = calibration["b_offset"]
    options["calibration_source"] = chosen["id"]
    options["swatch_preference"] = calibration.get("swatch_preference")


def compute(store, workspace_id, operation, capture_ids, parameters):
    tool = known_operation(operation)
    frame_ids = [
        record_id(item, "capture")
        for item in sequence(capture_ids, "Selected captures", tool.minimum, tool.maximum)
    ]
    if len(set(frame_ids)) != len(frame_ids):
        raise InputError("Choose different captures for this comparison.")
    handles = [store.find_capture(key, workspace_id) for key in frame_ids]
    frames = [store.load_frame(handle) for handle in handles]
    options = dict(tool.defaults)
    options.update(mapping(parameters, "Measurement parameters"))
    if operation == "dye-match" and len(frames) > 1:
        _carry_swatch_calibration(store, workspace_id, frame_ids, options)
    if tool.maximum > 2:
        report, arrays = tool.handler(frames, options)
    elif operation == "dye-match" and len(frames) == 2:
        report, arrays = fibres.matched_dye_change(frames[0], frames[1], options)
    else:
        report, arrays = tool.handler(*frames, options)
    if np.asarray(arrays["main"]).shape != frames[0].shape:
        raise RuntimeError("An operation returned a plane outside its reference coordinate grid.")
    report["unit"] = tool.unit
    report["default_layer"] = tool.layer
    source = [
        {"id": handle.id, "name": handle.measurement.name, "capture_time": handle.measurement.captured_at}
        for handle in handles
    ]
    report["captures"] = source
    return handles, options, report, arrays


def compare_planes(expected, current):
    features = []
    for name in sorted(set(expected) | set(current)):
        a = expected.get(name)
        b = current.get(name)
        if a is None or b is None or a.shape != b.shape or a.dtype != b.dtype:
            features.append({"plane": name, "match": False, "reason": "Plane dimensions, data type or name changed."})
        elif np.array_equal(a, b, equal_nan=True):
            features.append({"plane": name, "match": True, "size": list(a.shape)})
        else:
            finite = np.isfinite(a) & np.isfinite(b)
            unequal_support = np.count_nonzero(np.isfinite(a) != np.isfinite(b))
            deviation = np.abs(a[finite].astype(float) - b[finite].astype(float))
            features.append(
                {
                    "plane": name, "match": False, "max_abs_change": float(deviation.max()) if len(deviation) else None,
                    "different_support": int(unequal_support), "size": list(a.shape),
                }
            )
    return features


def reproduce(store, result):
    store.verify_result_sources(result)
    expected = store.load_result_arrays(result)
    _, _, report, arrays = compute(store, result.workspace_id, result.operation, result.captures, result.params)
    normalized = {
        key: np.asarray(value, dtype=expected[key].dtype) if key in expected else value for key, value in arrays.items()
    }
    files = compare_planes(expected, normalized)
    same_report = json_text(report) == json_text(result.report)
    return {
        "match": same_report and all(plane["match"] for plane in files),
        "report_match": same_report,
        "current_report_hash": hash_data(json_text(report).encode()),
        "stored_report_hash": hash_data(json_text(result.report).encode()),
        "compared_planes": files,
    }
