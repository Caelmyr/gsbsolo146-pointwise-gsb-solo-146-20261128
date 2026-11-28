"""Inspect dye in original textile photographs and compare real reference swatches."""

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import distance_transform_edt, label

from .colour import centre_spread, local_average, rgb_lab
from .cover import area_mm2, share, summaries
from .registration import fit_registration
from .spatial import apply_transform, distance_to_invalid, image_points, read_polygon, warp
from .values import InputError, integer, record_id, rounded, value_range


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


def _single_dye_patch(frame,params):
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
        "title":"Dye reference match","mode":"single photo","annotation":primary.tolist(),"reference_outline":reference.tolist(),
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


def _adopted_offsets(params):
    a_offset=value_range(params.get("calibrated_a_offset"),"Adopted a offset",-40,40)
    b_offset=value_range(params.get("calibrated_b_offset"),"Adopted b offset",-40,40)
    source=params.get("calibration_source")
    if source is not None:
        record_id(source,"calibration result")
    preference=params.get("swatch_preference")
    if preference is not None and preference not in ("backing","dye"):
        raise InputError("The recorded swatch preference is not readable.")
    return a_offset,b_offset,{
        "result_id":source,"a_offset":rounded(a_offset,4),"b_offset":rounded(b_offset,4),
        "swatch_preference":preference,
    }


def _patch_lab(lab,mask,x,y,radius):
    height,width=mask.shape
    col=integer(x,"Pixel column",0,width-1)
    row=integer(y,"Pixel row",0,height-1)
    reach=integer(radius,"Reading radius",0,30)
    rows=slice(max(0,row-reach),min(height,row+reach+1))
    cols=slice(max(0,col-reach),min(width,col+reach+1))
    rr,cc=np.ogrid[rows.start:rows.stop,cols.start:cols.stop]
    disk=(rr-row)**2+(cc-col)**2<=reach**2
    good=disk&mask[rows,cols]
    count=int(good.sum())
    if count==0:
        return None,0
    return np.median(lab[rows,cols][good],axis=0),count


def _marker(params,key,shape,label):
    value=params.get(key)
    if value is None:
        raise InputError(f"Mark {label}.")
    return image_points([value],shape,label,1,1)[0]


def matched_dye_change(first,second,params):
    polygon,area=read_polygon(params.get("points"),first.shape)
    dye_mark=_marker(params,"dye_reference",first.shape,"the original dyed colour on the first photo")
    backing_mark=_marker(params,"undyed_backing",first.shape,"the undyed backing on the first photo")
    matrix,_=fit_registration(first,second,params)
    minimum_move=value_range(params.get("minimum_toward_backing",2.0),"Least move towards backing (Δab)",.01,90)
    sideways_limit=value_range(params.get("allowed_sideways",1.0),"Allowed sideways move (Δab)",.01,90)
    required_cover=value_range(params.get("minimum_cover",.55),"Required paired coverage",.05,1)
    a_offset,b_offset,calibration=_adopted_offsets(params)
    radius=integer(params.get("reading_radius",2),"Reading radius (px)",0,30)

    before_lab=rgb_lab(first.rgb)
    second_lab=rgb_lab(second.rgb)
    reprojected=[]
    second_has=np.ones(first.shape,dtype=bool)
    for channel in range(3):
        converted,_=warp(second_lab[...,channel],second.valid,matrix,first.shape,.98)
        second_has&=np.isfinite(converted)
        reprojected.append(converted)
    after_lab=np.stack(reprojected,axis=-1)

    # Marks are drawn in the first-photo grid; map them into the second photo the same way the area planes are warped.
    backward=np.linalg.inv(matrix)
    second_marks=apply_transform(np.stack([dye_mark,backing_mark]),backward)
    first_dye,_=_patch_lab(before_lab,first.valid,dye_mark[0],dye_mark[1],radius)
    first_backing,_=_patch_lab(before_lab,first.valid,backing_mark[0],backing_mark[1],radius)
    second_dye,_=_patch_lab(second_lab,second.valid,second_marks[0][0],second_marks[0][1],radius)
    second_backing,_=_patch_lab(second_lab,second.valid,second_marks[1][0],second_marks[1][1],radius)
    if any(item is None for item in (first_dye,first_backing,second_dye,second_backing)):
        raise InputError("Both direction marks need a measured colour in each original photo.")
    direction=(first_backing[1:]-first_dye[1:])+(second_backing[1:]-second_dye[1:])
    length=float(np.hypot(*direction))
    if length<1e-6:
        raise InputError("The dye and backing marks show the same colour; the towards-backing direction is undefined.")
    unit=direction/length

    present=area&first.valid&second_has
    selected_count=int(area.sum())
    coverage=present.sum()/max(1,selected_count)
    corrected=after_lab.copy()
    corrected[...,1]-=a_offset
    corrected[...,2]-=b_offset
    delta=corrected-before_lab
    along=np.where(present,delta[...,1]*unit[0]+delta[...,2]*unit[1],np.nan)
    across=np.where(present,delta[...,1]*(-unit[1])+delta[...,2]*unit[0],np.nan)

    measured=bool(present.sum()>=4 and coverage>=required_cover)
    if measured:
        along_median=float(np.median(along[present]))
        across_median=float(np.median(across[present]))
        toward=bool(along_median>=minimum_move and abs(across_median)<=sideways_limit)
        toward_mask=present&(along>=minimum_move)&(np.abs(across)<=sideways_limit)
        other_colour=present&(along<=-minimum_move)&(np.abs(across)<=sideways_limit)
        off_axis=present&~toward_mask&~other_colour
    else:
        along_median=across_median=None
        toward=False
        toward_mask=np.zeros(first.shape,dtype=bool)
        other_colour=np.zeros(first.shape,dtype=bool)
        off_axis=np.zeros(first.shape,dtype=bool)

    missing_first=int((area&~first.valid).sum())
    missing_second=int((area&first.valid&~second_has).sum())
    if not measured:
        verdict=("No paired colour evidence: this position does not have an actual measured colour in both "
                 "original photos, so the calibrated a/b movement cannot be read.")
    elif toward:
        verdict=("Evidence towards the base cloth: the calibrated movement reaches the required distance along "
                 "the dye-to-backing direction and stays inside the sideways tolerance.")
    elif along_median<=-minimum_move:
        verdict=("The calibrated movement is away from the base cloth, along the opposite direction, so this is a "
                 "change towards another colour and not evidence towards the base cloth.")
    else:
        verdict=("No evidence towards the base cloth: the movement does not reach the required distance along "
                 "the dye-to-backing direction, or it strays past the sideways tolerance.")

    statistics={
        "paired_measured_pixels":int(present.sum()),"selected_pixels":selected_count,
        "paired_coverage":rounded(coverage,5),
        "required_toward_move":rounded(minimum_move,4),"allowed_sideways_move":rounded(sideways_limit,4),
        "mean_toward_move":rounded(along_median,4) if along_median is not None else None,
        "mean_sideways_move":rounded(across_median,4) if across_median is not None else None,
        "toward_backing_pixels":int(toward_mask.sum()),
        "opposite_direction_pixels":int(other_colour.sum()),
        "off_axis_pixels":int(off_axis.sum()),
        "unmeasured_first_pixels":missing_first,"unmeasured_second_pixels":missing_second,
        "adopted_a_offset":rounded(a_offset,4),"adopted_b_offset":rounded(b_offset,4),
    }
    return {
        "title":"Dye reference match","mode":"matched-photo direction","annotation":polygon.tolist(),
        "direction":{
            "dye_mark":dye_mark.tolist(),"backing_mark":backing_mark.tolist(),
            "unit_a":rounded(unit[0],5),"unit_b":rounded(unit[1],5),
            "backing_minus_dye_a":rounded(direction[0],4),"backing_minus_dye_b":rounded(direction[1],4),
        },
        "calibration":calibration,
        "statistics":statistics,
        "decision":{"usable":bool(measured and toward),"measured":bool(measured),"reason":verdict},
        "legend":("Movement is measured in the matched-photo a/b plane after the adopted offset. Only a component "
                  "along the dye-to-backing direction that clears the required distance, with a perpendicular "
                  "component inside the sideways tolerance, counts as evidence. A colour change in the opposite "
                  "direction and an unmeasured position are reported separately."),
    },{
        "main":np.where(present,along,np.nan),"support":present,"dye":toward_mask,
        "opposite":other_colour,"off_axis":off_axis,"selection":area,
        "missing_first":area&~first.valid,"missing_second":area&first.valid&~second_has,
    }


def match_dye_patch(frame,params):
    """One original photo keeps the single-photo dye swatch reference."""
    return _single_dye_patch(frame,params)
