"""Exercise real, independent popup hosts on the private desktop. No model or user data."""
import argparse
from pathlib import Path
import shutil
import tempfile
from collections import Counter

from PIL import Image
import run
from footer_actions import wait_until
from operations import wait_for_workspace

# Independent references from the existing parameter pane, primary command and the explicit custom fixture.
SAMPLES = {
    "orbit": ("#2B2E42", "#BDACEB", 980, 14),
    "pine": ("#FFFEFA", "#24624F", 535, 14),
    "custom": ("#FCF9F5", "#B34279", 460, 22),
}


def check_dialog_surface(client, *, preview):
    """Private window hit test + the actual dismissal decision, never a Close-button proxy."""
    wait_until(client, lambda: client.req("dialog-surface", "count")["count"] == 1)
    card = client.req("dialog-surface", "card")
    assert card["adapter"] and card["inHost"] and not card["outsideCard"] and card["inside"] and not card["dismissed"], card
    backdrop = client.req("dialog-surface", "backdrop")
    assert backdrop["adapter"] and backdrop["inHost"] and backdrop["outsideCard"] and not backdrop["inside"], backdrop
    # WinUI can host the dimming rectangle outside a modal dialog. A preview
    # must own a real target. A protected form may have no XAML hit there.
    if preview:
        assert backdrop["hit"] in ("SmokeLayerBackground", "LayoutRoot", "Container"), backdrop
    else:
        assert backdrop["hit"] in (None, "SmokeLayerBackground", "LayoutRoot", "Container"), backdrop
    assert backdrop["dismissed"] is preview, backdrop
    wait_until(client, lambda: client.req("dialog-surface", "count")["count"] == (0 if preview else 1))
    return {"inside": card, "outside": backdrop, "method": "WinUI hit-test and dismissal adapter"}


def inspect(client, out, name, kind):
    if kind == 'FlyoutPresenter':
        record = client.req("flyout-surface")
        return record
    details = client.req("capture-overlay", kind)
    file = out / (name + ".png")
    shutil.copyfile(client.dir / 'frame.png', file)
    with Image.open(file) as raw:
        image = raw.convert("RGB")
    sx, sy = image.width / details["width"], image.height / details["height"]
    # ContentDialog includes empty space beyond the centered dialog.
    colors = Counter({c:n for n,c in image.getcolors(image.width*image.height)})
    colors.pop((0, 0, 0), None)
    details["fields"] = {"#%02X%02X%02X" % rgb: count for rgb, count in colors.most_common(8)}
    details["area"] = sum(colors.values())
    for b in details['actions']:
        rect = (round(sx * b['x']), round(sy * b['y']), round(sx * (b['x'] + b['w'])), round(sy * (b['y'] + b['h'])))
        b['fill'] = "#%02X%02X%02X" % max(image.crop(rect).getcolors(image.width*image.height))[1]
    return details


def errors(results):
    issues = []
    for theme, (paper, accent, _, size) in SAMPLES.items():
        for name in ('menu', 'info', 'storyboard', 'sample', 'preset', 'safe'):
            key = theme + '-' + name
            record = results.get(key, {})
            if name == 'info':
                if record.get('color') != paper or not record.get('width') or not record.get('height'):
                    issues.append(f'{key}: expected rendered border {paper}, got {record}')
                continue
            if not record or not record.get('area') or record['fields'].get(paper, 0) < .18 * record['area']:
                issues.append(f'{key}: missing themed surface {paper}')
            if name != 'menu' and record.get('theme') != ('Dark' if theme == 'orbit' else 'Light'):
                issues.append(f"{key}: dialog did not follow owner theme")
            if name == 'menu':
                if record.get('itemSize') != size:
                    issues.append(f"{key}: menu item size {record.get('itemSize')} expected {size}")
                continue
            if record.get('fieldSize') != size:
                issues.append(f"{key}: editor size {record.get('fieldSize')} expected {size}")
            buttons = {b['id']: b for b in record.get('actions', [])}
            expected = {'PrimaryButton':accent, 'CloseButton':paper}
            default = {'preset':'Primary', 'safe':'Close'}.get(name, 'None')
            if record.get('defaultButton') != default:
                issues.append(f"{key}: expected Enter to use {default}")
            if name in ('sample', 'safe'):
                expected['SecondaryButton'] = paper
            if name == 'safe':
                expected.update(PrimaryButton=paper, CloseButton=accent)
            # Both shared action styles reserve 40 DIP. Compare independently
            # of palette: a system fallback can have a matching accent colour.
            if any(b.get('h', 0) < 39.99 for b in buttons.values()):
                issues.append(f'{key}: command height below 40 DIP')
            if len({round(b['h']) for b in buttons.values()}) != 1:
                issues.append(f"{key}: inconsistent command heights")
            for action, color in expected.items():
                b = buttons.get(action, {})
                if b.get('clipped', True) or b.get('fill') != color or b.get('size') != size or not b.get('focus') or not b.get('enabled'):
                    issues.append(f'{key}: {action} expected {color} at {size}, got {b}')
                elif min(b['x'],b['y']) < -1 or b['x'] + b['w'] > record['width'] + 1 or b['y'] + b['h'] > record['height'] + 1:
                    issues.append(f'{key}: clipped {action}')
            if record.get('cancelled') is not True:
                issues.append(f'{key}: draft after cancel')
    return issues


def enter_video_studio(client):
    """Reach editor-only controls through the same landing action as a user."""
    bounds = client.req('rects')['bounds']
    if 'VideoJobParametersExpander' in bounds:
        return
    if 'BeginVideoStudio' not in bounds:
        raise AssertionError('video landing did not expose BeginVideoStudio')
    client.click('BeginVideoStudio')
    wait_until(client, lambda: 'VideoJobParametersExpander' in client.req('interactive-rects')['bounds'])


def check(exe, out, desktop=None):
    results = {}
    out.mkdir(parents=True, exist_ok=True)
    for theme, (_, _, width, size) in SAMPLES.items():
        with tempfile.TemporaryDirectory(prefix="localai-overlay-", ignore_cleanup_errors=True) as temp:
            client = run.Client(exe, Path(temp), False, desktop=desktop)
            def setup(root):
                data = root / 'local-chat/data'
                run.put(data/'reading-layout.json', {'UiFontSize':size})
                run.put(data/'appearance.json',dict(PaletteId=theme, ArtworkId='pine',
                    CustomColors=dict(Rail='#2F2738', Canvas='#F7F1E6', Accent='#B34279')))
            try:
                client.start(configure=setup)
                wait_for_workspace(client)
                client.resize(980, 760)
                for name, key, kind in (('menu','MoreActionsButton','MenuFlyoutPresenter'),
                                        ('info','ChatInputInfoButton','FlyoutPresenter')):
                    client.click(key)
                    wait_until(client, lambda: any(p['isOpen'] and p['text'] for p in client.req("open-tooltips")['popups']))
                    results[theme+'-'+name] = inspect(client, out, theme+'-'+name, kind)
                    client.req('close-flyout',key)
                    wait_until(client, lambda: not any(p['isOpen'] and p['text'] for p in client.req("open-tooltips")['popups']))
                client.click('VideoModeItem')
                enter_video_studio(client)
                client.click('VideoJobParametersExpander')
                client.click('SaveVideoGenerationPresetButton')
                wait_until(client, lambda: 'VideoGenerationPresetName' in client.req('interactive-rects')['bounds'])
                key = theme+'-preset'
                empty = client.req("capture-overlay", "ContentDialog")["actions"]
                assert not next(a for a in empty if a['id']=='PrimaryButton')['enabled'], empty
                client.set_value("VideoGenerationPresetName", "独立主题检查")
                results[key] = inspect(client, out, key, 'ContentDialog')
                assert next(a for a in results[key]['actions'] if a['id']=='PrimaryButton')['enabled']
                results[key]['blankBlocked'] = True
                results[key]['protected'] = check_dialog_surface(client, preview=False)
                assert client.req("value", "VideoGenerationPresetName")["value"] == "独立主题检查"
                results[key]['cancelled'] = client.req("dialog-choice", "cancel")['result'] == 'None'
                wait_until(client, lambda: 'VideoGenerationPresetName' not in client.req('interactive-rects')['bounds'])
                client.click('CloseVideoJobParametersButton')
                prompt = '做一个18秒的视频，第一镜小猫看向窗外，第二镜小猫走到门边，第三镜小猫推开门。'
                client.set_value('VideoPromptInput',prompt)
                wait_until(client, lambda: 'VideoShotPreviewButton' in client.req('rects')['bounds'])
                client.resize(width, 760)
                client.click('VideoShotPreviewButton')
                wait_until(client, lambda: 'VideoStoryboardAction_1' in client.req('interactive-rects')['bounds'])
                key = theme+'-storyboard'
                results[key] = inspect(client, out, key, 'ContentDialog')
                client.req("dialog-choice", "cancel")
                wait_until(client, lambda: 'VideoStoryboardAction_1' not in client.req('interactive-rects')['bounds'])
                results[key]['cancelled'] = client.req("value", "VideoPromptInput")['value'] == prompt
                for mode in ('sample', 'safe'):
                    client.req("sample-dialog", mode)
                    wait_until(client, lambda: 'IndependentDraft' in client.req('interactive-rects')['bounds'])
                    key = theme+'-'+mode
                    results[key] = inspect(client, out, key, 'ContentDialog')
                    results[key]['cancelled'] = client.req("dialog-choice", "cancel")['result'] == 'None'
                    wait_until(client, lambda: 'IndependentDraft' not in client.req('interactive-rects')['bounds'])
            finally:
                client.stop()
                run.put(out/'observations.json', results)
    return results


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--exe', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    results = check(args.exe, args.out)
    failures = errors(results)
    run.put(args.out/'receipt.json', dict(sha256=run.sha(args.exe), errors=failures, samples=results))
    if failures:
        raise SystemExit('\n'.join(failures))
    print('PASS', len(results))
