"""Native-image needle-mark, seam geometry and conservation-support observations."""

from dataclasses import dataclass
from itertools import product

import numpy as np
from scipy.ndimage import label, maximum_filter
from scipy.signal import find_peaks

from .colour import local_average, luminance_from_frame, rgb_lab
from .cover import summaries
from .spatial import along_line, distance_to_invalid, image_points, read_polygon, sample
from .values import InputError, finite_list, integer, member, rounded, sequence, value_range


@dataclass(frozen=True)
class Pass:
    vertices: np.ndarray
    pixels: np.ndarray
    distances: np.ndarray
    values: np.ndarray
    observed: np.ndarray

    @property
    def length(self):
        return float(self.distances[-1])


def transverse_pass(frame, vertices, plane, support, pitch):
    scale=frame.metadata.mm_per_pixel
    stations=along_line(vertices,pitch/scale,scale)
    readings, weights=sample(plane,support,stations.pixels,.98)
    return Pass(vertices,stations.pixels,stations.distances,readings,np.isfinite(readings))


def _puncture_strength(frame, radius):
    light, valid=luminance_from_frame(frame)
    base, local_support=local_average(light,valid,radius,.92)
    support=valid & local_support
    return np.where(support,base-light,np.nan),support


def inspect_punctures(frame, params):
    outline, patch=read_polygon(params.get("points"),frame.shape)
    shoulder=value_range(params.get("background_radius",5.4),"Local backing reference (px)",1,22)
    depth=value_range(params.get("needle_depth",.065),"Minimum local darkness",.002,.8)
    separation=integer(params.get("mark_separation_px",6),"Puncture separation (px)",2,40)
    limit=integer(params.get("maximum_marks",45),"Maximum marked punctures",1,200)
    field, valid=_puncture_strength(frame,shoulder)
    usable=patch & valid
    material=usable & (field>=depth)
    indices, count=label(material)
    local_max=maximum_filter(np.where(usable,field,-np.inf),size=2*separation+1)
    candidates=material & (field==local_max)
    coords=np.argwhere(candidates)
    ranked=sorted(coords.tolist(),key=lambda ij:(-field[tuple(ij)],ij))
    positions=[]
    seen=set()
    scale=frame.metadata.mm_per_pixel
    component_size=np.bincount(indices.ravel(),minlength=count+1)
    for y,x in ranked:
        index=int(indices[y,x])
        if index in seen:
            continue
        seen.add(index)
        positions.append({
            "position":[int(x),int(y)],"local_darkness":rounded(field[y,x],5),
            "footprint_pixels":int(component_size[index]),
            "area_mm2":rounded(component_size[index]*scale**2,5),
        })
        if len(positions)>=limit:
            break
    keep=np.zeros(frame.shape,dtype=bool)
    for observation in positions:
        x,y=observation["position"]
        keep[y,x]=True
    return {
        "title":"Needle puncture evidence",
        "annotation":outline.tolist(),
        "geometry":[item["position"] for item in positions],
        "statistics":{
            "measured_pixels":int(usable.sum()), "punctures":len(positions),
            "minimum_local_darkness":depth,
        },
        "punctures":positions,
        "legend":"Local dark centres are marked for checking against the physical sewing holes.",
    },{"main":np.where(usable,field,np.nan),"support":usable,"puncture":keep}


def seam_spacing(frame, params):
    vertices=image_points(params.get("points"),frame.shape,"Observed needle positions in stitch order",2,30)
    pitch=value_range(params.get("spacing_mm",.11),"Measurement step (mm)",.015,5)
    threshold=value_range(params.get("maximum_gap_mm",3.6),"Long stitch threshold (mm)",.02,150)
    probe=value_range(params.get("background_radius",4.2),"Local thread reference (px)",1,22)
    field,valid=_puncture_strength(frame,probe)
    hole_strength,_=sample(field,valid,vertices,.98)
    marks=[]
    track=np.zeros(frame.shape,dtype=bool)
    for index,(left,right) in enumerate(zip(vertices[:-1],vertices[1:],strict=True),1):
        details=transverse_pass(frame,np.array([left,right]),field,valid,pitch)
        assigned=np.rint(details.pixels[details.observed]).astype(int)
        if len(assigned):
            track[assigned[:,1],assigned[:,0]]=True
        marks.append({
            "stitch":index, "start":left.tolist(),"end":right.tolist(),
            "distance_mm":rounded(details.length,5),"long_gap":details.length>threshold,
            "sample_count":len(details.observed),
            "observed_samples":int(details.observed.sum()),
            "ends_with_original_readings":bool(np.isfinite(hole_strength[index-1:index+1]).all()),
        })
    gaps=[row["distance_mm"] for row in marks]
    return {
        "title":"Stitch spacing record",
        "annotation":vertices.tolist(),
        "statistics":{
            "positions":len(vertices),"spacing_median_mm":rounded(np.median(gaps),5),
            "widest_spacing_mm":max(gaps),"wide_gaps":sum(row["long_gap"] for row in marks),
            "measured_hole_centres":int(np.isfinite(hole_strength).sum()),
        },
        "puncture_strengths":finite_list(hole_strength,5),"stitches":marks,
        "legend":"Distances follow the marked needle holes on the source. Gaps without raw coverage are listed separately.",
    },{"main":field,"support":valid,"path":track}


def _hole_row(payload, frame, label_name, maximum):
    points = image_points(payload, frame.shape, label_name + " needle holes", 1, maximum)
    height, width = frame.shape
    rows = []
    for index, (x, y) in enumerate(points):
        px, py = int(round(x)), int(round(y))
        px = min(max(px, 0), width - 1)
        py = min(max(py, 0), height - 1)
        rows.append({
            "index": index, "position": [int(x), int(y)], "pixel": [px, py],
            "measured": bool(frame.valid[py, px]),
        })
    return rows


def _flag_previous_marks(rows, previous):
    """Mark holes that coincide with previously saved Needle puncture evidence."""
    known = set()
    for entry in previous or []:
        if not isinstance(entry, dict):
            continue
        position = entry.get("position")
        if isinstance(position, (list, tuple)) and len(position) == 2:
            known.add((int(round(position[0])), int(round(position[1]))))
    for row in rows:
        x, y = row["position"]
        row["previously_marked"] = (x, y) in known


def _complete_match(left, right, limit_mm, scale):
    """Order-preserving complete matching; every right hole used at most once.

    Returns (candidates, distances). Candidates is empty when no complete plan
    exists; each entry is (index pairs, millimetre spans, reused-hole count).
    """
    n_left, n_right = len(left), len(right)
    allowed = np.zeros((n_left, n_right), dtype=bool)
    distances = np.full((n_left, n_right), np.inf)
    for i, j in product(range(n_left), range(n_right)):
        span = float(np.linalg.norm(np.array(left[i]["position"], dtype=float)
                                    - np.array(right[j]["position"], dtype=float)) * scale)
        distances[i, j] = span
        if span <= limit_mm:
            allowed[i, j] = True

    # reachable[i][j]: left holes 0..i can be completed using right holes up to index j
    reachable = np.zeros((n_left, n_right), dtype=bool)
    for i in range(n_left):
        for j in range(i, n_right):
            if not allowed[i, j]:
                continue
            if i == 0:
                reachable[i, j] = True
            elif j >= 1:
                reachable[i, j] = bool(reachable[i - 1, :j].any())

    candidates = []
    if reachable[n_left - 1].any():
        for last in np.flatnonzero(reachable[n_left - 1]):
            chosen = [int(last)]
            for i in range(n_left - 1, 0, -1):
                earlier = np.flatnonzero(reachable[i - 1, : chosen[-1]])
                if earlier.size == 0:  # pragma: no cover - reachability guarantees a predecessor
                    chosen = None
                    break
                chosen.append(int(earlier[-1]))
            if chosen is None:
                continue
            pairs = list(enumerate(reversed(chosen)))
            spans = [float(distances[i, j]) for i, j in pairs]
            reused = sum(
                int(left[i]["previously_marked"]) + int(right[j]["previously_marked"])
                for i, j in pairs
            )
            candidates.append((pairs, spans, reused))
    return candidates, distances


def stitch_plan(frame, params):
    outline, zone = read_polygon(params.get("points"), frame.shape)
    limit_mm = value_range(params.get("maximum_span_mm", 4.0), "Maximum stitch span (mm)", 0.01, 150)
    mode = member(params.get("preference", "reuse"), ("reuse", "tight"), "Plan preference")
    left = _hole_row(params.get("left_holes"), frame, "Left row", 4)
    right = _hole_row(params.get("right_holes"), frame, "Right row", 6)
    if len(right) < len(left):
        raise InputError("The right row needs at least as many holes as the left row.")
    _flag_previous_marks(left, params.get("previous_punctures"))
    _flag_previous_marks(right, params.get("previous_punctures"))

    unmeasured = [
        {"side": side, "hole": row["index"], "position": row["position"]}
        for side, rows in (("left", left), ("right", right)) for row in rows if not row["measured"]
    ]
    if unmeasured:
        raise InputError("Exclude every hole without original measured support before planning stitches.")

    candidates, distances = _complete_match(left, right, limit_mm, frame.metadata.mm_per_pixel)
    if not candidates:
        return {
            "title": "Needle stitch plan", "annotation": outline.tolist(),
            "statistics": {
                "left_holes": len(left), "right_holes": len(right),
                "maximum_span_mm": limit_mm, "plan_found": False,
                "reused_previous_holes": 0, "tightest_span_mm": None,
            },
            "stitches": [], "unselected_right_holes": [row["index"] for row in right],
            "decision": {
                "usable": False,
                "reason": "No complete order-preserving plan keeps every stitch within the span limit.",
            },
            "legend": "A complete top-to-bottom plan must match every left hole without crossing or reusing a right hole.",
        }, {"main": np.where(frame.valid & zone, 0.0, np.nan), "support": frame.valid & zone,
            "puncture": np.zeros(frame.shape, dtype=bool), "path": np.zeros(frame.shape, dtype=bool)}

    if mode == "reuse":
        ranking = sorted(candidates, key=lambda item: (-item[2], max(item[1]), sum(item[1]), item[0]))
    else:
        ranking = sorted(candidates, key=lambda item: (max(item[1]), -item[2], sum(item[1]), item[0]))
    pairs, spans, reused = ranking[0]

    track = np.zeros(frame.shape, dtype=bool)
    selected_holes = np.zeros(frame.shape, dtype=bool)
    stitch_rows = []
    for number, (i, j) in enumerate(pairs, 1):
        start = left[i]["position"]
        end = right[j]["position"]
        passage = along_line(np.array([start, end], dtype=float),
                             max(0.02, frame.metadata.mm_per_pixel * 0.45),
                             frame.metadata.mm_per_pixel)
        pixels = np.rint(passage.pixels).astype(int)
        pixels[:, 0] = np.clip(pixels[:, 0], 0, frame.shape[1] - 1)
        pixels[:, 1] = np.clip(pixels[:, 1], 0, frame.shape[0] - 1)
        track[pixels[:, 1], pixels[:, 0]] = True
        for row in (left[i], right[j]):
            px, py = row["pixel"]
            selected_holes[py, px] = True
        stitch_rows.append({
            "stitch": number, "left_hole": i, "right_hole": j,
            "start": start, "end": end, "span_mm": rounded(spans[number - 1], 5),
            "within_limit": spans[number - 1] <= limit_mm,
            "reuses_previous_hole": bool(left[i]["previously_marked"] or right[j]["previously_marked"]),
        })
    chosen_right = {j for _, j in pairs}
    support = frame.valid & zone
    return {
        "title": "Needle stitch plan", "annotation": outline.tolist(),
        "statistics": {
            "left_holes": len(left), "right_holes": len(right),
            "maximum_span_mm": limit_mm, "plan_found": True,
            "reused_previous_holes": reused,
            "tightest_span_mm": rounded(max(spans), 5),
            "median_span_mm": rounded(float(np.median(spans)), 5),
            "unselected_right_holes": len(right) - len(pairs),
            "preference": mode,
        },
        "stitches": stitch_rows,
        "unselected_right_holes": [row["index"] for row in right if row["index"] not in chosen_right],
        "decision": {
            "usable": True,
            "reason": "Every left hole has an order-preserving right partner within the span limit.",
        },
        "legend": "Stitches run top to bottom without crossing, and each right hole is used at most once.",
    }, {"main": np.where(support, 0.0, np.nan), "support": support,
        "puncture": selected_holes, "path": track}


def _fragile_yarn(frame, area, minimum_chroma):
    lab=rgb_lab(frame.rgb)
    positive=lab[...,2]-0.18*lab[...,1]
    measured=frame.valid & area
    candidate=measured & (positive>=minimum_chroma)
    labels,_=label(candidate)
    count=np.bincount(labels.ravel())
    chosen=count>=4
    chosen[0]=False
    isolated=chosen[labels]
    return positive,measured,isolated,np.where(isolated,labels,0)


def _stitch_clearance(frame, rows, signal, known, labelled, minimum_share, yarn_cap):
    checked = []
    yarn_stitches = {}
    for number, pair in enumerate(rows, 1):
        vertices = image_points(pair, frame.shape, "A complete stitch line", 2, 2)
        result = transverse_pass(frame, vertices, signal, known, max(.03, frame.metadata.mm_per_pixel * .45))
        measured_fraction = float(result.observed.mean())
        closest = np.rint(result.pixels).astype(int)
        rib_ids = np.rint(labelled[closest[:, 1], closest[:, 0]]).astype(int)
        supported = result.observed
        # A yarn sampled several times along one stitch still counts as a single stitch on that yarn.
        selected_ids = {int(rib) for rib in np.unique(rib_ids[(rib_ids > 0) & supported])}
        touched = int(np.count_nonzero((rib_ids > 0) & supported))
        for rib in selected_ids:
            yarn_stitches.setdefault(rib, set()).add(number)
        checked.append({
            "stitch": number, "length_mm": rounded(result.length, 4),
            "observed_share": rounded(measured_fraction, 4),
            "adequate_support": measured_fraction >= minimum_share,
            "vulnerable_sample_count": touched,
            "native_yarn_ids": sorted(selected_ids),
            "ends": vertices.tolist(),
        })
    overloads = [
        {"native_yarn_id": rib, "stitch_count": len(stitch_numbers),
         "stitches": sorted(stitch_numbers), "maximum_stitches_per_yarn": yarn_cap}
        for rib, stitch_numbers in sorted(yarn_stitches.items()) if len(stitch_numbers) > yarn_cap
    ]
    for row in checked:
        row["overloaded_yarn_ids"] = [
            item["native_yarn_id"] for item in overloads
            if row["stitch"] in item["stitches"]
        ]
    return checked, overloads, yarn_stitches


def fragile_yarn_check(frame, params):
    outline, zone = read_polygon(params.get("points"), frame.shape)
    minimum = value_range(params.get("vulnerable_chroma", 35), "Warm yarn cue", 0, 95)
    minimum_share = value_range(params.get("minimum_stitch_support", .83), "Minimum stitch support", .1, 1)
    yarn_cap = integer(params.get("maximum_stitches_per_yarn", 1),
                       "Maximum stitches reaching one yarn", 1, 24)
    readings = sequence(params.get("stitches", []), "Existing stitch lines", 0, 24)
    signal, known, yarns, labelled = _fragile_yarn(frame, zone, minimum)
    checks, overloads, yarn_stitches = _stitch_clearance(
        frame, readings, signal, frame.valid, labelled, minimum_share, yarn_cap
    )
    supported = all(row["adequate_support"] for row in checks)
    can_review = bool(known.any()) and supported and not overloads
    if not known.any():
        reason = "The drawn region has no measured original pixels."
    elif not supported:
        reason = "At least one stitch line lacks the required original photo support."
    elif overloads:
        names = ", ".join(
            f"yarn {item['native_yarn_id']} (stitches {'/'.join(map(str, item['stitches']))})"
            for item in overloads
        )
        reason = f"A yarn is reached by more than {yarn_cap} stitch(es): {names}."
    else:
        reason = "Each stitch keeps its photo support and no vulnerable yarn exceeds the stitch cap."
    yarn_rows = summaries(labelled, signal, frame.metadata.mm_per_pixel, 4)
    for row in yarn_rows:
        row["distinct_stitches"] = len(yarn_stitches.get(int(row["patch"]), ()))
        row["over_cap"] = row["distinct_stitches"] > yarn_cap
    return {
        "title": "Fragile yarn check", "annotation": outline.tolist(),
        "statistics": {
            "measured_pixels": int(known.sum()), "vulnerable_yarn_pixels": int(yarns.sum()),
            "identified_ribs": int(np.unique(labelled[yarns]).size),
            "stitches_with_evidence": sum(row["adequate_support"] for row in checks),
            "maximum_stitches_per_yarn": yarn_cap,
            "yarns_over_cap": len(overloads),
        },
        "yarns": yarn_rows,
        "stitches": checks,
        "yarn_overloads": overloads,
        "decision": {"usable": can_review, "reason": reason},
        "legend": "The colour cue flags potentially vulnerable yarn. Stitches on the same yarn are counted once per stitch.",
    }, {"main": np.where(known, signal, np.nan), "support": known, "yarn": yarns, "yarn_labels": labelled}


def stitch_repeat(frame, params):
    vertices=image_points(params.get("points"),frame.shape,"Single traced stitch row",2,18)
    shoulder=value_range(params.get("background_radius",4.2),"Local thread reference (px)",1,22)
    floor=value_range(params.get("needle_depth",.058),"Minimum puncture prominence",.001,.6)
    separation=value_range(params.get("minimum_gap_mm",.48),"Minimum needle separation (mm)",.02,25)
    pitch=max(.02,frame.metadata.mm_per_pixel*.7)
    field,valid=_puncture_strength(frame,shoulder)
    observations=transverse_pass(frame,vertices,field,valid,pitch)
    minimum_samples=max(1,int(np.floor(separation/pitch)))
    shown=np.where(observations.observed,observations.values,-np.inf)
    choices, properties=find_peaks(shown,distance=minimum_samples,prominence=floor)
    safe=[]
    for index,prominence in zip(choices,properties["prominences"],strict=True):
        if not np.isfinite(prominence) or not observations.observed[index-1:index+2].all():
            continue
        safe.append(int(index))
    gap_lengths=np.diff(observations.distances[safe])
    marks=np.zeros(frame.shape,dtype=bool)
    for x,y in np.rint(observations.pixels[safe]).astype(int):
        marks[y,x]=True
    return {
        "title":"Repeat stitch pitch","annotation":vertices.tolist(),
        "statistics":{
            "observed_stations":int(observations.observed.sum()),
            "puncture_peaks":len(safe),
            "median_pitch_mm":rounded(np.median(gap_lengths),5) if len(gap_lengths) else None,
            "pitch_range_mm":finite_list([gap_lengths.min(),gap_lengths.max()],5) if len(gap_lengths) else [],
        },
        "profile":{"offset_mm":finite_list(observations.distances,5),"luminance":finite_list(observations.values,5)},
        "observed_positions":observations.pixels[safe].tolist(),
        "legend":"Pitch is estimated along the traced original needle row from measured dark marks.",
    },{"main":field,"support":valid,"puncture":marks}


def fray_margin(frame, params):
    outline, selected=read_polygon(params.get("points"),frame.shape)
    light,support=luminance_from_frame(frame)
    threshold=value_range(params.get("thread_threshold",.25),"Fibre brightness threshold",.01,.95)
    min_width=value_range(params.get("minimum_border_mm",.44),"Cloth edge margin (mm)",.03,18)
    actual=selected & support
    cloth=actual & (light>=threshold)
    w=distance_to_invalid(cloth,frame.metadata.mm_per_pixel)
    local=cloth&(w<=min_width)
    labels,_=label(local)
    return {
        "title":"Frayed edge margin","annotation":outline.tolist(),
        "statistics":{
            "original_pixels":int(actual.sum()), "fibre_pixels":int(cloth.sum()),
            "thin_edge_px":int(local.sum()),"margin_mm":min_width,
            "edge_observed_width_mm":rounded(np.median(w[local]),5) if local.any() else None,
        },
        "edge_sections":summaries(labels,w,frame.metadata.mm_per_pixel,4,20),
        "legend":"Thin cloth is shown only around measured fabric edges inside the recorded region.",
    },{"main":np.where(actual,w,np.nan),"support":actual,"edge":local}
