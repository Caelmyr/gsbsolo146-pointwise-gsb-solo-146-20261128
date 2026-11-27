"""Generate original synthetic inspection plates of a woven sampler."""

from datetime import datetime, timedelta, timezone

import numpy as np
from scipy.ndimage import gaussian_filter, shift

from .frame import Frame, Scene

TRAINING_SOURCE = "selvedge-synthetic-check-s07-v1"
TRAINING_LABEL = "Sampler S-07 · Synthetic examination plates"
CAPTURES = (
    ("S-07 A · Diffuse light", 0, 420, (0, 0)),
    ("S-07 B · Raking light", 11, 365, (2, -1)),
    ("S-07 C · Cross-polarised", 26, 390, (-2, 1)),
    ("S-07 D · After dry surface cleaning", 44, 420, (0, 0)),
    ("S-07 E · Detail with support loss", 62, 405, (3, 0)),
)


def _field(x, y, cx, cy, wx, wy):
    return np.exp(-((x-cx)/wx)**2-((y-cy)/wy)**2)


def _weave(x, y, rng):
    column=(np.floor(x/5.8)).astype(int)
    row=(np.floor(y/5.2)).astype(int)
    warp = np.exp(-((x/5.8 - column - .53)/.27)**2)
    weft = np.exp(-((y/5.2 - row - .48)/.24)**2)
    upper=(column+row)%2==0
    nap=np.sin(.93*y+.32*x) * warp * 2.0 + np.cos(.87*x-.35*y) * weft * 2.7
    texture=np.where(upper,22*warp+6*weft,7*warp+19*weft)+nap
    texture += gaussian_filter(rng.normal(0,2.8,x.shape),0.48)
    pigment=np.zeros((*x.shape,3))
    pigment[...] = [158,135,103]
    teal = (x>54)&(x<377)&((y%49<5)|(y%49>46))
    umber=(x>48)&(x<381)&(y%49>=8)&(y%49<=10)
    brocade=(np.abs(np.mod(x+1.6*y,65)-32)<5)&(y>68)&(y<245)
    pigment[teal]=[70,111,106]
    pigment[umber]=[133,80,60]
    pigment[brocade]=[122,108,84]
    pigment += texture[...,None]*[1.0,.85,.63]
    return pigment


def _objects(shape, rng, index):
    y,x=np.indices(shape,dtype=float)
    cloth=_weave(x,y,rng)
    cloth+=(-13*_field(x,y,320,205,67,49) + 8*_field(x,y,64,106,49,82))[...,None]
    stain = _field(x,y,124,212,35,19)*(1 if index<3 else .5)
    cloth+=stain[...,None]*[-29,-20,-13]
    mask=(x>30+y*.022)&(x<405+y*.017)&(y>32+np.sin(x*.035)*1.6)&(y<295+np.sin(x*.035)*4)
    backdrop=np.stack([40+0.009*x,43+0.009*x,48+0.011*x],axis=-1)
    image=np.where(mask[...,None],cloth,backdrop)

    seam=234 + 1.7*np.sin(y*.073) + (y>167)*2.2
    severed=(y>=81)&(y<=253)&(np.abs(x-seam) < (1.6+4.3*_field(x,y,238,190,21,50)))
    ragged=((x-seam)>0)&((x-seam)<15)&(y>=98)&(y<=254)
    damage=_field(x,y,247,169,16,53)*ragged
    weave_edge=np.clip(1-0.12*damage,0,1)
    image=np.where(severed[...,None],backdrop,image*weave_edge[...,None])
    for idx,center in enumerate(range(95,248,12)):
        for offset in (-10.6,12.2):
            u=235+offset+(idx%3-1)*1.1
            mark=_field(x,y,u,center,1.75,1.45)
            image=np.where((mark>.18)[...,None],image*(1-.81*mark[...,None]),image)
    faded = _field(x,y,242,167,1.0,49)
    image += faded[...,None]*[18,12,1]

    neutral=(x>=46)&(x<=97)&(y>=9)&(y<=27)
    values=np.where(x<71+.34*(y-18),64,215).astype(float)
    image=np.where(neutral[...,None],np.repeat(values[...,None],3,axis=-1),image)
    ruler=(x>=101)&(x<=187)&(y>=15)&(y<=25)
    rungs=(((x-101)%9)<1.7)&ruler
    image[ruler]=[198,194,182]
    image[rungs]=[70,59,51]

    if index==1:
        image += (11*np.sin(y*.10)*np.exp(-((x-225)/160)**2))[...,None]
    if index==2:
        image = .975*image+np.array([2.5,2,4])
    if index==4:
        image = gaussian_filter(image,(.6,.6,0))
    return np.rint(np.clip(image,0,255)).astype(np.uint8)


def survey_frames():
    width,height = 432,318
    begin=datetime(2026,10,13,9,0,tzinfo=timezone.utc)
    y,x=np.indices((height,width),dtype=float)
    figures=[]
    for index, (name,offset_minutes,lux,offset) in enumerate(CAPTURES):
        rng=np.random.default_rng(70137)
        rgb=_objects((height,width),rng,index)
        dx,dy=offset
        if dx or dy:
            rgb=shift(rgb,(dy,dx,0),order=0,mode="constant",cval=0)
        valid=(x>=max(0,dx))&(x<width+min(0,dx))&(y>=max(0,dy))&(y<height+min(0,dy))
        if index in (1,4):
            missing=((x-(176 if index==1 else 247))/22)**2 + ((y-185)/26)**2<1
            valid &= ~missing
        reading=Scene.read({
            "name":name,"captured_at":(begin+timedelta(minutes=offset_minutes)).isoformat(),
            "instrument":"Synthetic compact inspection camera",
            "orientation":"warp-vertical","sky":"raking" if index==1 else "diffuse",
            "illumination_lux":lux,"mm_per_pixel":.22,
            "notes":"Synthetic woven sampler. The independent coverage mask describes detector support."
        },synthetic=True)
        figures.append(Frame(rgb,valid,reading))
    return figures
