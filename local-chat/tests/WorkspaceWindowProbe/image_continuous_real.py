"""One explicit private-client submission per call. No fixtures or automatic repeats.

The host, application and render worker share the installed runtime's guard. Keep
the isolated directory between stages. Inspect every result before the next call.
"""
from pathlib import Path
import sys
import argparse
import hashlib
import json
import os
import shutil
import time
import traceback

import psutil
import win32gui
from PIL import Image, ImageChops
from image_continuous import Scenario, sha
from image_generation import pressed, run, until, wait_for_workspace

def images_different(a,b,mask):
    diff=ImageChops.difference(a.convert('RGBA'),b.convert('RGBA'))
    bands=diff.split()
    any_diff=bands[0]
    for band in bands[1:]:any_diff=ImageChops.lighter(any_diff,band)
    hist=any_diff.histogram(mask)
    return sum(hist[1:])

def check_pixels(folder,submission):
    with Image.open(folder/(submission['plan']['canvas']['id']+'.png')) as base, \
         Image.open(folder/(submission['id']+'.png')) as final, \
         Image.open(folder/(submission['id']+'.raw.png')) as raw, \
         Image.open(folder/(submission['id']+'.mask.png')) as mask_png:
        assert base.size==final.size==raw.size==mask_png.size
        mask=mask_png.convert('L')
        outside=ImageChops.invert(mask)
        counts=dict(protected=mask.histogram()[0],changed=images_different(base,final,mask),
                    rawOutside=images_different(base,raw,outside),outsideChanged=images_different(base,final,outside))
        evidence=submission['result']['conditioning']
        assert counts['outsideChanged']==0 and counts['changed']>0
        assert all(v==evidence[k] for k,v in counts.items())
        assert sha(Path(raw.filename))==evidence['rawSha256'] and sha(Path(mask_png.filename))==evidence['maskSha256']
        return counts

class Real(Scenario):
    def start(self,setup=None, *,top=True,pin=False,english=False):
        assert 'LOCAL_AI_IMAGE_FIXTURE' not in os.environ and not (self.root/'generate.py').exists()
        self.report.update(mode='local inference',step=self.a.step)
        self.c=c=run.Client(self.a.client,self.root,False)
        c.extra_env.update(LOCAL_AI_USER_ROOT=str(self.root/'test-user'),LOCAL_AI_IMAGE_GUARD_STEP=self.a.step)
        def configure(root):
            if setup:setup(root)
            run.put(self.data/'reading-layout.json',dict(NavigationDock='top',InterfaceMotion=False,Workspaces=dict(RecentCount=3)))
        c.start(configure=configure,preserve_settings=True)
        c.ensure_running()
        wait_for_workspace(c)
        pid=run.proc.GetProcessId(c.process)
        process=psutil.Process(pid)
        assert Path(process.exe())==self.a.client
        env=process.environ()
        assert env.get('LOCAL_AI_IMAGE_GUARD_STEP')==self.a.step and 'LOCAL_AI_IMAGE_FIXTURE' not in env
        c.resize(1110,780)
        self.record('actual private client',desktop=c.dname,pid=pid,dpi=c.dpi,guard=env['LOCAL_AI_IMAGE_GUARD_STEP'])
    def previous(self,stage):
        record=run.get(self.out.parent/stage/'receipt.json')
        assert record['status']=='PASS'
        return record['task']
    def resume(self,stage):
        self.start()
        self.picture()
        task=self.previous(stage)
        if self.active()['id']!=task['id']:self.select(task['id'])
        until(lambda:'ImageOpen' in self.bounds())
        self.settled('ImageActions')
        return task
    def ready(self):
        task=self.active()
        assert task['draftCount']==1 and task['state']=='Draft' and task['draft'].strip()
        assert task['draftSettings']['steps']==4 and task['draftSettings']['cfg']==1
        assert task['draftSettings']['width']==896 and task['draftSettings']['height']==768
        self.snap('draft')
        self.record('draft',id=task['id'],draft=task['draft'],plan=task['draftPlan'],params=task['draftSettings'])
        return task
    def submit_once(self,task):
        import generate as gen
        assert not hasattr(self,'launched')
        self.launched=True
        assert sha(self.a.client.with_suffix('.dll'))==self.report['assemblyHash']
        assert self.active()==task and not self.jobs()
        gen.files()
        gen.driver()
        plan=task['draftPlan']
        image=bool(plan['materials'] or plan['canvas'])
        distinct={m['sha256'] for m in plan['materials'] if not plan['focusId'] or
                  m['id']==plan['focusId'] or m['personId']==plan['focusId']}
        if plan.get('canvasOnly'):distinct.clear()
        if plan['canvas']: distinct.add(plan['canvas']['sha256'])
        budget=gen.BUDGET if not image else (dict(ram=2688,commit=14336,vram=6400) if len(distinct)<=2
                                               else dict(ram=3456,commit=16384,vram=6400))
        m=gen.guard.measure()
        self.record('preflight',available=m,budget=budget,diskFree=shutil.disk_usage(self.data).free)
        assert not gen.guard.pressure(m,**budget) and shutil.disk_usage(self.data).free>5*1024**3
        gen.available()
        before={p.name:sha(p) for p in self.originals.glob('*.png')}
        other={s['id']:s for s in self.state()['sessions'] if s['id']!=task['id']}
        output=self.originals/(task['id']+'.png')
        receipt=output.with_suffix('.request.integration.json')
        assert not output.exists() and not receipt.exists()
        self.record('submitted once',id=task['id'])
        pressed(self.c,'ImageSubmit')
        start=time.monotonic()
        until(lambda:self.active()['state']!='Draft',12)
        while self.active()['state']=='Running':
            self.c.ensure_running()
            if time.monotonic()-start>gen.DEADLINE+90:
                raise TimeoutError('The host exceeded the worker timeout.')
            time.sleep(1)
        done=self.active()
        self.report.update(task=done,seconds=round(time.monotonic()-start,2))
        if receipt.exists():self.report.update(integration=run.get(receipt))
        self.save()
        assert done['state']=='Completed',done.get('error')
        report=self.report['integration']
        guard=report['guard']
        assert guard['status']=='ok' and guard['released'] and guard['active_after']==0 and not guard.get('listeners_after')
        assert done['id']==task['id'] and done['plan']==plan and done['prompt']==task['draft']
        assert other=={s['id']:s for s in self.state()['sessions'] if s['id']!=task['id']}
        assert all(sha(self.originals/k)==v for k,v in before.items())
        assert sha(output)==report['sha256']==done['result']['sha256']
        assert report['lora']==[448,448] and report['parameters']['seed']==task['draftSettings']['seed']
        assert not output.with_suffix('.request.json').exists()
        if image:
            proof=done['result']['conditioning']
            assert all(proof[k]==v for k,v in report['conditioning'].items())
            assert set(proof['references'])==distinct and len(distinct)==len(proof['references'])
            assert len(proof['references'])==len([x for x in report['graphInputs'] if x.startswith('reference_')])
            if plan['area']:self.report['pixels']=check_pixels(self.originals,done)
            raw=output.with_suffix('.raw.png') if plan['area'] else output
            with Image.open(raw) as im:
                dgl=im.info['dgl']
                (self.out/'actual.dgl').write_text(dgl,encoding='utf-8')
                text=gen._dgl_string(dgl,'prompt').strip()
                assert task['draft'].strip().replace('\r\n','\n') in text.replace('\r\n','\n')
                (self.out/'actual-prompt.txt').write_text(text,encoding='utf-8')
        else: assert not done['result'].get('conditioning')
        until(lambda:'ImageOpen' in self.bounds())
        self.snap('finished')
        assert Path(self.c.info('ImageOpen')['tooltip'])==output
        assert 'ImageOriginalScroll'.encode('utf-16-le') in self.a.client.with_suffix('.dll').read_bytes()
        pressed(self.c,'ImageOpen')
        time.sleep(.5)
        self.snap('original',True)
        result=self.c.req('dialog-choice','cancel')
        assert '896 × 768' in result['title'] and result['label']=='返回'
        time.sleep(.56)
        self.record('original preview',title=result['title'])
        if image:
            pressed(self.c,'ImageReceiptPreview')
            self.snap('inputs',True)
            self.close('cancel')
        self.record('verified output',path=str(output),sha256=sha(output),protectedOriginals=before)
    def letter(self):
        assert not self.history.exists()
        self.source()
        assert '越肩' in self.active()['draftPlan']['direction']['camera']
        self.c.set_value('ImagePrompt','海边站台，两位成年旅客坐在长椅上读一封旧信。紧靠她们身后，从上向下越过两人的肩头俯拍。前景左边是黑色短发的后脑和红夹克肩膀，右边是高马尾的后脑、眼镜腿和青色风衣肩膀。画面中心是平摊在两人膝上的米白信纸，纸上画着一座小小的红白灯塔，旁边几行手写字。两人低头看纸，各捏一边，纸的下边缘贴近她们的腰。远处露出一小段薄荷绿火车和黄线，午后阳光，细腻水彩漫画。')
        until(lambda:'海边站台' in self.active()['draft'])
    def harbor(self):
        source=self.resume('letter')
        self.show('ImageContinue')
        self.c.set_value('ImagePrompt','两人换位，一起在午后的渔港奔跑，赶往最后一班蓝白渡船。左边高马尾女孩在前面指着船，青色风衣下露出小腿和棕色短靴。右边的短发女孩把信封抱在胸前追上来，深蓝长裤和白色球鞋。侧前方低机位全身远景，双脚都入画，码头石板上有清晰影子，身后鱼箱、鲜艳的条纹市场篷布和湛蓝海水。只画这两名成年旅客，细腻水彩漫画。')
        self.settings(486209)
        plan=self.active()['draftPlan']
        assert plan['materials']==source['plan']['materials'] and not plan['canvas'] and not plan['direction']
    def room(self):
        assert not self.history.exists()
        self.start()
        self.picture()
        self.c.set_value('ImagePrompt','家具设计杂志的室内摄影，安静的海边小书房，正面平视。左边拱形木窗，窗外海湾，右边贴墙的胡桃木书架，前景一张深色长桌。桌面中央只有一台小巧醒目的复古橙色收音机，银色圆形喇叭网，右侧两个黑色旋钮，一根斜伸的细天线。下午光影，奶油色墙。空房间，无人物。')
        self.settings(386219)
    def change(self):
        source=self.resume('harbor')
        self.show('ImageRevise')
        pressed(self.c,'ImageMaterials')
        self.toggle('ArtUse1')
        self.close()
        self.c.set_value('ImagePrompt','只给右边黑色短发的女孩换一件鲜黄色带帽雨衣，帽子垂在背后，原来的深蓝长裤和白球鞋不变。左边高马尾的人保持青色长风衣和棕色短靴。保留原来两人的动作、渔港和运镜，漫画插图。')
        self.settings(612027)
        plan=self.active()['draftPlan']
        assert plan['following']==source['plan']['materials'] and len(plan['materials'])==3
    def prepare_region(self,source):
        self.c.set_value('ImagePrompt','码头另一种跑姿的未提交构思')
        self.show('ImageContinue')
        self.c.set_value('ImagePrompt','下一张打算画甲板，暂不提交')
        self.select(source['id'])
        self.settled('ImageActions')
        request=run.get(self.a.regions)
        assert request['base']==source['result']['sha256']
        self.regions=request['regions']
        self.area(source)
        self.c.set_value('ImagePrompt',request['description'])
        self.settings(request['seed'])
        assert self.active()['draftPlan']['focusId']==source['plan']['materials'][3]['id']
    def boots(self):
        self.prepare_region(self.resume('harbor'))
    def tryon(self):
        source=self.resume('harbor')
        request=run.get(self.a.regions)
        assert request['base']==source['result']['sha256']
        self.show('ImageRepair')
        self.c.req('expand','ArtPrecision')
        time.sleep(.35)
        for points in request['regions']:
            self.c.set_value('ArtSelectionCoordinates',' '.join('%d,%d'%tuple(p) for p in points))
            self.c.click('ArtSelectionAdd')
        self.pick('RepairReference','canvas')
        self.c.set_value('RepairPrompt',request['description'])
        self.snap('only-jacket',True)
        self.close()
        self.settings(request['seed'])
        plan=self.active()['draftPlan']
        assert plan['canvasOnly'] and not plan['focusId'] and plan['following']==source['plan']['materials']
        assert len(plan['area']['polygons'])==len(request['regions']) and 'ImagePick1' not in self.bounds()
        self.record('new local try-on, no extra references',owner=source['id'])
    def check_tryon(self):
        edited=self.active()
        original=self.previous('harbor')
        assert edited['result']['conditioning']['references']==[original['result']['sha256']]
        assert self.state()['choice'][original['frameId']]==self.previous('boots')['id']
        self.show('ImageContinue')
        next_task=self.active()
        plan=next_task['draftPlan']
        assert next_task['parentId']==edited['id'] and plan['materials']==original['plan']['materials']
        assert not plan['area'] and not plan['canvas'] and not plan['canvasOnly'] and not next_task['draft']
        self.snap('original-outfits')
        self.record('temporary change not inherited',plan=plan)
        self.select(edited['id'])
    def original(self):
        # A separate, pre-populated history from an archived bad image. Only its new edit is live.
        request=run.get(self.a.regions)
        self.start()
        self.picture()
        until(lambda:'ImageOpen' in self.bounds())
        self.settled('ImageActions')
        source=self.active()
        assert source['id']==request['id'] and not source['result'].get('conditioning')
        assert sha(self.originals/(source['id']+'.png'))==request['base']==sha(Path(request['source']))
        self.record('archived source, not a client generation',path=request['source'],sha256=request['base'])
        self.prepare_region(source)
    def reuse(self):
        spec=run.get(self.a.regions)
        parent=spec.get('from','room')
        assert parent in ('letter','harbor','room')
        source=self.resume(parent)
        assert spec['base']==source['result']['sha256']
        self.show('ImageBorrow')
        for item in spec['parts']:
            self.c.click('ArtFromResult')
            time.sleep(.55)
            self.detail(item['kind'],item['name'],item.get('crop'),save=True)
        self.close()
        self.c.set_value('ImagePrompt',spec['description'])
        self.settings(spec['seed'])
        plan=self.active()['draftPlan']
        assert [m['kind'] for m in plan['materials']]==[it['kind'] for it in spec['parts']] and plan['canvas'] is None

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--client',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--workspace',type=Path,required=True)
    p.add_argument('--step',required=True)
    p.add_argument('--scene',choices=['letter','harbor','boots','room','reuse','change','original','tryon'],required=True)
    p.add_argument('--regions',type=Path)
    a=p.parse_args()
    a.client=a.client.resolve(strict=True)
    a.workspace=a.workspace.resolve()
    assert (a.workspace.parent==a.out.resolve().parent and a.workspace.name.startswith('private-')
            and not a.workspace.is_symlink())
    a.workspace.mkdir(parents=True,exist_ok=True)
    a.out.mkdir(parents=True)
    pointer=Path(os.environ['LOCALAPPDATA'])/'Local AI/image-runtime.txt'
    runtime=Path(pointer.read_text(encoding='utf-8-sig').strip()).resolve(strict=True)
    sys.path.insert(0,str(runtime))
    run_job=Real(a,a.workspace)
    try:
        getattr(run_job,a.scene)()
        task=run_job.ready()
        run_job.submit_once(task)
        run_job.stop()
        run_job.start()
        run_job.picture()
        until(lambda:run_job.active()['id']==task['id'] and 'ImageOpen' in run_job.bounds())
        assert run_job.active()['result']==run_job.report['task']['result']
        assert not run_job.jobs()
        run_job.record('reopened',id=task['id'])
        if a.scene=='tryon':run_job.check_tryon()
        run_job.stop()
        run_job.report['status']='PASS'
    except Exception:
        run_job.report['error']=traceback.format_exc()
        if run_job.c and run_job.c.process:
            run_job.report['exitAtError']=run.proc.GetExitCodeProcess(run_job.c.process)
        if not run_job.records:run_job.report['mode']='startup only, no submission'
        raise
    finally:
        if run_job.c:run_job.c.stop()
        if run_job.history.exists():shutil.copyfile(run_job.history,a.out/'history.json')
        run_job.report['sameForeground']=run_job.foreground==win32gui.GetForegroundWindow()
        run_job.save()

if __name__=='__main__':main()
