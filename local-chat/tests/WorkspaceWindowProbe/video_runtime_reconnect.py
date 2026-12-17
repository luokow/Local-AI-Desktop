"""Two same-title sessions. Recover the running job before the waiter, with no second submission."""
import argparse
import json
import shutil
import time
from pathlib import Path
from datetime import datetime, timezone

import run
from footer_actions import wait_until
from video_film_fixture import configure, events, fixture, paths, read
from window_layout import normal_close


def job(owner, text):
    return dict(SessionId=owner,Prompt=text,Settings=dict(width=512,height=288,steps=10,
        duration_seconds=5,seed=315,random_seed=False),Media=dict(Mode='Text'))


def verify(args,kind,with_waiter,page):
    with fixture(args) as root:
        store,rt=paths(root)
        c=run.Client(args.exe,root,False,history=True)
        saved={}
        if kind=='existing':
            shutil.copyfile(args.video,root/'stub/output/existing.mp4')
        (root/'wait-lookup').touch()
        def prepare(home):
            configure(home,page)
            data=run.get(store)
            data['activeId']='video-history'
            run.put(store,data)
            for s in data['sessions']:saved[s['id']]=s['draftPrompt']
            run.put(rt,dict(schema_version=1,running=dict(job=job('video-history','first existing task'),
                prompt_id=kind,profile_id='minimax-h3',started_at_utc=datetime.now(timezone.utc).isoformat(),elapsed_seconds=1),
                queue=[job('video-same-title','second waiting task')] if with_waiter else []))
        name=kind+('-queued' if with_waiter else '-alone')+'-'+page
        proof={}
        try:
            c.start(configure=prepare)
            c.resize(1050,795)
            if page=='video':
                wait_until(c,lambda:events(root) or not rt.exists(),seconds=15)
            else:
                # Allow the application's initial queue/status refresh to finish.
                wait_until(c,lambda:c.info('VideoModeItem'),seconds=10)
            proof['duringLookup']=read(rt)
            proof['eventsBeforeRelease']=events(root)
            (root/'wait-lookup').unlink()
            if page=='video':
                wait_until(c,lambda:not rt.exists() or (read(store).get('sessions') and
                    any(s.get('lastError') for s in read(store)['sessions'])),seconds=25)
            doc=read(store)
            by={s['id']:s for s in doc['sessions']}
            proof.update(events=events(root),versions={i:[v.get('promptId') for v in s.get('versions',[])] for i,s in by.items()},
                drafts={i:s['draftPrompt'] for i,s in by.items()},errors={i:s.get('lastError') for i,s in by.items()})
            print(name,proof['events'],proof['versions'],flush=True)
            assert proof['duringLookup'].get('running',{}).get('prompt_id')==kind, 'lost the original request on restore'
            assert len(proof['duringLookup']['queue'])==int(with_waiter)
            assert proof['drafts']==saved
            if page!='video':
                assert not events(root)
            elif kind=='existing':
                assert proof['eventsBeforeRelease']==['lookup existing'],events(root)
                assert proof['versions']['video-history']==['existing']
                assert proof['versions']['video-same-title']==(['sent1'] if with_waiter else [])
                assert [e for e in events(root) if e.startswith('submit')]==(['submit sent1'] if with_waiter else [])
            else:
                assert not [e for e in events(root) if e.startswith('submit')],events(root)
                assert proof['errors']['video-history']
            proof['status']='pass'
            normal_close(c)
        finally:
            run.put(args.out/(name+'.json'),proof)
            c.stop()


def main():
    p=argparse.ArgumentParser()
    for opt in ('exe','comfy','out','video'):
        p.add_argument('--'+opt,type=Path,required=True)
    args=p.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    failures=[]
    for case in [('existing',True,'video'),('existing',False,'video'),('existing',True,'chat'),
                 ('missing',False,'video'),('failed',False,'video')]:
        try:verify(args,*case)
        except Exception as exc:
            import traceback
            traceback.print_exc()
            failures.append((case,str(exc)))
    assert not failures,failures


if __name__=='__main__':main()
