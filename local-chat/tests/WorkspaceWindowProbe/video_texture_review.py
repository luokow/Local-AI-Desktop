"""Replay an unstable shot and matched controls. Only the caller supplies real clip paths."""
import argparse
from fractions import Fraction
from pathlib import Path
import json
import runpy

import av
import numpy as np


def make(path, kind, fps=24):
    rng = np.random.default_rng(13031)
    height, width = (352, 192) if kind=="portrait" else (192,352)
    y, x = np.mgrid[:height, :width]
    base = 95 + (28*np.cos((x/23)**1.3) + 16*np.sin(y/9))
    base = base + rng.normal(0, 3.5, size=base.shape)
    with av.open(str(path), "w") as output:
        v = output.add_stream('libx264',rate=fps,options={'crf':'13','preset':'veryfast'})
        v.width,v.height,v.pix_fmt=width,height,'yuv420p'
        for i in range(4*fps):
            t=i/fps
            # A real pan moves existing detail. It must not look like newly invented detail.
            image = np.roll(base,i,axis=1) if kind=='pan' and t>=1 else base.copy()
            if kind in ('portrait','burst','brief','through-cut','whole') and (
                kind=='whole' or 1.35<=t<(1.62 if kind=='brief' else 2.27 if kind=='through-cut' else 3.1)):
                image += rng.normal(0, 5.5, size=image.shape)
            centre = int(width*.24+width*.48*t/4)
            image[height//2-13:height//2+13,centre-16:centre+16]=182
            if kind=='subtitles' and i%2:
                image[round(.8*height):] = rng.uniform(0,255,size=image[round(.8*height):].shape)
            f=av.VideoFrame.from_ndarray(np.clip(image,0,255).astype(np.uint8),format='gray')
            f.pts, f.time_base=i,Fraction(1,fps)
            output.mux(v.encode(f))
        output.mux(v.encode())


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--worker',type=Path,required=True)
    parser.add_argument('--problem',type=Path,nargs='+',default=[])
    parser.add_argument('--control',type=Path,nargs='+',default=[])
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    review=runpy.run_path(str(args.worker))['review']
    reports={}
    failures=[]

    def check(name, path, expected, cuts=()):
        r=review(str(path.resolve()),dict(expectMotion=True,cuts=list(cuts)))
        reports[name]=dict(file=str(path),review=r)
        points=[q for q in r['issues'] if q['code']=='unstable-detail']
        print(name, 'at', [p['seconds'] for p in points],flush=True)
        if expected is None:
            if points:failures.append((name,'unexpected',points))
        elif len(points)!=1 or not (expected[0]<=points[0]['seconds']<expected[1]):
            failures.append((name,'expected one point',expected,points))
        assert len([q for q in r['issues'] if q['code']=='cut'])==len(cuts)

    for i,src in enumerate(args.problem):
        # No fixed video hashes or file names in the detector.
        check('reported-%d'%i,src,(7.3,9.98),[] if i==0 else [10,20])
    for i,src in enumerate(args.control):check('unchanged-%d'%i,src,None)
    for kind,rate in [('normal',24),('pan',24),('subtitles',24),('burst',24),('brief',24),('through-cut',24),
                      ('portrait',30),('burst',48),('burst',15),('whole',24)]:
        name=kind+'-'+str(rate)
        path=args.out/(name+'.mp4')
        make(path,kind,rate)
        check(name,path,(1.3,3.11) if kind in ('burst','portrait') else None,[1.8] if kind=='through-cut' else [])
    (args.out/'receipt.json').write_text(json.dumps(dict(status='fail' if failures else 'pass',
            problems=failures,checks=reports),ensure_ascii=False,indent=2),encoding='utf-8')
    assert not failures,failures


if __name__=='__main__':
    main()
