"""Inspect dye in original textile photographs and compare real reference swatches."""

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import distance_transform_edt, label

from .colour import centre_spread, local_average, rgb_lab
from .cover import area_mm2, share, summaries
from .spatial import distance_to_invalid, read_polygon
from .values import InputError, rounded, value_range


@dataclass(frozen=True)
class Pigment:
    angle: np.ndarray
    chroma: np.ndarray
    lightness: np.ndarray
    supported: np.ndarray


def dye_plane(frame):
    lab=rgb_lab(frame.rgb)
    angle=np.degrees(np.arctan2(lab[...,2],lab[...,1]))%360
    chroma=np.hypot(lab[...,1],lab[...,2])
    return Pigment(angle,chroma,lab[...,0],frame.valid)


def circular_separation(first, second):
    return np.abs((first-second+180)%360-180)


def _target_dye(frame, params):
    evidence=dye_plane(frame)
    target=value_range(params.get("dye_hue_degrees",174),"Dye reference hue (°)",0,360)
    width=value_range(params.get("hue_half_width_degrees",23),"Dye hue range (°)",1,179)
    chroma=value_range(params.get("minimum_chroma",9),"Minimum colour strength",.5,80)
    min_light=value_range(params.get("minimum_lightness",12),"Minimum L* for reading dye",1,95)
    valid=evidence.supported & (evidence.lightness>=min_light)
    in_range=valid & (evidence.chroma>=chroma) & (circular_separation(evidence.angle,target)<=width)
    return evidence,valid,in_range


def dye_density(frame,params):
    polygon,query=read_polygon(params.get("points"),frame.shape)
    evidence,valid,selected=_target_dye(frame,params)
    radius=value_range(params.get("density_radius",5),"Dye continuity window (px)",1,35)
    limit=value_range(params.get("minimum_density",.42),"Minimum supported dye fraction",.02,1)
    pixels=valid & query
    dyed=pixels & selected
    amount,present=local_average(dyed.astype(float),pixels,radius,.72)
    identified=pixels & present
    dense=identified & (amount>=limit)
    areas,count=label(dense)
    scale=frame.metadata.mm_per_pixel
    rows=summaries(areas,amount,scale,minimum=5)
    return {
        "title":"Dyed fibre density","annotation":polygon.tolist(),
        "statistics":{
            "dye_colour_pixels":int(dyed.sum()),"measured_local_pixels":int(identified.sum()),
            "dense_dye_regions":int(count),"dense_dye_mm2":rounded(area_mm2(dense.sum(),scale),6),
            "fraction_of_measured":share(dyed.sum(),pixels.sum()),"no_colour_evidence_pixels":int((query&~valid).sum()),
        },
        "patches":rows,
        "legend":"Dense areas combine neighbouring original pixels within the selected Lab hue band.",
    },{"main":np.where(identified,amount,np.nan),"support":identified,"dye":dense,"source_dye":dyed}


def dye_border(frame,params):
    polygon,area=read_polygon(params.get("points"),frame.shape)
    evidence,valid,selected=_target_dye(frame,params)
    inner=value_range(params.get("inner_width_mm",.33),"Required dyed interior (mm)",0,15)
    outer=value_range(params.get("outer_width_mm",.66),"Outer comparison width (mm)",.03,20)
    observed=valid & area
    marked=observed & selected
    spacing=frame.metadata.mm_per_pixel
    inside=distance_to_invalid(marked,spacing)
    interior=marked & (inside>=inner)
    if not interior.any():
        border=np.zeros_like(interior)
    else:
        outside=distance_transform_edt(~interior,sampling=spacing)
        border=observed & ~interior & (outside<=outer)
    core=evidence.chroma[interior]
    collar=evidence.chroma[border]
    return {
        "title":"Dye boundary reserve","annotation":polygon.tolist(),
        "statistics":{
            "measured_dyed_core_pixels":int(interior.sum()),"measured_boundary_pixels":int(border.sum()),
            "chroma_in_core":rounded(np.median(core),5) if len(core) else None,
            "chroma_near_edge":rounded(np.median(collar),5) if len(collar) else None,
            "edge_dye_colour_fraction":share((border&marked).sum(),border.sum()),
            "missing_or_too_dark_pixels":int((area&~valid).sum()),
        },
        "legend":"This border uses physical distance around the observed dye core and separates a measured colour from absent evidence.",
    },{"main":np.where(observed,inside,np.nan),"support":observed,"dye":interior,"edge":border}


def match_dye_patch(frame,params):
    primary,area=read_polygon(params.get("points"),frame.shape)
    reference,ref_area=read_polygon(params.get("reference"),frame.shape)
    minimum=value_range(params.get("minimum_lightness",12),"Minimum L* for comparing colour",1,95)
    limit=value_range(params.get("pigment_margin",3.0),"Allowed swatch colour deviation",.2,30)
    light_limit=value_range(params.get("lightness_span",14),"Maximum swatch L* deviation",1,65)
    colour=rgb_lab(frame.rgb)
    adequate=frame.valid & (colour[...,0]>=minimum)
    actual=ref_area & adequate
    if int(actual.sum())<8:
        raise InputError("Draw a dye reference containing at least eight measured textile pixels.")
    reference_lab, dispersion=centre_spread(colour[actual])
    reference_scale=np.maximum(dispersion[1:],2)
    distances=np.linalg.norm((colour[...,1:]-reference_lab[1:])/reference_scale,axis=-1)
    luma_difference=np.abs(colour[...,0]-reference_lab[0])
    selected=adequate & area
    same=selected & (distances<=limit)
    support_match=same & (luma_difference<=light_limit)
    shade_shift=same & (luma_difference>light_limit)
    return {
        "title":"Dye reference match","annotation":primary.tolist(),"reference_outline":reference.tolist(),
        "statistics":{
            "reference_measured_pixels":int(actual.sum()),"comparison_measured_pixels":int(selected.sum()),
            "matches_under_comparable_light":int(support_match.sum()),
            "same_chroma_but_lightness_differs":int(shade_shift.sum()),
            "chroma_matches_of_measured":share(same.sum(),selected.sum()),
        },
        "reference":[{"cue":label,"value":rounded(value,4),"spread":rounded(range_,4)}
                     for label,value,range_ in zip(("Lightness","Green/red","Blue/yellow"),reference_lab,dispersion,strict=True)],
        "legend":"Chromatic similarity and lightness comparability are reported separately against the original dye swatch.",
    },{"main":np.where(selected,distances,np.nan),"support":selected,"dye":support_match,"shade":shade_shift,"selection":actual}
