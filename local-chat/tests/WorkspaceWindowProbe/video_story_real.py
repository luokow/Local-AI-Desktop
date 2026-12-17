"""Real H3 end-to-end, never reuse or stop a pre-existing service. Private desktop only."""
import argparse, json, shutil, socket, subprocess, sys, time, urllib.request
from pathlib import Path

import run
from first_question import close_test_server
from footer_actions import wait_until
from video_real_e2e import configure_real_profile
from video_studio import play,sha
from video_story_probe import EXAMPLE
from video_film_fixture import paths,read
from window_layout import normal_close

LOCAL='http://127.0.0.1:8188/'


def free():
    with socket.socket() as s:return s.connect_ex(('127.0.0.1',8188))!=0


def get(endpoint):
    with urllib.request.urlopen(LOCAL+endpoint,timeout=10) as response:return json.load(response)


def test(args):
    previous=None
    baseline=None
    if args.retake_from:
        assert args.retake and not args.resume_run
        baseline=args.retake_from.resolve()
        assert baseline.parent==args.out.parent.resolve() and baseline!=args.out.resolve()
        original_run=read(baseline/'run.json')
        assert original_run['status']=='pass' and original_run['portFree'] and original_run['prompt']==args.prompt
        initial=read(baseline/'sessions.json')
        assert len(initial['sessions'])==1 and len(initial['sessions'][0]['versions'])==4
        initial_versions=initial['sessions'][0]['versions']
        assert len(original_run['shots'])==3
        for i,v in enumerate(initial_versions):
            assert sha(Path(v['outputPath']))==v['outputSha256']==sha(baseline/('take-%02d.mp4'%(i+1)))
    if args.resume_run:
        # This only reconnects this probe's own job. Never repurpose another user's service.
        prior=args.resume_run
        previous=read(prior/'run.json')
        assert previous['status']=='failed' and previous['ui']==sha(args.exe.with_name('QwenLocalChat.WinUI.dll'))
        assert previous['core']==sha(args.exe.with_name('QwenLocalChat.Core.dll')) and previous['prompt']==args.prompt
        prior_runtime=read(paths(prior/'private')[1])
        original=prior_runtime['running']['prompt_id']
        assert original and original in {e.get('prompt') for e in previous['events']}
        assert not free()
        q=get('queue')
        jobs=[i[1] for key in ('queue_running','queue_pending') for i in q[key]]
        assert jobs==[original] or (not jobs and original in get('history/'+original)),jobs
    else:assert free(), 'A service is already listening. Do not touch it.'
    assert shutil.disk_usage(args.out.parent).free>5*1024**3
    args.out.mkdir(parents=True,exist_ok=False)
    root=args.out/'private'
    root.mkdir()
    c=run.Client(args.exe,root,False)
    store,rt=paths(root)
    receipt=dict(start=time.time(),exe=str(args.exe),hash=sha(args.exe),core=sha(args.exe.with_name('QwenLocalChat.Core.dll')),
                 ui=sha(args.exe.with_name('QwenLocalChat.WinUI.dll')),prompt=args.prompt,events=[])
    def save():run.put(args.out/'run.json',receipt)
    def current():
        doc=read(store)
        return next((s for s in doc.get('sessions',[]) if s['id']==doc['activeId']),{})
    def capture(s,done):
        for i,v in enumerate(s.get('versions',[])):
            source=Path(v['outputPath'])
            dst=args.out/('take-%02d.mp4'%(i+1))
            if dst.exists():continue
            assert v['outputSha256']==sha(source)
            shutil.copyfile(source,dst)
            assert sha(dst)==sha(source)
            if v.get('promptId'):
                pid=v['promptId']
                if baseline and i<4:
                    assert pid==initial_versions[i]['promptId'] and v['id']==initial_versions[i]['id']
                    graph=read(baseline/('history-%02d.json'%(i+1)))
                else:graph=get('history/'+pid)
                assert pid in graph,(pid,list(graph))
                request=v['request']
                inputs=graph[pid]['prompt'][2]['5']['inputs']
                assert inputs['prompt'].strip()==request['prompt'].strip()
                assert not request['settings']['random_seed']
                keys=[k for k in inputs if k in ('first_frame','last_frame') or k.startswith('ref_images.ref_image_')]
                run.put(args.out/('history-%02d.json'%(i+1)),graph)
                receipt.setdefault('shots',[]).append(dict(index=i+1,sha=v['outputSha256'],prompt=inputs['prompt'],
                    seed=request['settings']['seed'],width=inputs['width'],height=inputs['height'],keys=keys))
        if done:run.put(args.out/'sessions.json',read(store))
    def wait_film(n,seconds):
        last=None;deadline=time.monotonic()+args.timeout
        stat_time=0
        with (args.out/'load.tsv').open('a',encoding='utf8') as stats:
            while time.monotonic()<deadline:
                c.ensure_running()
                job=read(rt).get('running') or {}
                j=job.get('job') or {}
                s=current()
                count=len(s.get('versions',[]))
                now=(count,j.get('FilmIndex'),job.get('prompt_id'),s.get('lastError'))
                if now!=last:
                    event=dict(time=time.time(),versions=count,shot=now[1],prompt=now[2],error=now[3])
                    receipt['events'].append(event);save()
                    print(event,flush=True)
                    last=now
                if time.monotonic()>=stat_time:
                    stat_time=time.monotonic()+15
                    reading='skipped'
                    if not args.light:
                        try:
                            p=subprocess.run(['nvidia-smi','--query-gpu=memory.used,utilization.gpu,temperature.gpu','--format=csv,noheader,nounits'],
                                           capture_output=True,text=True,timeout=10,creationflags=subprocess.CREATE_NO_WINDOW)
                            reading=p.stdout.strip() or 'unavailable'
                        except (OSError, subprocess.TimeoutExpired):
                            # A missing load sample cannot cancel an active render.
                            reading='unavailable'
                    stats.write(str(round(time.time(),3))+'\t'+reading+'\t'+str(shutil.disk_usage(args.out).free)+'\n')
                    stats.flush()
                if not rt.exists() and s.get('lastError'):raise RuntimeError(s['lastError'])
                if not rt.exists() and count>=n and not s.get('pendingFilm'):
                    v=s['versions'][-1]
                    assert v['id']==s['selectedVersionId'] and v.get('edit',{}).get('film'),v.get('edit')
                    assert abs(v['edit']['durationSeconds']-seconds)<.025
                    capture(s,True)
                    receipt.setdefault('plays',[]).append(play(c))
                    save()
                    return s
                if count and not job.get('prompt_id') and rt.exists():
                    # Keep the evidence in the session first. Backends may have a busy HTTP loop while sampling.
                    run.put(args.out/'in-progress.json',read(store))
                time.sleep(2)
        raise TimeoutError('Story did not finish in time')
    try:
        def profile(h):
            configure_real_profile(h,args.comfy)
            if baseline:
                run.put(store,initial)
                config=store.parent/'settings.json'
                run.put(config,dict(run.get(config),startup_page='video',startup_model='none'))
            if previous:
                data=store.parent
                for path in paths(prior/'private')[0].parent.glob('video-*.json'):
                    shutil.copyfile(path,data/path.name)
                config=data/'settings.json'
                run.put(config,dict(run.get(config),startup_page='video',startup_model='none'))
                assert read(rt)['running']['prompt_id']==original
        c.start(configure=profile)
        c.resize(1190,850)
        if baseline:
            wait_until(c,lambda:'VideoPromptInput' in c.req('rects')['bounds'])
            assert not rt.exists() and free()
            receipt.update(reused=str(baseline),plan=original_run['plan'])
            save()
        elif previous:
            receipt.update(resumed=original,plan=previous['plan'],prior=str(prior))
            assert read(rt)['running']['prompt_id']==original
            print('reconnected',original,flush=True)
            save()
        else:
            c.click('VideoModeItem')
            c.set_value('VideoPromptInput',args.prompt)
            if args.draft:
                c.click('VideoWorkflowsButton')
                c.popup_select('WorkflowQualityPicker','draft')
                c.click('WorkflowClose')
            if args.seed is not None:
                c.click('VideoJobParametersExpander')
                if c.toggle_state('VideoJobRandomSeedSetting')['isOn']:c.toggle('VideoJobRandomSeedSetting')
                c.set_value('VideoJobSeedSetting',str(args.seed))
                c.click('VideoJobParametersExpander')
            time.sleep(.9)
            c.click('VideoShotPreviewButton');c.click('ExpandedShotDetailButton')
            plan=receipt['plan']=c.req('video-plan')
            print(plan['preview'],plan['primary'],flush=True)
            save()
            assert '第 3 镜' in plan['actual'] and not plan.get('warning') and plan['primary']=='生成 3 镜',plan
            c.shot(args.out/'plan.png');c.click('ExpandedEditorCloseButton')
            c.click('StartVideoButton')
            wait_until(c,lambda:rt.exists(),seconds=20)
        first=wait_film(4,args.seconds)
        if previous:assert first['versions'][0]['promptId']==original
        assert first.get('draftPrompt')==args.prompt
        assert len({v['request']['settings']['seed'] for v in first['versions'][:3]})==1
        for i in (1,2):
            ver=first['versions'][i]
            scene=first['versions'][3]['edit']['film']['scenes'][i]
            if scene.get('freshLocation'):
                assert not ver['request']['origin'].get('continuation')
                assert not receipt['shots'][i]['keys'] and '<Picture 1>' not in receipt['shots'][i]['prompt']
                continue
            link=ver['request']['origin']['continuation']
            assert sha(link['framePath'])==link['sha256']
            if scene.get('subjectReference'):
                assert 0<link['frameIndex']<round(args.seconds*24/3)-1
                assert 'ref_images.ref_image_0' in receipt['shots'][i]['keys']
                assert '<Picture 1>' in receipt['shots'][i]['prompt']
                prefix='subject-'
            else:
                assert link['frameIndex']==round(args.seconds*24/3)-1 and 'first_frame' in receipt['shots'][i]['keys']
                prefix='opening-'
            shutil.copyfile(link['framePath'],args.out/(prefix+'%02d.png'%(i+1)))
        if args.retake:
            c.set_value('VideoPromptInput',args.retake)
            wait_until(c,lambda:c.req('video-plan')['primary']=='重拍一镜')
            c.click('StartVideoButton')
            after=wait_film(6,args.seconds)
            old=[x['clipId'] for x in first['versions'][3]['edit']['film']['scenes']]
            new=[x['clipId'] for x in after['versions'][5]['edit']['film']['scenes']]
            target=args.retake_number-1
            assert [i for i in range(3) if old[i]!=new[i]]==[target]
            shot=after['versions'][5]['edit']['film']['scenes'][target]
            if shot.get('freshLocation'):
                assert not receipt['shots'][-1]['keys']
            elif shot.get('subjectReference'):
                assert 'ref_images.ref_image_0' in receipt['shots'][-1]['keys']
            elif target==1 and not after['versions'][5]['edit']['film']['scenes'][2].get('changePlace'):
                assert {'first_frame','last_frame'}<=set(receipt['shots'][-1]['keys'])
            else:assert 'first_frame' in receipt['shots'][-1]['keys']
            assert after.get('draftPrompt')==args.prompt
            assert len(receipt['shots'])==4
            for old_version,live in zip(first['versions'],after['versions'][:4]):
                assert old_version['id']==live['id'] and old_version['outputSha256']==live['outputSha256']==sha(Path(live['outputPath']))
            if baseline:
                prompted={e.get('prompt') for e in receipt['events'] if e.get('prompt')}
                assert prompted=={after['versions'][4]['promptId']},prompted
                assert after['versions'][4]['promptId'] not in {v.get('promptId') for v in initial_versions}
            receipt['retake']=dict(replaced=target+1,old=old,new=new,preserved=[v['outputSha256'] for v in first['versions']])
        c.shot(args.out/'selected.png')
        receipt['status']='pass'
    except Exception as ex:
        receipt['status']='failed';receipt['error']=str(ex)
        if store.exists():run.put(args.out/'sessions.json',read(store))
        if c.process:
            try:c.shot(args.out/'error.png')
            except Exception:pass
        raise
    finally:
        try:
            if c.process and not free():
                queue=get('queue')
                if queue.get('queue_running')==queue.get('queue_pending')==[] and not rt.exists():
                    close_test_server(c)
                    receipt['closedService']=True
                else:normal_close(c)
            elif c.process:normal_close(c)
        finally:
            c.stop()
            receipt.update(end=time.time(),portFree=free())
            save()
    assert receipt['portFree'] and receipt.get('closedService')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for opt in ('exe','comfy','out'):p.add_argument('--'+opt,type=Path,required=True)
    p.add_argument('--draft',action='store_true')
    p.add_argument('--seed',type=int)
    p.add_argument('--seconds',type=int,default=30)
    p.add_argument('--prompt',default=EXAMPLE)
    p.add_argument('--retake')
    p.add_argument('--retake-from',type=Path)
    p.add_argument('--retake-number',type=int,choices=(1,2,3),default=2)
    p.add_argument('--resume-run',type=Path)
    p.add_argument('--light',action='store_true')
    p.add_argument('--timeout',type=int,default=10800)
    test(p.parse_args())
