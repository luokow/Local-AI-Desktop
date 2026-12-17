"""Private data root and real WinUI controls. Check review points, seek, isolation and cache reuse."""
import argparse
import json
import shutil
import time
from pathlib import Path

import run
from video_clip_edit import paper
from video_film_fixture import fixture,configure,events,paths
from video_versions_real import state
from video_studio import play,sha
from footer_actions import wait_until
from window_layout import normal_close


def exercise(args):
    args.out.mkdir(parents=True,exist_ok=False)
    report={}
    with fixture(args) as root:
        store,rt=paths(root)
        cache=store.parent/'video-reviews'
        c=run.Client(args.exe,root,False)
        def setup(home):
            paper(home,args.clips,args.comfy)
            configure(home)
            if args.english:
                (store.parent/'ui-language.txt').write_text('en-US',encoding='utf8')
                run.put(store.parent/'appearance.json',dict(PaletteId='orbit',ArtworkId='orbit'))
            data=run.get(store)
            one,two=data['sessions'][0]['versions']
            one.update(outputPath=str(args.damaged),outputSha256=sha(args.damaged))
            one['request']['origin']['editor']['text']='人物走过树后，双手拿着书，听得到脚步声'
            two.update(outputPath=str(args.people),outputSha256=sha(args.people))
            two['request']['origin']['editor']['text']='两位成年人在书店，正脸和双手可见，翻开书。'
            data['sessions'][0]['lastOutputPath']=one['outputPath']
            run.put(store,data)
        def current():
            doc=run.get(store)
            return next(s for s in doc['sessions'] if s['id']==doc['activeId'])
        def review(label):
            wait_until(c,lambda:'ReviewVideoButton' in c.req('rects')['bounds'],seconds=10)
            c.click('ReviewVideoButton')
            wait_until(c,lambda:c.req('video-review')['open'],seconds=20)
            point=c.req('video-review')
            point['summary']=state(c,'VideoReviewSummary')
            report[label]=point
            print(label,point['summary'],[x['name'] for x in point['points']],flush=True)
            if label!='restart':
                c.req('capture-dialog')
                shutil.copyfile(root/'frame.png',args.out/(label+'.png'))
            return point
        try:
            c.start(configure=setup)
            c.resize(820 if args.english else 1180,760 if args.english else 880)
            if 'VideoPromptInput' not in c.req('rects')['bounds']:c.click('VideoModeItem')
            report['open']=play(c)
            s=current()
            draft=state(c,'VideoPromptInput')
            c.shot(args.out/'toolbar.png')
            one,two=s['versions']
            assert s['selectedVersionId']==one['id']
            report['clipDetail']=state(c,'VideoResultDetailText')
            assert '4 ' in report['clipDetail'],report['clipDetail']
            damaged=review('damaged')
            names=[x['name'].lower() for x in damaged['points']]
            assert '96' in damaged['summary']
            for word in (['quiet','flash','black','little change','finger','occlusion'] if args.english
                        else ['无声','闪帧','全黑','明显变化','手指','遮挡']):
                assert any(word in n for n in names),(word,names)
            stop=next(x for x in damaged['points'] if ('black' if args.english else '全黑') in x['name'].lower())
            c.req('click',stop['id'])
            wait_until(c,lambda:not c.req('video-review')['open'])
            time.sleep(.55)
            item=report['seek']=c.req('video-position','VideoPreview')
            assert abs(item['seconds']-1)<.08 and item['state']=='Paused',item
            c.select('VideoVersionPicker',two['id'])
            wait_until(c,lambda:current()['selectedVersionId']==two['id'])
            report['second']=play(c)
            report['secondDetail']=state(c,'VideoResultDetailText')
            assert '5.167 ' in report['secondDetail'],report['secondDetail']
            second=review('people')
            assert '96 ' not in second['summary'] and second['summary']!=damaged['summary']
            assert not any('全黑' in p['name'] or 'black' in p['name'].lower() for p in second['points'])
            c.req('dialog-choice','cancel')
            assert draft==state(c,'VideoPromptInput')
            normal_close(c)
            stored={x.name:(sha(x),x.stat().st_mtime_ns) for x in cache.glob('*.json')}
            assert len(stored)==2,stored
            c=run.Client(args.exe,root,False)
            c.start(configure=configure,preserve_settings=True)
            if 'VideoPromptInput' not in c.req('rects')['bounds']:c.click('VideoModeItem')
            report['restored']=play(c)
            assert review('restart')['points']==second['points']
            c.req('dialog-choice','cancel')
            original=s['versions']
            now=current()['versions']
            if original!=now:
                run.put(args.out/'serialized.json',dict(before=original,after=now))
                raise AssertionError('Review changed version data')
            assert not rt.exists() and not events(root),events(root)
            assert len(original)==len(now)==2
            for old,new in zip(original,now):
                assert old['id']==new['id'] and old['outputPath']==new['outputPath']
                assert old['outputSha256']==new['outputSha256']==sha(old['outputPath'])
                assert old['request']['origin']['editor']==new['request']['origin']['editor']
                assert old['request']['prompt']==new['request']['prompt']
                assert old['request']['settings']==new['request']['settings']
            assert current()['selectedVersionId']==two['id']
            assert {x.name:(sha(x),x.stat().st_mtime_ns) for x in cache.glob('*.json')}==stored
            normal_close(c)
            report.update(status='pass',submissions=events(root),unchangedCache=stored)
        except Exception:
            if c.process:
                try:c.shot(args.out/'error.png')
                except Exception:pass
            raise
        finally:
            run.put(args.out/'receipt.json',report)
            if cache.exists():
                for path in cache.glob('*.json'):
                    assert not run.get(path).get('Samples')
                    shutil.copyfile(path,args.out/path.name)
            c.stop()


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for opt in ('exe','out','video','clips','comfy','people','damaged'):p.add_argument('--'+opt,type=Path,required=True)
    p.add_argument('--english',action='store_true')
    exercise(p.parse_args())
