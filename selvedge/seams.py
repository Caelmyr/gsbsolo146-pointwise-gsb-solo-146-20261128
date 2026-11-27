"""Native-image needle-mark, seam geometry and conservation-support observations."""

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import label, maximum_filter
from scipy.signal import find_peaks

from .colour import local_average, luminance_from_frame, rgb_lab
from .cover import summaries
from .spatial import along_line, distance_to_invalid, image_points, read_polygon, sample
from .values import InputError, finite_list, integer, rounded, sequence, value_range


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


def _stitch_clearance(frame, rows, signal, known, labelled, minimum_share):
    checked=[]
    for number,pair in enumerate(rows,1):
        vertices=image_points(pair,frame.shape,"A complete stitch line",2,2)
        result=transverse_pass(frame,vertices,signal,known,max(.03,frame.metadata.mm_per_pixel*.45))
        measured_fraction=float(result.observed.mean())
        closest=np.rint(result.pixels).astype(int)
        rib_ids=labelled[closest[:,1],closest[:,0]]
        supported=result.observed
        selected_ids=np.unique(rib_ids[(rib_ids>0)&supported])
        touched=int(np.count_nonzero((rib_ids>0)&supported))
        checked.append({
            "stitch":number,"length_mm":rounded(result.length,4),
            "observed_share":rounded(measured_fraction,4),
            "adequate_support":measured_fraction>=minimum_share,
            "vulnerable_sample_count":touched,
            "native_yarn_ids":selected_ids.tolist(),
            "ends":vertices.tolist(),
        })
    return checked


def fragile_yarn_check(frame, params):
    outline, zone=read_polygon(params.get("points"),frame.shape)
    minimum=value_range(params.get("vulnerable_chroma",35),"Warm yarn cue",0,95)
    minimum_share=value_range(params.get("minimum_stitch_support",.83),"Minimum stitch support",.1,1)
    readings=sequence(params.get("stitches",[]),"Existing stitch lines",0,24)
    signal,known,yarns,labelled=_fragile_yarn(frame,zone,minimum)
    checks=_stitch_clearance(frame,readings,signal,frame.valid,labelled,minimum_share)
    can_review=bool(known.any()) and all(row["adequate_support"] for row in checks)
    return {
        "title":"Fragile yarn check","annotation":outline.tolist(),
        "statistics":{
            "measured_pixels":int(known.sum()),"vulnerable_yarn_pixels":int(yarns.sum()),
            "identified_ribs":int(np.unique(labelled[yarns]).size),
            "stitches_with_evidence":sum(row["adequate_support"] for row in checks),
        },
        "yarns":summaries(labelled,signal,frame.metadata.mm_per_pixel,4),
        "stitches":checks,
        "decision":{"usable":can_review,"reason":"The region and drawn stitches have usable original support." if can_review
                    else "This check has insufficient source coverage."},
        "legend":"The colour cue flags potentially vulnerable yarn. Each drawn stitch is checked for source support.",
    },{"main":np.where(known,signal,np.nan),"support":known,"yarn":yarns,"yarn_labels":labelled}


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
