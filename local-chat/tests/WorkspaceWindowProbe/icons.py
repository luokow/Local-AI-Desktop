"""Check in-app icons through an isolated instance of the registered package."""
from pathlib import Path
import argparse
from PIL import Image, ImageDraw
from brand_pixels import compare
import tempfile
import time
import traceback
import run
import theme_pairs
import style_library


def choose_local_file(client, path):
    gui, con = run.gui, run.con
    for _ in range(100):
        for window in client.desk.EnumDesktopWindows():
            if gui.GetClassName(window) != '#32770' or not gui.IsWindowVisible(window):
                continue
            edits = []
            def find_name(hwnd, fields):
                if gui.GetClassName(hwnd) == 'Edit' and gui.IsWindowVisible(hwnd):
                    fields.append(hwnd)
            gui.EnumChildWindows(window, find_name, edits)
            target = next((e for e in edits if gui.GetClassName(gui.GetParent(e)) == 'ComboBox'), None)
            if target:
                gui.SendMessage(target, con.WM_SETTEXT, 0, str(path))
                gui.PostMessage(gui.GetDlgItem(window, 1), con.BM_CLICK, 0, 0)
                return
        time.sleep(.1)
    raise RuntimeError('Native file chooser was unavailable')


def inspect(exe, out, receipt, root):
    deskname = 'IconQA' + run.uuid.uuid4().hex[:8]
    desk = run.svc.CreateDesktop(deskname, 0, run.con.MAXIMUM_ALLOWED, None)
    client = run.Client(exe, root, False, desktop=(deskname, desk))
    data = root / 'local-chat' / 'data'
    config = data / 'appearance.json'
    source = root / '自选图标.png'
    steps = receipt['steps']

    def open_appearance():
        client.click('SettingsButton')
        client.click('AppearanceSettingsSectionItem')

    assets = {path.stem[5:]:Image.open(path).convert('RGBA') for path in (exe.parent/'Assets').glob('Brand*.png')}
    matches = receipt['visibleIcons'] = {}
    def verify_home(name, expected, reject=()):
        frame = client.req('rects')
        box = frame['bounds']['BrandIconImage']
        scale = frame['scale']
        path = out / name
        deadline = time.monotonic() + 3
        while True:
            client.shot(path)
            screen = Image.open(path).convert('RGB')
            result = compare(screen, expected, box, scale)
            if result['matched']:break
            if time.monotonic() > deadline:
                raise ValueError(f'{name}: rendered icon does not match selected image: {result}')
            time.sleep(.12)
        # Would this check also accept a different theme or a stale selection?
        for wrong in reject:
            if compare(screen, wrong, box, scale)['matched']:
                raise ValueError(f'{name}: rendered icon also matches another selection')
        matches[name] = dict(**result, rejectedAlternatives=len(reject), box=box, scale=scale)

    def take_home(name, expected, reject=()):
        client.click('CloseSettingsButton')
        verify_home(name, expected, reject)
        open_appearance()

    def inspect_palette_motifs(key, frame, screenshot):
        scale = frame['scale']
        stats = {}
        for identifier in ('BrandIconImage', 'ChapterArtwork'):
            box = frame['bounds'][identifier]
            x, y, w, h = (round(box[k] * scale) for k in ('x','y','w','h'))
            region = screenshot.crop((x+2, y+2, x+w-2, y+h-2))
            total = region.width * region.height
            histogram = region.getcolors(total)
            if key == 'Tempo':
                green = sum(n for n,(r,g,b) in histogram if g > 125 and g-r > 65 and g-b > 40)
                sleeve = sum(n for n,(r,g,b) in histogram if min(r,g,b) > 110 and max(r,g,b)-min(r,g,b) < 52)
                assert min(green, sleeve) > total * .004, f'{key}/{identifier}: green record label or light sleeve is missing'
                stats[identifier] = dict(greenPixels=green, sleevePixels=sleeve)
            else:
                neutral = sum(n for n,c in histogram if max(c)-min(c) <= 2)
                assert neutral >= total*.99, f'{key}/{identifier}: the artwork or mark has a color cast'
                stats[identifier] = dict(grayPixels=neutral)
        receipt.setdefault('paletteMotifs', {})[key] = stats

    try:
        client.start()
        client.resize(960, 740)
        open_appearance()
        client.shot(out / 'theme-picker.png')
        bounds=client.req('rects')['bounds']
        keys={id.removeprefix('AppearancePreset') for id in bounds if id.startswith('AppearancePreset')}
        required={key.capitalize() for key in theme_pairs.load_pairs()}
        assert required.issubset(keys) and keys==set(assets), f'Theme choices {keys} and installed icon files {set(assets)} differ'
        for key in sorted(keys-{'Orbit'})+['Orbit']:
            client.click('AppearancePreset'+key)
            prefs = run.get(config)
            assert prefs['IconId'] == prefs['ArtworkId'] == key[0].lower()+key[1:], (key, prefs)
            name = 'theme-'+key.lower()+'.png'
            client.click('CloseSettingsButton')
            verify_home(name, assets[key], [assets[k] for k in keys if k!=key])
            if key in ('Tempo', 'Monotype'):
                with Image.open(out / name) as image:
                    inspect_palette_motifs(key, client.req('rects'), image.convert('RGB'))
            open_appearance()
            steps.append('theme-'+key.lower())

        # Non-square user image with transparency, both shapes are distinct from any preset.
        custom=Image.new('RGBA',(156,84),(0,0,0,0))
        draw=ImageDraw.Draw(custom)
        draw.rounded_rectangle((8,13,94,71),radius=13,fill='#ed679f')
        draw.ellipse((98,4,149,55),fill='#48efce')
        custom.save(source)
        client.click('AppearanceImportIconButton')
        choose_local_file(client, source)
        for _ in range(100):
            prefs = run.get(config)
            if prefs.get('IconLibrary'):
                break
            time.sleep(.1)
        else:
            raise RuntimeError('Imported icon missing from managed library')
        icon = prefs['IconLibrary'][-1]
        cached = data / 'appearance-icon' / icon['FileName']
        assert cached.is_file() and prefs['IconId'] == icon['Id'], prefs
        assert prefs['ArtworkId'] == prefs['PaletteId'] == 'orbit', prefs
        steps.extend(['native-upload', 'independent-artwork-and-colors'])
        take_home('uploaded-icon-home.png',custom,list(assets.values()))
        client.click('AppearanceFollowThemeIconButton')
        assert run.get(config)['IconId']=='orbit'
        take_home('follow-theme-home.png',assets['Orbit'],[custom])
        steps.append('restore-theme-icon')
        client.expand('AppearanceIconLibraryExpander')
        client.click('AppearanceIcon_'+icon['Id'])
        assert run.get(config)['IconId']==icon['Id']
        steps.append('reselect-imported-icon')
        client.expand('AppearanceStyleManagerExpander')
        client.click('AppearanceNewStyleButton')
        client.set_value('AppearanceStyleName', '图标搭配')
        client.click('AppearanceSaveStyleButton')
        saved = run.get(config)['Saved'][-1]
        assert saved['IconId'] == icon['Id'], saved
        client.click('AppearancePresetPine')
        client.click('AppearanceManageStyle_' + saved['Id'])
        assert run.get(config)['IconId'] == icon['Id']
        take_home('reapplied-icon-home.png',custom,list(assets.values()))
        steps.append('named-save-and-restore')

        source.unlink()
        client.stop()
        client.start()
        client.resize(960, 740)
        prefs = run.get(config)
        assert prefs['IconId'] == icon['Id'] and cached.is_file()
        assert prefs['ArtworkId'] == 'orbit' and prefs['PaletteId'] == saved['Id']
        verify_home('restart-icon-home.png',custom,list(assets.values()))
        steps.append('restart-after-removing-source')
        style_library.inspect(client, config, out, receipt, open_appearance)
    finally:
        client.stop()
        desk.CloseDesktop()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--exe', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = dict(status='RUNNING', steps=[], sha256=run.sha(args.exe))
    run.put(args.out / 'receipt.json', receipt)
    try:
        with tempfile.TemporaryDirectory(prefix='localai-icons-', ignore_cleanup_errors=True) as tmp:
            inspect(args.exe, args.out, receipt, Path(tmp))
        assert receipt['sha256'] == run.sha(args.exe)
        failures = theme_pairs.errors(receipt, args.out)
        if failures:
            raise ValueError("\n".join(failures))
        receipt['status'] = 'PASS'
    except Exception:
        receipt.update(status='FAIL', exception=traceback.format_exc())
    finally:
        run.put(args.out / 'receipt.json', receipt)


if __name__ == '__main__':
    main()
