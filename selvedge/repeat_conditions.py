"""Observed changes in colour cues at registered textile photographs."""

from dataclasses import dataclass
from itertools import pairwise

import numpy as np

from .cover import area_mm2, share
from .colour import luminance_from_frame
from .spatial import read_polygon, warp
from .transects import evidence_plane
from .values import InputError, instant, mapping, rounded, sequence, value_range


@dataclass(frozen=True)
class Visit:
    label: str
    lux: float | None
    time: object
    plane: np.ndarray
    valid: np.ndarray
    shift: tuple[float,float]


def _observed(frames, params, eligible, raw_light=False):
    if not eligible <= len(frames) <= 12:
        raise InputError(f"Provide {eligible} to twelve measured survey visits.")
    if np.prod(frames[0].shape)*len(frames)>4_000_000:
        raise InputError("Use fewer or smaller visits for a shared image-grid comparison.")
    offsets=sequence(params.get("offsets") or [{} for _ in frames],"Visit alignment",len(frames),len(frames))
    scale=frames[0].metadata.mm_per_pixel
    result=[]
    for frame, shift in zip(frames,offsets,strict=True):
        record=mapping(shift,"Visit alignment")
        dx=value_range(record.get("x",0),"Image position x",-1000,1000)
        dy=value_range(record.get("y",0),"Image position y",-1000,1000)
        if abs(frame.metadata.mm_per_pixel/scale-1)>.02:
            raise InputError("Compare captures with cloth pixel scales within two percent.")
        grid,valid=luminance_from_frame(frame) if raw_light else (evidence_plane(frame),frame.valid)
        if dx or dy or np.shape(grid)!=frames[0].shape:
            grid,weight=warp(grid,valid,np.array([[1,0,dx],[0,1,dy],[0,0,1]]),frames[0].shape)
            valid=np.isfinite(grid)
        result.append(Visit(frame.metadata.name,frame.metadata.illumination_lux,instant(frame.metadata.captured_at),grid,valid,(dx,dy)))
    return result


def surface_condition_series(frames, params):
    series=_observed(frames,params,3)
    polygon,area=read_polygon(params.get("points"),frames[0].shape)
    threshold=value_range(params.get("loss_threshold",.02),"Opening-cue threshold",-.95,.95)
    align=sorted(series,key=lambda state:(state.time,state.label))
    stack=np.stack([item.valid & area for item in align])
    demonstrated=np.stack([(item.plane>=threshold)&item.valid&area for item in align])
    count=stack.sum(axis=0)
    wet=demonstrated.sum(axis=0)
    agree=np.divide(wet,count,out=np.zeros_like(wet,dtype=float),where=count>0)
    enough=(count>=2) & area
    absent=area & ~np.all(stack,axis=0)
    some_wet=enough & (wet>0) & (wet<count)
    scale=frames[0].metadata.mm_per_pixel
    picked=[]
    for item, support, water in zip(align,stack,demonstrated,strict=True):
        picked.append({
            "capture":item.label,"capture_time":item.time.isoformat(),"illumination_lux":item.lux,
            "measured_pixels":int(support.sum()),"loss_like_pixels":int(water.sum()),
            "observed_loss_mm2":rounded(area_mm2(water.sum(),scale),5),
            "loss_fraction_of_covered":share(water.sum(),support.sum()),"view_offset":list(item.shift),
        })
    return {
        "title":"Recorded surface condition",
        "annotation":polygon.tolist(),
        "statistics":{
            "visits":len(align),"exposure_transitions":int(some_wet.sum()),"repeated_support_pixels":int(enough.sum()),
            "not_measured_on_all_visits":int(absent.sum()),
        },
        "visits":picked,
        "legend":"Each original photograph independently records the visible opening cue, with missing support counted separately.",
    }, {"main":np.where(enough,agree,np.nan),"support":enough,"uncertain":absent,"loss":some_wet,"repeated_measurements":count}


def paired_exposure(frames,params):
    checked=_observed(frames,params,2)
    if len(checked)!=2:
        raise InputError("Select a first and second image for this check.")
    one,two=checked
    outline,selection=read_polygon(params.get("points"),frames[0].shape)
    cutoff=value_range(params.get("loss_threshold",.02),"Opening-cue threshold",-.95,.95)
    clearance=value_range(params.get("threshold_margin",.012),"Cue ambiguity",0,.3)
    scope=selection & one.valid & two.valid
    certain=scope & (np.abs(one.plane-cutoff)>=clearance) & (np.abs(two.plane-cutoff)>=clearance)
    first=one.plane>=cutoff
    second=two.plane>=cutoff
    wetted=certain & second & ~first
    exposed=certain & first & ~second
    ambiguous=scope & ~certain
    disappeared=np.count_nonzero(selection & one.valid & ~two.valid)
    gained=np.count_nonzero(selection & two.valid & ~one.valid)
    scale=frames[0].metadata.mm_per_pixel
    return {
        "title":"Paired opening changes","annotation":outline.tolist(),
        "statistics":{
            "strong_paired_evidence":int(certain.sum()),"common_measurements":int(scope.sum()),
            "new_loss_cue_mm2":rounded(area_mm2(wetted.sum(),scale),6),"openings_no_longer_seen_mm2":rounded(area_mm2(exposed.sum(),scale),6),
            "first_only":int(disappeared),"second_only":int(gained),"ambiguous":int(ambiguous.sum()),
        },
        "comparison":[{"capture":s.label,"time":s.time.isoformat(),"recorded_illumination_lux":s.lux} for s in checked],
        "legend":"Either side of the cutoff requires a measured position in both original photographs.",
    }, {"main":np.where(scope,two.plane-one.plane,np.nan),"support":scope,"loss":wetted,"weave":exposed,"uncertain":ambiguous}


def illuminance_consistency(frames, params):
    checked=_observed(frames,params,3,raw_light=True)
    valid_records=[item for item in checked if item.lux is not None]
    if len(valid_records)<3:
        raise InputError("Record the actual capture illuminance for at least three distinct cloth visits.")
    levels=sorted(valid_records,key=lambda item:item.lux)
    if len({item.lux for item in levels})<3:
        raise InputError("Use three or more different measured illuminance levels for this comparison.")
    polygon,area=read_polygon(params.get("points"),frames[0].shape)
    cutoff=value_range(params.get("minimum_change",.018),"Measured cover-cue difference",0,.65)
    agreeing=np.zeros(area.shape,dtype=np.int16)
    conflicting=np.zeros_like(agreeing)
    totals=np.zeros_like(agreeing)
    rows=[]
    for low,high in pairwise(levels):
        if low.lux==high.lux:
            continue
        common=area & low.valid & high.valid
        difference=high.plane-low.plane
        up=common & (difference>=cutoff)
        down=common & (difference<=-cutoff)
        agreeing+=up
        conflicting+=down
        totals+=common
        rows.append({"lower":low.label,"higher":high.label,"illumination_difference_lx":rounded(high.lux-low.lux,4),
                     "common_pixels":int(common.sum()),"expected_cue":int(up.sum()),"opposing_cue":int(down.sum())})
    measured=totals>=2
    span=np.divide(agreeing-conflicting,totals,dtype=float,out=np.full(area.shape,np.nan),where=measured)
    contradiction=measured&(conflicting>agreeing)
    return {
        "title":"Illuminance response check","annotation":polygon.tolist(),
        "statistics":{"recorded_levels":len({item.lux for item in levels}),"repeated_pixels":int(measured.sum()),
                      "opposing_trend_pixels":int(contradiction.sum())},
        "comparisons":rows, "legend":"Original image brightness is compared with recorded illuminance only where both photos have measured evidence.",
    }, {"main":span,"support":measured,"uncertain":contradiction,"brighter_response":agreeing,"common_intervals":totals}


def pair_exposure_operation(first,second,params):
    return paired_exposure([first,second],params)
