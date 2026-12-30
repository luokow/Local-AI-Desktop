"""Exercise an installed or staged LoRA editor using only private sessions and a private desktop."""
import argparse
import json
import os
import struct
import tempfile
import time
import traceback
from pathlib import Path

import run
from overlay_theme import enter_video_studio
from media_customization import _ensure_job_parameters_open, _wait_for_saved_preset
from operations import wait_for_workspace
from window_layout import normal_close

LEGACY = 'HMNSFW-Extreme-Realism.safetensors'
V4 = 'HMNSFW_V4_minimax-h3.safetensors'
OTHER = 'Paper_Waves_V2.safetensors'
SWITCH = 'VideoJobExtremeRealismLoraSetting'
STRENGTH = 'VideoJobExtremeRealismLoraStrengthSetting'


def sample(file, model):
    header = {'__metadata__': {'ss_base_model_version': model},
              'lora_unet_blocks_0_attn_qkv_proj.lora_down.weight': {'dtype':'F32','shape':[1,1],'data_offsets':[0,4]},
              'lora_unet_blocks_0_attn_qkv_proj.lora_up.weight': {'dtype':'F32','shape':[1,1],'data_offsets':[4,8]}}
    raw = json.dumps(header).encode()
    raw += b' ' * (-len(raw) % 8)
    file.write_bytes(struct.pack('<Q', len(raw)) + raw + bytes(8))


def check(app, out, actual=None, language='zh-CN', width=1180):
    out.mkdir(parents=True, exist_ok=True)
    report = dict(exe=str(app), sha256=run.sha(app), status='FAIL', lang=language, width=width)
    def configure(root):
        (root/'local-chat/data/ui-language.txt').write_text(language, encoding='utf-8')
        catalog = root/'runtime/video-model-profiles.json'
        model = run.get(catalog)
        folder = actual or root/'h3'
        model['profiles'][0]['Service'].update(comfyUiRoot=str(folder),outputDirectory=str(folder/'output'))
        run.put(catalog,model)
        if not actual and not (folder/'models/loras').exists():
            files=folder/'models/loras'
            files.mkdir(parents=True)
            sample(files/V4,'minimax_h3')
            os.link(files/V4,files/LEGACY)
            sample(files/'Unrelated_minimax-h3.safetensors','sdxl')
    def start(preserve=False):
        c.start(configure,preserve_settings=preserve)
        wait_for_workspace(c)
        c.resize(width, 820 if width>=1000 else 716)
        report['window']=[run.gui.GetWindowText(c.hwnd),run.gui.GetClassName(c.hwnd),c.dpi]
        assert report['window'][1]=='WinUIDesktopWin32WindowClass'
        c.click('VideoModeItem')
        enter_video_studio(c)
        _ensure_job_parameters_open(c)
        c.req('scroll-into-view',SWITCH)
    def confirm(label):
        assert label in c.req('displayed-captions'), (label,c.info(SWITCH))
        assert label in c.info(SWITCH)['accessibleName'] and label in c.info(STRENGTH)['accessibleName']
    def edit(expected):
        c.click('VideoLoraEdit')
        end=time.monotonic()+5
        while True:
            info=c.req('selected','VideoLoraFiles')
            if info.get('id')==expected: break
            if time.monotonic()>=end: raise AssertionError((info,expected,c.req('value','VideoLoraPath')))
            time.sleep(.1)
        assert c.req('value','VideoLoraPath')['value']==expected
        return c.req('value','VideoLoraAlias')['value']
    try:
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            label='H3LoRA'+run.uuid.uuid4().hex[:8]
            desk=run.svc.CreateDesktop(label,0,run.con.MAXIMUM_ALLOWED,None)
            c=run.Client(app,root,False,desktop=(label,desk))
            try:
                start()
                confirm('HMNSFW V4')
                report['default']=c.info(SWITCH)
                assert not c.toggle_state(SWITCH)['isOn']
                c.toggle(SWITCH)
                assert abs(float(c.req('value',STRENGTH)['value'])-.8)<.001
                c.shot(out/'panel.png')
                assert edit(V4)=='HMNSFW V4'
                time.sleep(.6)  # Wait for the editor to finish scrolling into view.
                c.shot(out/'editor.png')
                c.set_value('VideoLoraAlias','纸船自定义')
                inside = c.req('studio-surface', 'VideoLoraAlias')
                assert inside['adapter'] and inside['lora'] and inside['parameters'], inside
                outside = c.req('studio-surface', 'VideoLayoutRoot')
                assert outside['parameters'] and not outside['lora'], outside
                confirm('HMNSFW V4')
                assert edit(V4) == '纸船自定义'
                report['temporaryFold'] = dict(inside=inside, outside=outside, restored=True)
                c.click('VideoLoraSave')
                confirm('纸船自定义')
                assert c.toggle_state(SWITCH)['isOn']
                assert edit(V4)=='纸船自定义'
                c.set_value('VideoLoraAlias','不应保存')
                c.req('studio-surface','VideoLayoutRoot')
                assert edit(V4) == '不应保存'
                c.click('VideoLoraCancel')
                assert edit(V4) == '纸船自定义'
                c.click('VideoLoraCancel')
                confirm('纸船自定义')
                if not actual:
                    other=root/'h3/models/loras'/OTHER
                    sample(other,'minimax_h3')
                    edit(V4)
                    c.popup_select('VideoLoraFiles',OTHER)
                    assert c.req('value','VideoLoraPath')['value']==OTHER
                    c.click('VideoLoraSave')
                    confirm('Paper Waves V2')
                    c.set_value(STRENGTH,'0.65')
                    c.click('SaveVideoGenerationPresetButton')
                    c.set_value('VideoGenerationPresetName','Local LoRA')
                    c.req('dialog-choice','primary')
                    saved,_=_wait_for_saved_preset(root/'local-chat/data/video-generation-presets.json','Local LoRA',864,480)
                    assert saved['Overrides']['LoraFileName']==OTHER,saved
                    c.click('ResetVideoJobParametersButton')
                    confirm('纸船自定义')
                    c.select('VideoGenerationPresetPicker',saved['Id'])
                    confirm('Paper Waves V2')
                    assert abs(float(c.req('value',STRENGTH)['value'])-.65)<.001
                    report['preset']=saved['Overrides']
                normal_close(c)
                start(True)
                if not actual:
                    confirm('Paper Waves V2')
                    other=root/'h3/models/loras'/OTHER
                    moved=other.with_suffix('.moved')
                    other.rename(moved)
                    c.click('VideoLoraEdit')
                    end=time.monotonic()+5
                    while OTHER not in c.req('value','VideoLoraPath')['value']:
                        if time.monotonic()>=end: raise AssertionError('Missing-file message must identify the selection')
                        time.sleep(.1)
                    assert not c.info('VideoLoraSave')['enabled']
                    report['missing']=c.req('value','VideoLoraPath')['value']
                    c.click('VideoLoraCancel')
                    moved.rename(other)
                    assert edit(OTHER)=='Paper Waves V2'
                    c.popup_select('VideoLoraFiles',V4)
                    c.click('VideoLoraSave')
                confirm('纸船自定义')
                assert edit(V4)=='纸船自定义'
                c.click('VideoLoraAuto')
                assert c.req('value','VideoLoraAlias')['value']=='HMNSFW V4'
                c.click('VideoLoraSave')
                confirm('HMNSFW V4')
                assert not run.get(root/'local-chat/data/video-lora-names.json')
                report['auto']=c.info(SWITCH)
                report['status']='PASS'
            finally:
                c.stop()
                run.close_desktop(desk)
    except Exception:
        report['failure']=traceback.format_exc()
        raise
    finally:
        run.put(out/'receipt.json',report)
    print('PASS',report['window'],report['auto'],report.get('preset',{}).get('LoraFileName'))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--exe',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--actual',type=Path)
    parser.add_argument('--lang',default='zh-CN')
    parser.add_argument('--width',type=int,default=1180)
    a=parser.parse_args()
    check(a.exe,a.out,a.actual,a.lang,a.width)
