"""Paired real-video review. The detector marks inspection points only. No model service or playback."""
import argparse,json,runpy,time
from pathlib import Path
from statistics import median


def check(args):
    args.out.mkdir(parents=True,exist_ok=False)
    api=runpy.run_path(str(args.worker))
    cases=[('cat-visible',args.cat/'take-01.mp4','cat',1), ('cat-exit',args.cat/'take-03.mp4','cat',1),
           ('duo',args.pairs/'duo-wide/video.mp4','person',2), ('duo-trial',args.pairs/'duo-wide-draft/video.mp4','person',2),
           ('dog',args.pairs/'dog/video.mp4','dog',1), ('dog-hidden',args.pairs/'dog-draft/video.mp4','dog',1),
           ('no-cat-control',args.control,'cat',1),('no-request',args.control,None,0)]
    results={}
    for case,path,subject,expected in cases:
        start=time.perf_counter()
        base=api['review'](str(path),{})
        at=time.perf_counter()
        row=api['review'](str(path),dict(subject=subject,expected=expected,detectorRoot=str(args.tools)))
        report=results[case]=dict(base=round(at-start,3),checked=round(time.perf_counter()-at,3),data=row)
        print(case,report['base'],report['checked'],row.get('subjectVisible'),row.get('subjectChecks'),
              [f"{i['code']}@{i['seconds']}" for i in row['issues']],flush=True)
    def save():
        (args.out/'receipt.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8')
    save()
    assert results['cat-visible']['data']['subjectVisible']>4
    assert not any(f['code']=='subject-gap' for f in results['cat-visible']['data']['issues']),"Do not flag brief low-light misses."
    source=dict(path=str(args.cat/'take-01.mp4'),seconds=10)
    box=api['choose_reference'](source,str(args.out/'cat.png'),dict(subject='cat',expected=1,detectorRoot=str(args.tools)))
    assert box.get('crop') and box['crop'][2]-box['crop'][0]<512,box
    from PIL import Image
    import av
    with av.open(source['path']) as clip:
        frame=next(f for i,f in enumerate(clip.decode(video=0)) if i==box['frameIndex'])
        assert Image.open(args.out/'cat.png').tobytes()==frame.to_image().crop(tuple(box['crop'])).tobytes()
    results['reference']=box
    assert any(f['code']=='subject-gap' and 1 < f['seconds'] <= 7 for f in results['cat-exit']['data']['issues'])
    assert results['duo']['data']['subjectVisible']>0
    assert results['dog']['data']['subjectVisible']>0
    assert results['no-cat-control']['data']['subjectVisible']==0
    assert results['no-request']['data'].get('subjectChecks',0)==0
    assert not [f for f in results['no-request']['data']['issues'] if f['code'].startswith('subject')]
    result=api['review'](str(args.control),dict(subject='cat',expected=1,detectorRoot=str(args.out/'missing')))
    assert result['frames']>0 and not result.get('subjectChecks')
    results['no-components']=result
    results['medianExtraSeconds']=median(v['checked']-v['base'] for v in list(results.values())[:7])
    results['status']='pass'
    save()


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for opt in ('worker','tools','out','cat','pairs','control'):p.add_argument('--'+opt,type=Path,required=True)
    check(p.parse_args())
