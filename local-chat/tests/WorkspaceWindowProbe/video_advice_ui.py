"""Controlled observations derived from a successfully recorded on-device workflow, no actual memory exhaustion."""
import argparse,hashlib,time,re
from pathlib import Path
import run
from video_story_probe import EXAMPLE
from video_film_fixture import fixture,configure,paths,events,read
from footer_actions import wait_until
from window_layout import normal_close


def check_estimate(kind,label):
    assert ('72 秒' in label)==(kind=='estimate')
    assert ('生成约 3.6 分钟' in label)==(kind=='estimate'),label


def verify(args):
    args.out.mkdir(parents=True,exist_ok=False)
    sample=next(row for row in run.get(args.recorded) if row['result']=='ok' and row['key']['topic']=='animal')
    key=dict(sample['key'],width=512,height=288,seconds=10,steps=10)
    def records(seq):
        return [dict(id=hashlib.sha256(f'synthetic{i}'.encode()).hexdigest(), key=key,
                     result=x if isinstance(x,str) else 'ok',elapsed=2 if isinstance(x,str) else x)
                for i,x in enumerate(seq)]
    report=dict(key=key)
    with fixture(args) as root:
        store,rt=paths(root)
        history=store.parent/'video-runs.json'
        def plan(value):
            c.set_value('VideoPromptInput',value)
            time.sleep(.75)
            return c.req('video-plan')
        def setup(home):
            configure(home)
            run.put(history,records(values))
            if kind=='changed':
                profile=run.get(home/'runtime/video-model-profiles.json')['profiles'][0]
                path=home/profile['WorkflowPath']
                # Same profile and request but a distinct graph fingerprint.
                with path.open('a',encoding='utf8') as f:f.write('\n')
        for kind,values in [('estimate',[72,61,911]),('once',[72,'oom']),('changed',[72,'oom','oom']),('reduced',[72,'oom','oom']),('reopened',[72,'oom','oom'])]:
            c=run.Client(args.exe,root,False)
            try:
                c.start(configure=setup)
                c.resize(1210,880)
                if 'VideoPromptInput' not in c.req('rects')['bounds']:c.click('VideoModeItem')
                proposal=report[kind]=plan(EXAMPLE)
                label=proposal['preview']
                print(kind,label,flush=True)
                assert proposal['primary']=='生成 3 镜' and '3 × 10 s' in label,label
                if kind=='reduced':
                    assert '已减小画幅' in label and '512×288' not in label
                    dims=re.search(r'(\d+)×(\d+)',label)
                    assert dims and int(dims[1])*int(dims[2]) < 512*288
                    assert abs(int(dims[1])*9/(int(dims[2])*16)-1)<.05
                    other=report['other']=plan('做一个30秒的视频，女士走出大门，穿过街道，最后来到海边看日落。')
                    assert '已减小画幅' not in other['preview'] and '512×288' in other['preview']
                    detail=report['detail']=plan(EXAMPLE+'画质优先。')
                    assert '已减小画幅' not in detail['preview'] and '20 步' in detail['preview'],detail
                    plan(EXAMPLE)
                    c.click('VideoJobParametersExpander')
                    c.set_value('VideoJobWidthSetting','640')
                    c.set_value('VideoJobHeightSetting','352')
                    c.click('VideoJobParametersExpander')
                    manual=report['manual']=plan(EXAMPLE)
                    assert '已减小画幅' not in manual['preview'] and '640×352' in manual['preview'],manual
                elif kind=='reopened':
                    assert '640×352' in label and '已减小画幅' not in label
                else:
                    assert '512×288' in label and '已减小画幅' not in label
                    check_estimate(kind,label)
                assert not events(root) and not rt.exists()
                assert read(history)==records(values)
                normal_close(c)
            finally:
                run.put(args.out/'receipt.json',report)
                c.stop()
    report['status']='pass'
    run.put(args.out/'receipt.json',report)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for key in ('exe','out','comfy','video','recorded'):p.add_argument('--'+key,type=Path,required=True)
    verify(p.parse_args())
