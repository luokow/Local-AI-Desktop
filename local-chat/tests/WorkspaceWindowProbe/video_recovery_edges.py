"""Loss of progress socket, service outage, ambiguous POST and assembly-only restart. All data is private."""
import argparse
from datetime import datetime,timezone
from pathlib import Path
import shutil
import time

import run
from footer_actions import wait_until
from video_film_fixture import fixture,paths,events,configure,read
from video_runtime_reconnect import job
from video_studio import sha,play
from window_layout import normal_close


def test(args,kind):
    with fixture(args) as root:
        store,rt=paths(root)
        c=run.Client(args.exe,root,False,history=True)
        owner='video-history'
        report={}
        brief='小船沿着河水慢慢向前漂动'
        seed='视频页里单独留下来的草稿'
        continued='取消后仍可继续编辑的原任务草稿'
        other_draft='取消回执尚未返回时编辑的同名会话草稿'
        def session():
            return next((x for x in read(store).get('sessions',[]) if x['id']==owner),{})
        def setup(home):
            configure(home,'chat' if kind=='chat-continue' else 'video')
            (root/'trace').touch()
            doc=run.get(store)
            doc['activeId']=owner
            s=next(x for x in doc['sessions'] if x['id']==owner)
            s['draftPrompt']=seed
            task=job(owner,brief)
            now=datetime.now(timezone.utc).isoformat()
            running=dict(job=task,profile_id='minimax-h3',started_at_utc=now)
            queue=[]
            if kind=='drop':
                (root/'drop-socket').touch()
            if kind in ('unreachable','reopen','chat-continue','cancel','cancel-denied','bad-jobs'):
                shutil.copyfile(args.video,root/'stub/output/existing.mp4')
                if kind=='unreachable':(root/'unreachable').touch()
                if kind=='bad-jobs':(root/'bad-reply').touch()
                if kind in ('cancel','cancel-denied','reopen'):(root/'wait-lookup').touch()
                if kind=='cancel-denied':(root/'cancel-denied').touch()
                running['prompt_id']='existing'
                queue=[job('video-same-title','other job')]
            if kind in ('cancel-post','lost-post','killed-post'):
                (root/('empty-response1' if kind=='lost-post' else 'pause-post1')).touch()
            if kind=='pending':
                running['awaiting_response']=True
            if kind in ('join','advanced','saved','missing-source'):
                versions=[]; scenes=[]
                for i in range(2):
                    vid=root/'stub/output'/('part%d.mp4'%i)
                    shutil.copyfile(args.video,vid)
                    versions.append(dict(id='part'+str(i),outputPath=str(vid),outputSha256=sha(vid),createdAt=now,promptId='id'+str(i)))
                    scenes.append(dict(action='part '+str(i),prompt=brief,seconds=5,clipId=versions[-1]['id'],sha256=sha(vid)))
                film=dict(id='film-join',original='做一个10秒的视频，第一镜小船前进，第二镜小船转弯。',scenes=scenes,fps=24,finish={})
                if kind=='missing-source':
                    vid.write_bytes(b'this source was replaced')
                if kind=='saved':
                    existing=root/'stub/output/whole.mp4'
                    shutil.copyfile(args.video,existing)
                    versions.append(dict(id='whole',outputPath=str(existing),outputSha256=sha(existing),createdAt=now,
                        edit=dict(parentId='part1',changes={},width=512,height=512,hasAudio=True,durationSeconds=5.16666,film=film)))
                s.update(versions=versions,selectedVersionId=versions[-1]['id'],lastOutputPath=versions[-1]['outputPath'])
                s['pendingFilm']=dict(task,Media=dict(Mode=0),Film=film,FilmIndex=1)
                if kind=='advanced':
                    older=dict(film,scenes=[scenes[0],dict(scenes[1],clipId=None,sha256=None)])
                    running['job']=dict(task,Film=older,FilmIndex=1)
                    running['prompt_id']='unavailable'
                else:running['job']=s['pendingFilm']
            run.put(store,doc)
            run.put(rt,dict(schema_version=1,running=running,queue=queue))
        def trace():
            f=root/'http.txt'
            return f.read_text(encoding='utf8').splitlines() if f.exists() else []
        try:
            c.start(configure=setup)
            c.resize(1130,840)
            if kind=='chat-continue':
                assert not events(root)
                c.click('VideoModeItem')
                wait_until(c,lambda:'ResumeVideoButton' in c.req('rects')['bounds'] or events(root),seconds=12)
                if not events(root):c.click('ResumeVideoButton')
            if kind in ('cancel','cancel-denied','reopen'):
                wait_until(c,lambda:events(root)==['lookup existing'],seconds=20)
                if kind=='reopen':
                    normal_close(c)
                    blocked=report['reopen']=read(rt)
                    assert blocked['running']['prompt_id']=='existing' and len(blocked['queue'])==1
                    assert events(root)==['lookup existing']
                    c=run.Client(args.exe,root,False)
                    c.start(configure=configure,preserve_settings=True)
                    wait_until(c,lambda:events(root).count('lookup existing')==2,seconds=20)
                    assert read(rt)['running']['prompt_id']=='existing'
                else:
                    c.click('CancelVideoButton')
                    wait_until(c,lambda:any(act.startswith('cancel') for act in events(root)),seconds=10)
                    time.sleep(.6)
                    if kind=='cancel-denied':
                        assert read(rt).get('running',{}).get('prompt_id')=='existing',events(root)
                (root/'wait-lookup').unlink()
            if kind in ('cancel-post','killed-post'):
                wait_until(c,lambda:events(root)==['submit sent1'],seconds=20)
                report['duringPost']=read(rt)
                assert report['duringPost']['running']['awaiting_response']
                if kind=='cancel-post':
                    c.select('VideoSessionPicker','video-same-title')
                    assert c.req('selected','VideoSessionPicker')['id']=='video-same-title'
                    notice=report['otherDuringGeneration']=c.req('value','VideoJobStatus')['value']
                    assert '仍在生成' in notice and '排队' in notice and '窗口' not in notice and '取消' not in notice,notice
                    c.select('VideoSessionPicker',owner)
                    assert c.req('selected','VideoSessionPicker')['id']==owner
                    assert c.info('CancelVideoButton')['enabled']
                    c.click('CancelVideoButton')
                    # The request has no server task ID yet.  The useful state is
                    # the visible promise to cancel it, not only its eventual result.
                    wait_until(c,lambda:'等待任务编号' in c.req('value','VideoJobStatus')['value'],seconds=4)
                    waiting=report['waitingCancel']=dict(
                        status=c.req('value','VideoJobStatus')['value'],
                        cancelEnabled=c.info('CancelVideoButton')['enabled'],
                        active=c.req('selected','VideoSessionPicker')['id'])
                    assert waiting['active']==owner and not waiting['cancelEnabled'],waiting
                    # Switch to an identically titled session before the delayed POST
                    # returns.  A late acknowledgement must cancel A only and leave
                    # B's editable draft and visible status owned by B.
                    c.select('VideoSessionPicker','video-same-title')
                    assert c.req('selected','VideoSessionPicker')['id']=='video-same-title'
                    c.set_value('VideoPromptInput',other_draft)
                    other=report['otherDuringCancel']=dict(
                        selected=c.req('selected','VideoSessionPicker')['id'],
                        prompt=c.req('value','VideoPromptInput')['value'],
                        status=c.req('value','VideoJobStatus')['value'],
                        cancelEnabled='CancelVideoButton' in c.req('rects')['bounds'] and c.info('CancelVideoButton')['enabled'])
                    assert other['selected']=='video-same-title' and other['prompt']==other_draft,other
                    assert '正在取消' in other['status'] and '排队' in other['status'] and not other['cancelEnabled'],other
                else:
                    c.stop()
                    c=run.Client(args.exe,root,False)
                    c.start(configure=configure,preserve_settings=True)
                (root/'pause-post1').unlink()
            if kind=='unreachable':
                wait_until(c,lambda:session().get('lastError') or not rt.exists(),seconds=25)
                report['blockedError']=session().get('lastError')
                print('blocked', report['blockedError'],flush=True)
                blocked=report['blocked']=read(rt)
                assert blocked.get('running',{}).get('prompt_id')=='existing' and len(blocked['queue'])==1,(blocked,events(root))
                assert not any(x.startswith('submit') for x in events(root))
                (root/'unreachable').unlink()
                c.click('ResumeVideoButton')
            wait_until(c,lambda:not rt.exists(),seconds=32)
            s=session()
            ps=[v.get('promptId') for v in s.get('versions',[])]
            report.update(events=events(root),http=trace(),error=s.get('lastError'),versions=ps)
            assert not list(store.parent.glob('video-sessions.json.corrupt-*')), "Fixture incompatible with session schema"
            assert s['draftPrompt']==seed,s.get('draftPrompt')
            actions=events(root)
            if kind=='drop':
                assert ps==['sent1'] and actions==['submit sent1','socket closed sent1','lookup sent1'],report
            elif kind in ('unreachable','bad-jobs','chat-continue','reopen','cancel-denied'):
                assert ps==['existing'] and [x for x in actions if x.startswith('submit')]==['submit sent1'],report
            elif kind=='cancel':
                assert ps==[] and actions==['lookup existing','cancel existing','submit sent1'],report
            elif kind=='cancel-post':
                assert ps==[] and actions==['submit sent1','cancel sent1'],report
                def other_ready():
                    bounds=c.req('rects')['bounds']
                    return ('VideoJobStatus' not in bounds or '正在取消' not in c.req('value','VideoJobStatus')['value'])
                wait_until(c,other_ready,seconds=4)
                assert c.req('selected','VideoSessionPicker')['id']=='video-same-title'
                assert c.req('value','VideoPromptInput')['value']==other_draft
                by={item['id']:item for item in read(store)['sessions']}
                assert by['video-same-title']['draftPrompt']==other_draft,by['video-same-title']
                c.select('VideoSessionPicker',owner)
                assert c.req('selected','VideoSessionPicker')['id']==owner
                assert c.info('StartVideoButton')['enabled'],c.info('StartVideoButton')
                c.set_value('VideoPromptInput',continued)
                wait_until(c,lambda:session().get('draftPrompt')==continued,seconds=4)
                report['continuedAfterCancel']=dict(
                    selected=c.req('selected','VideoSessionPicker')['id'],
                    prompt=c.req('value','VideoPromptInput')['value'],
                    startEnabled=c.info('StartVideoButton')['enabled'])
                assert report['continuedAfterCancel']==dict(selected=owner,prompt=continued,startEnabled=True),report
            elif kind in ('killed-post','lost-post'):
                assert not ps and actions==['submit sent1'] and '编号' in s.get('lastError',''),report
            elif kind=='pending':
                assert not ps and s.get('lastError') and not actions
                assert '编号' in s['lastError'],s.get('lastError')
            elif kind=='missing-source':
                assert len(ps)==2 and s.get('lastError') and s['pendingFilm']['film']['id']=='film-join'
                assert not actions
            else:
                assert len(ps)==3 and not actions and not s.get('pendingFilm'),report
                assert s['versions'][-1]['edit']['film']['id']=='film-join'
                if kind!='saved':
                    assert s['versions'][-1]['edit']['durationSeconds']==10
                    report['play']=play(c)
                assert not any(p.startswith(('/object_info','/prompt','/ws','/api/jobs')) for p in trace()),trace()
                assert not any(p=='/system_stats' for p in trace()),trace()
            report['status']='pass'
            normal_close(c)
        finally:
            report.update(finalEvents=events(root),finalHttp=trace())
            print(kind,report.get('status'),report['finalEvents'],report['finalHttp'][:9],flush=True)
            run.put(args.out/(kind+'.json'),report)
            c.stop()


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for opt in ('exe','comfy','out','video'):p.add_argument('--'+opt,type=Path,required=True)
    p.add_argument('--cases',nargs='+',default=['drop','join','advanced','saved','pending','unreachable','missing-source','bad-jobs','reopen',
        'chat-continue','cancel','cancel-denied','cancel-post','lost-post','killed-post'])
    args=p.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    failures=[]
    for kind in args.cases:
        try:test(args,kind)
        except Exception as exc:
            import traceback
            traceback.print_exc()
            failures.append(kind)
    assert not failures,failures
