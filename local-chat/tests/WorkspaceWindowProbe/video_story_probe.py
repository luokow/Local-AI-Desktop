"""Actual UI plus a controlled loopback service. Interrupt, reopen, resume, retake, then edit a protected prefix."""
import argparse
import json
import shutil
import time
from pathlib import Path

import run
from footer_actions import wait_until
from offline_preservation import close_parameters, open_parameters
from video_film_fixture import configure, events, fixture, paths, read
from video_studio import play,sha
from video_versions_real import state
from window_layout import normal_close

EXAMPLE='做一个30秒的视频，小猫从家里出发，穿过街道，最后来到海边看日落。'
STORY='做一个15秒的视频，小猫从家里出发，穿过街道，最后来到海边看日落。'
EDIT='只重拍第二镜，让小猫慢慢穿过街道'
PREFIX='前三秒很好，保留不动，从第四秒开始让小猫转身，背景和衣服保持一致'


def verify(args):
    args.out.mkdir(parents=True,exist_ok=False)
    with fixture(args) as root:
        c=run.Client(args.exe,root,False)
        store,rt=paths(root)
        results={}
        def save():
            results['events']=events(root)
            run.put(args.out/'receipt.json',results)
        def current():
            doc=read(store)
            return next((s for s in doc.get('sessions',[]) if s['id']==doc['activeId']),{})
        def task_done():
            s=current()
            return not rt.exists() and not s.get('pendingFilm') and s.get('versions') and s['versions'][-1].get('edit')
        def plan(note):
            c.set_value('VideoPromptInput',note)
            wait_until(c,lambda:state(c,'VideoPromptInput')==note)
            time.sleep(.52)
            p=c.req('video-plan')
            print(note,p['primary'],p['preview'],flush=True)
            return p
        def finished(count,name):
            wait_until(c,lambda:task_done() and len(current().get('versions',[]))==count,seconds=65)
            info=play(c)
            s=current()
            end=s['versions'][-1]
            assert s['selectedVersionId']==end['id'] and end.get('edit',{}).get('film')
            assert s['draftPrompt']==STORY and state(c,'VideoPromptInput')==STORY,(s['draftPrompt'],state(c,'VideoPromptInput'))
            assert all(sha(v['outputPath'])==v['outputSha256'] for v in s['versions'])
            results[name]={'player':info,'session':s}
            shutil.copyfile(end['outputPath'],args.out/(name+'.mp4'))
            save()
            print(name,len(s['versions']),events(root),flush=True)
            return end['edit']['film']
        try:
            def setup(home):
                configure(home)
                if args.reference_workflow:
                    # The controlled service skips inference. Switch only the fake graph's declared loader.
                    profile=run.get(home/'runtime/video-model-profiles.json')['profiles'][0]
                    path=home/profile['WorkflowPath']
                    data=run.get(path)
                    loader=data['prompt']['1']['inputs']
                    assert '_fl2va_' in loader['unet_name']
                    loader['unet_name']=loader['unet_name'].replace('_fl2va_','_ref2va_')
                    run.put(path,data)
            c.start(configure=setup)
            c.resize(1180,850)
            if 'VideoPromptInput' not in c.req('rects')['bounds']:c.click('VideoModeItem')
            example=results['example']=plan(EXAMPLE)
            assert '30' in example['preview'] and '3 镜' in example['preview'] and '10' in example['preview']
            c.click('VideoShotPreviewButton')
            c.click('ExpandedShotDetailButton')
            full=results['expanded']=c.req('video-plan')
            assert '第 3 镜' in full['actual'] and '生成 3 镜'==full['expandedAction'],full
            c.shot(args.out/'plan.png')
            c.click('ExpandedEditorCloseButton')
            single=plan('做一个30秒的视频，一镜到底，海浪拍岸')
            assert '15' in single['preview'] and '生成视频'==single['primary']
            assert not rt.exists()
            proposal=results['proposal']=plan(STORY)
            assert proposal['primary']=='生成 3 镜',proposal
            (root/'reject2').touch()
            save()
            c.click('StartVideoButton')
            wait_until(c,lambda:current().get('lastError') and not rt.exists(),seconds=45)
            paused=results['paused']=current()
            save()
            print('paused',paused.get('lastError'),events(root),flush=True)
            assert len(paused['versions'])==1 and paused['versions'][0]['promptId']=='sent1'
            assert paused['pendingFilm']['filmIndex']==1 and paused['pendingFilm']['film']['scenes'][0]['clipId']==paused['versions'][0]['id']
            assert [e for e in events(root) if e.startswith('submit')]==['submit sent1','submit sent2']
            normal_close(c)
            c=run.Client(args.exe,root,False)
            c.start(configure=configure,preserve_settings=True)
            c.resize(1180,850)
            wait_until(c,lambda:'ResumeVideoButton' in c.req('rects')['bounds'],seconds=10)
            assert current()['draftPrompt']==STORY and not rt.exists()
            assert 'submit sent3' not in events(root)
            c.click('ResumeVideoButton')
            if args.reference_workflow:
                # The standard fixture just seeded its default frame model. This is a real
                # workflow change. Reject it, then restore the same reference model as before.
                wait_until(c,lambda:'工作流已更换' in (current().get('lastError') or '') and not rt.exists(),seconds=12)
                rejected=results['changedWorkflow']=current()
                assert rejected['versions']==paused['versions'] and rejected['pendingFilm']['filmIndex']==1
                assert [e for e in events(root) if e.startswith('submit')]==['submit sent1','submit sent2']
                save()
                normal_close(c)
                c=run.Client(args.exe,root,False)
                c.start(configure=setup,preserve_settings=True)
                c.resize(1180,850)
                wait_until(c,lambda:'ResumeVideoButton' in c.req('rects')['bounds'],seconds=12)
                assert not rt.exists() and current()['draftPrompt']==STORY
                c.click('ResumeVideoButton')
            film=finished(4,'assembled')
            assert [v['promptId'] for v in current()['versions'][:-1]]==['sent1','sent3','sent4']
            vs=current()['versions']
            assert [s['clipId'] for s in film['scenes']]==[v['id'] for v in vs[:3]]
            if args.reference_workflow:
                links=[v['request']['origin']['continuation'] for v in vs[1:3]]
                assert 0 < links[0]['frameIndex'] < 119 and links[0]==links[1],links
                assert all(v['request']['origin']['parentId']==vs[0]['id'] for v in vs[1:3])
                assert all(s['subjectReference'] for s in film['scenes'][1:])
                assert all('ref_images.ref_image_0' in run.get(root/(n+'.json'))['5']['inputs'] for n in ['sent3','sent4'])
            else:
                assert all(not v['request']['origin'].get('continuation') for v in vs[1:3])
                assert all(s['freshLocation'] and not s['subjectReference'] for s in film['scenes'][1:])
                assert all('ref_images.ref_image_0' not in run.get(root/(n+'.json'))['5']['inputs'] for n in ['sent3','sent4'])
                assert all('虎斑' in s['prompt'] for s in film['scenes'])
            assert all('first_frame' not in run.get(root/(n+'.json'))['5']['inputs'] for n in ['sent3','sent4'])
            assert len(set(v['request']['settings']['seed'] for v in vs[:3]))==1
            for name,expected,exclude in [('sent1','家里','看日落'),('sent3','街道','家里'),('sent4','日落','穿过街道')]:
                p=run.get(root/(name+'.json'))['5']['inputs']['prompt']
                assert expected in p and exclude not in p,(name,p)
                run.put(args.out/(name+'.json'),run.get(root/(name+'.json')))
            original=vs[-1]['edit']['film']['recipe']
            assert original['editor']['text']==STORY and original['automaticDuration']
            spare='这是独立草稿，沿用整片后还要找回。'
            plan(spare)
            c.click('ReuseVideoVersionButton')
            wait_until(c,lambda:state(c,'VideoPromptInput')==STORY)
            wait_until(c,lambda:c.req('video-plan')['primary']=='生成 3 镜')
            assert current()['selectedVersionId']==vs[-1]['id']
            wait_until(c,lambda:c.info('ReuseVideoVersionButton')['enabled'])
            c.click('ReuseVideoVersionButton')
            c.click_clip_action('RestoreVideoDraftButton')
            wait_until(c,lambda:state(c,'VideoPromptInput')==spare)
            c.click_clip_action('RestoreVideoDraftButton')
            wait_until(c,lambda:state(c,'VideoPromptInput')==STORY)
            # The visible prompt and the film ID stay the same when only a setting changes.
            seed=vs[0]['request']['settings']['seed']
            changed_seed=31415 if seed!=31415 else 31416
            open_parameters(c)
            c.set_value('VideoJobSeedSetting',str(changed_seed))
            close_parameters(c)
            wait_until(c,lambda:current().get('seed')==changed_seed)
            assert current()['draftPrompt']==STORY and current()['draftSourceId']==vs[-1]['id']
            c.click('ReuseVideoVersionButton')
            wait_until(c,lambda:current().get('seed')==seed)
            c.click_clip_action('RestoreVideoDraftButton')
            wait_until(c,lambda:current().get('seed')==changed_seed)
            c.click_clip_action('RestoreVideoDraftButton')
            wait_until(c,lambda:current().get('seed')==seed)
            assert current()['selectedVersionId']==vs[-1]['id'] and current()['draftPrompt']==STORY
            results['reusedSeed']={'original':seed,'restoredEdit':changed_seed}
            assert not rt.exists()
            plan(STORY)
            assert plan(EDIT)['primary']=='重拍一镜'
            c.click('StartVideoButton')
            film2=finished(6,'retake')
            old=[s['clipId'] for s in film['scenes']]
            new=[s['clipId'] for s in film2['scenes']]
            assert old[::2]==new[::2] and old[1]!=new[1] and new[1]==current()['versions'][4]['id']
            changed=run.get(root/'sent5.json')['5']['inputs']
            assert '慢慢穿过街道' in changed['prompt']
            assert ('ref_images.ref_image_0' in changed)==args.reference_workflow
            assert not ('first_frame' in changed or 'last_frame' in changed)
            # The generated suffix needs twelve seconds of frames. A five-second fake result must
            # be rejected by the real assembler, so return a full-length source for this request.
            shutil.copyfile(args.out/'retake.mp4',root/'source.mp4')
            assert plan(PREFIX)['primary']=='接拍合成'
            c.click('StartVideoButton')
            film3=finished(8,'prefix')
            assert [s['seconds'] for s in film3['scenes']]==[3,12]
            assert film3['scenes'][0]['clipId']==current()['versions'][5]['id']
            assert current()['versions'][6]['request']['origin']['continuation']['frameIndex']==71
            assert [e for e in events(root) if e.startswith('submit')]==['submit sent'+str(i) for i in range(1,7)]
            numbers=run.get(store.parent/'video-runs.json')
            assert len(numbers)==6 and sum(item['result']=='ok' for item in numbers)==5,numbers
            assert sum(item['result']=='failed' for item in numbers)==1
            assert any(item.get('selection')=='revised' for item in numbers)
            assert any(item.get('selection')=='used' for item in numbers)
            assert STORY not in json.dumps(numbers,ensure_ascii=False)
            results['observations']=numbers
            run.put(args.out/'runs.json',numbers)
            results['status']='pass'
            normal_close(c)
        except Exception:
            if c.process:
                try:
                    c.shot(args.out/'error.png')
                    results['label']=state(c,'VideoJobStatus')
                    print('status',results['label'],events(root),current().get('lastError'),flush=True)
                except Exception:pass
            raise
        finally:
            save()
            if store.exists():shutil.copyfile(store,args.out/'final.json')
            c.stop()


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for opt in ('exe','comfy','out','video'):p.add_argument('--'+opt,type=Path,required=True)
    p.add_argument('--reference-workflow',action='store_true')
    verify(p.parse_args())
