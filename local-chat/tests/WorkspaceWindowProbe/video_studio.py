"""Exercise the one-box editing path in a private WinUI data root. No model or sound output."""
import argparse
import hashlib
import json
import shutil
import tempfile
import time
from pathlib import Path

import run
from video_clip_edit import paper
from video_versions_real import state
from window_layout import normal_close
from footer_actions import wait_until
from video_film_fixture import fixture,configure,events,paths,read


def sha(file):
    return hashlib.sha256(Path(file).read_bytes()).hexdigest()


def play(c):
    wait_until(c,lambda:'VideoPreview' in c.req('rects')['bounds'],seconds=15)
    for _ in range(12):
        item=c.req('playback','VideoPreview')
        assert item.get('muted')
        if item.get('advanced') and item['naturalVideoWidth']>0:return item
        time.sleep(.1)
    raise AssertionError(item)


def verify(args):
    args.out.mkdir(parents=True,exist_ok=False)
    with fixture(args) as root:
        c=run.Client(args.exe,root,False)
        store,rt=paths(root)
        history=store.parent/'video-runs.json'
        def setup(home):
            paper(home,args.clips,args.comfy)
            configure(home)
            if args.english:
                (store.parent/'ui-language.txt').write_text('en-US',encoding='utf8')
                run.put(store.parent/'appearance.json',dict(PaletteId='orbit',ArtworkId='orbit'))
                # Clean joins the selected first clip. The next join uses the
                # original clips again, leaving the new preview out of its input.
                key=dict(workflow='0'*64,topic='test',mode=0,width=512,height=288,seconds=5,steps=10)
                run.put(history,[dict(id=hashlib.sha256(v['id'].encode()).hexdigest(),key=key,
                    elapsed=1,result='ok',selection='revised') for v in run.get(store)['sessions'][0]['versions']])
            if args.audio:
                doc=run.get(store)
                doc['sessions'][0].update(conditioningMode='single_reference_image',referenceAudioPaths=[str(args.audio)],
                    automaticMedia=False,referenceImagePaths=[],referenceVideoPaths=[])
                run.put(store,doc)
        def current():
            doc=read(store)
            return next((s for s in doc.get('sessions',[]) if s['id']==doc['activeId']),{})
        results={}
        try:
            c.start(configure=setup)
            c.resize(824 if args.english else 1170,810)
            if 'VideoPromptInput' not in c.req('rects')['bounds']:c.click('VideoModeItem')
            results['open']=play(c)
            c.edit_video_draft()
            note=current()['draftPrompt']
            before=[sha(v['outputPath']) for v in current()['versions']]
            for name,text in ([('clean','Join versions 2 and 1'),
                              ('join','Join versions 2 and 1, add captions "The water is calm."'),
                              ('voice','Add voiceover "Listen to the water.", add subtitles'),
                              ('retold','Add voiceover "A little boat sails away."')]
                       if args.english else [('join','把第一版和第二版拼在一起'),
                       ('voice','加旁白和字幕「风停了。小船慢慢靠岸。」'+('，加入背景音乐，配乐音量20%' if args.audio else '')+'，原声音量20%'),
                       ('motion','画面降噪，补帧到48帧'),('upscale','超分两倍')]):
                count=len(current()['versions'])
                c.set_value('VideoPromptInput',text)
                time.sleep(.43)  # debounce for the plan and draft write
                plan=c.req('video-plan')
                print(name,plan['primary'],plan['preview'],flush=True)
                result=results[name]=dict(plan=plan)
                assert plan['primary'] in ('Save copy','另存新版') and not plan.get('warning'),plan
                c.click('StartVideoButton')
                try:
                    wait_until(c, lambda:len(current().get('versions',[]))==count+1,seconds=150 if name=='upscale' else 28)
                except AssertionError:
                    raise AssertionError(c.req('value','VideoJobStatus'))
                result['playback']=play(c)
                s=current()
                v=s['versions'][-1]
                assert v['id']==s['selectedVersionId'] and v.get('edit') and not v.get('request')
                assert v['edit'].get('film') and len(v['edit']['film']['scenes'])==2
                assert v['edit']['hasAudio'] and abs(v['edit']['durationSeconds']-sum(i['seconds'] for i in v['edit']['film']['scenes']))<.05
                assert v['outputSha256']==sha(v['outputPath']) and s['draftPrompt']==note,(note,s.get('draftPrompt'))
                assert state(c,'VideoPromptInput')==note
                assert not rt.exists() and not events(root),events(root)
                assert [sha(ver['outputPath']) for ver in s['versions'][:2]]==before
                if args.english and name in ('clean','join','voice'):
                    choices={row['id']:row.get('selection') for row in run.get(history)}
                    marks=[choices[hashlib.sha256(ver['id'].encode()).hexdigest()] for ver in s['versions'][:2]]
                    # Editing the current joined film itself still uses its shots.
                    assert marks==['used','used' if name=='voice' else 'revised'],(name,marks)
                    result['originalSelections']=marks
                shutil.copyfile(v['outputPath'],args.out/(name+'.mp4'))
                result['clip']=v
                run.put(args.out/'receipt.json',results)
                if name in ('voice','retold'):
                    c.shot(args.out/(name+'.png'))
                    film=v['edit']['film']
                    layers=[film['finish']]+film.get('subsequent',[])
                    assert sum(bool(x.get('captions') or x.get('autoCaptions')) for x in layers)==1,layers
                    if args.english:
                        assert 'The water is calm.' not in str(layers)
                        assert 'Captions' in plan['preview'] and 'Replace' in plan['preview'],plan['preview']
                        assert sha(results['join']['clip']['outputPath'])==results['join']['clip']['outputSha256']
                        if name=='retold':
                            assert 'Listen to the water.' not in str(layers) and 'A little boat sails away.' in str(layers)
                            assert sha(results['voice']['clip']['outputPath'])==results['voice']['clip']['outputSha256']
                            assert sha(args.out/'voice.mp4')!=sha(args.out/'retold.mp4')
                        else:assert 'Listen to the water.' in str(layers)
            assert not list((store.parent/'video-clips').glob('voice-*.wav'))
            assert not list((store.parent/'video-clips').glob('film-pass-*.mp4'))
            normal_close(c)
            results.update(status='pass',submissions=events(root))
        except Exception:
            if c.process:
                try:c.shot(args.out/'error.png')
                except Exception:pass
            raise
        finally:
            run.put(args.out/'receipt.json',results)
            c.stop()


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for key in ['exe','comfy','clips','out','video']:p.add_argument('--'+key,type=Path,required=True)
    p.add_argument('--audio',type=Path)
    p.add_argument('--english',action='store_true')
    verify(p.parse_args())
