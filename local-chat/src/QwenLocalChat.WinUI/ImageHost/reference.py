"""Ordered image conditioning and protected local edits for the installed Local AI runtime."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps
import psutil
import win32api
import win32job

VISION = 'mmproj-Qwen3VL-8B-Instruct-F16.gguf'
VISION_HASH = 'ca524100ebf825c9a870db1c580d03879e0da0ab2541697e2458e64891cf9d38'


def digest(path):
    with path.open('rb') as src:
        return hashlib.file_digest(src, 'sha256').hexdigest()


def require(ok, message='无法核实模型收到的图片、顺序或选区，未采用本次结果。'):
    if not ok:
        raise ValueError(message)


def verify_graph(dgl, log, count, local, prompt):
    # The verbose log reports token expansion. The PNG graph must independently
    # connect every input to both the text encoder and the diffusion predictor.
    import generate as gen
    require(gen._dgl_string(dgl, 'prompt').strip() == prompt.strip())
    require('enable llm vision' in log and 'vision disabled' not in log
            and any('loading 352/352 tensors from' in row and VISION in row for row in log.splitlines()))
    sections = [line.split("' to [[", 1) for line in log.splitlines() if "[V] parse '<|" in line]
    require(len(sections) == 1 and len(sections[0]) == 2)
    for part in sections[0]:
        require(part.count('<|image_pad|>') == count and
                re.findall(r'<image(\d+)><\|vision_start\|><\|image_pad\|><\|vision_end\|>', part)
                == [str(i + 1) for i in range(count)])
    main = re.search(r'(?m)^fn main\(([^)]*)\)\s*\{', dgl)
    require(main and VISION in dgl[main.end():])
    names = [s.strip() for s in main[1].split(',')]
    refs = ['reference_' + str(i) for i in range(count)]
    require(names == (['input_image', 'input_mask'] if local else []) + refs)
    body = ''.join(dgl[main.end():].split())
    require('media=[' + ','.join(n + '_pixels' for n in refs) + ']' in body)
    require('ref_latents=[' + ','.join('reference_latent_' + str(i) for i in range(count)) + ']' in body)
    for i, name in enumerate(refs):
        require(f'{name}_original=image::to_f32({name},' in body and
                f'{name}_pixels=tensor::interpolate({name}_original,' in body and
                f'reference_latent_{i}=vae_to_dit_latents(vae,vae_encode(vae,{name}_pixels,' in body)
    if local:
        require(all(s in body for s in ('source=fit_canvas(input_image,', 'vae_encode(vae,image::to_f32(source,',
                                        'tensor::grayscale(input_mask,', 'mask_latent=tensor::max_pool2d(mask_pixels,',
                                        'base=base,denoise_mask=mask_latent')))
    return names


def difference(left, right):
    channels = ImageChops.difference(left, right).split()
    diff = channels[0]
    for other in channels[1:]:
        diff = ImageChops.lighter(diff, other)
    return diff.point(lambda n: 255 if n else 0)


def compose(original, raw, mask, feather=2):
    # Softness is strictly inwards. Pixels outside the user's stencil are
    # copied from the original, including RGB under a transparent alpha.
    original, raw = original.convert('RGBA'), raw.convert('RGBA')
    require(mask.size == original.size == raw.size and mask.mode == 'L')
    # Keep `mask` binary for the generator and for the proof.  The softened
    # edge is clamped by that original stencil, therefore a zero-mask pixel is
    # copied bit-for-bit from the source even when feathering is requested.
    alpha = ImageChops.multiply(mask, mask.filter(ImageFilter.GaussianBlur(feather))) if feather else mask
    result = Image.composite(raw, original, alpha)
    outside = ImageOps.invert(mask)
    changed = difference(result, original)
    require(not ImageChops.multiply(changed, outside).getbbox(), '选区外有改动，已保留原图。')
    counts = dict(protected=mask.histogram()[0], changed=changed.histogram()[255],
                  rawOutside=ImageChops.multiply(difference(raw, original), outside).histogram()[255],
                  outsideChanged=0)
    require(counts['changed'] > 0, '选区内没有可见修改，请检查选区和参考。')
    return result, counts


def feather_pixels(area, size):
    value = area.get('feather')
    if value is None:  # Earlier clients always feathered two pixels inwards.
        return 2
    require(type(value) in (int, float) and 0 <= value <= .1, '边缘羽化无效。')
    return round(min(size) * value)


_MARKER_ERROR = '无法准确还原点选范围，请用画笔手动圈选。'


def _pixel_edge_boxes(poly, size):
    # Connected-color contours run along cell edges. Match ImageArea.LocalPixels:
    # left <= x + .5 < right, even when scaling from the 512px preview.
    events = {}
    previous = poly[-1]
    for point in poly:
        if previous['y'] != point['y']:
            require(previous['x'] == point['x'], _MARKER_ERROR)
            x = math.ceil(point['x'] * size[0] - .5)
            for end in (previous, point):
                y = math.ceil(end['y'] * size[1] - .5)
                events.setdefault(y, []).append(x)
        previous = point

    # Between consecutive rows of turns the vertical crossings are constant.
    # Pair them by parity, so a concave outline can have several spans per row.
    active = set()
    top = 0
    covered = False
    for bottom, changes in sorted(events.items()):
        xs = sorted(active)
        for left, right in zip(xs[::2], xs[1::2]):
            covered = True
            yield left, top, right, bottom
        for x in changes:
            active ^= {x}
        top = bottom
    require(covered, _MARKER_ERROR)


def make_mask(area, size):
    require(isinstance(area, dict) and type(area.get('protect', False)) is bool, '选区无效。')
    feather_pixels(area, size)
    polygons = area.get('polygons')
    excluded = area.get('excludedPolygons')
    if excluded is None:
        excluded = []
    require(isinstance(polygons, list) and 0 < len(polygons) <= 128, '请在原图上圈选要调整的范围。')
    require(isinstance(excluded, list) and len(excluded) <= 128, '扣除选区无效。')
    strokes = area.get('strokes')
    if strokes is None:
        strokes = ([dict(polygon=p, subtract=False) for p in polygons] +
                   [dict(polygon=p, subtract=True) for p in excluded])
    else:
        require(isinstance(strokes, list) and 0 < len(strokes) <= 256)
        require(all(isinstance(s, dict) and type(s.get('subtract')) is bool for s in strokes))
        require([s.get('polygon') for s in strokes if not s['subtract']] == polygons and
                [s.get('polygon') for s in strokes if s['subtract']] == excluded, '选区和笔画不一致，请重新圈选。')
    mask = Image.new('L', size, 0)
    draw = ImageDraw.Draw(mask)
    for stroke in strokes:
        poly = stroke.get('polygon')
        require(isinstance(poly, list) and 3 <= len(poly) <= 4096, '选区笔画无效。')
        for p in poly:
            require(isinstance(p, dict) and all(type(p.get(k)) in (int, float) and 0 <= p[k] <= 1
                                              for k in ('x', 'y')), '选区笔画超出原图。')
        fill = 0 if stroke['subtract'] else 255
        pixel_edges = stroke.get('pixelEdges', False)
        require(type(pixel_edges) is bool, _MARKER_ERROR)
        if pixel_edges:
            for box in _pixel_edge_boxes(poly, size):
                mask.paste(fill, box)
        else:
            points = [(round(p['x'] * (size[0]-1)), round(p['y'] * (size[1]-1))) for p in poly]
            draw.polygon(points, fill=fill)
    if area.get('protect'):
        mask = ImageOps.invert(mask)
    require(0 < mask.histogram()[255] < math.prod(size), '选区无效，请重新圈选。')
    return mask


def prepare_inputs(directory, dest, spec, size):
    require(dest.parent.name == 'generated-images' and re.fullmatch('[a-f0-9]{32}', dest.stem))
    refs = spec['references']
    require(isinstance(refs, list) and 1 <= len(refs) <= 4, '本机每次可接收 1 至 4 张不同的参考图。')
    source, area = spec.get('sourceId'), spec.get('area')
    require(not area or source)
    if source:
        require(re.fullmatch('[a-f0-9]{32}', source))
    for i, sha in enumerate(refs):
        require(re.fullmatch('[a-f0-9]{64}', sha))
        origin = (dest.with_name(source + '.png') if source and not i
                  else dest.parent.parent / 'image-materials' / (sha + '.png'))
        require(origin.is_file() and origin.resolve() == origin and origin.stat().st_size < 64*1024**2,
                f'参考图 {i+1} 不可用，请从素材中重新选择。')
        staged = directory / f'input-{i}.png'
        shutil.copyfile(origin, staged)
        require(digest(staged) == sha, f'参考图 {i+1} 与记录不符，未启动生成。')
        with Image.open(staged) as im:
            require(im.format == 'PNG' and im.width * im.height <= 16_777_216, '请先裁小这张参考图。')
            if i == 0 and area:
                require(im.size == size, '局部修改必须保留原画幅，请还原尺寸。')
            im.load()
    proof = dict(references=refs)
    if area:
        mask = make_mask(area, size)
        mask.convert('RGB').save(directory / 'mask.png')
        proof['maskSha256'] = digest(directory / 'mask.png')
        # Absence preserves the previous two-pixel transition for legacy JSON.
    return proof


def image_args(directory, proof, vision):
    args = ['--llm_vision', str(vision)]
    if 'maskSha256' in proof:
        require(digest(directory/'mask.png') == proof['maskSha256'])
        args += ['-i', str(directory/'input-0.png'), '--mask', str(directory/'mask.png'), '--strength', '1']
    for i, sha in enumerate(proof['references']):
        path = directory / f'input-{i}.png'
        require(digest(path) == sha)
        args += ['-r', str(path)]
    return args


def vision_path(gen):
    path = gen.MODEL_DIR / VISION
    require(path.is_file() and path.resolve() == path and path.stat().st_size == 1159029824,
            '未安装配套的视觉组件。请补齐组件，或移除图片只用文字生成。')
    return path


def worker(gen, folder):
    d = folder.resolve()
    require(win32job.IsProcessInJob(win32api.GetCurrentProcess(), None)
            and d.parent == gen.WORK and d.name.startswith('reference-'))
    c = gen.read(d / 'settings.json')
    paths = gen.files()
    args = gen.args_for(d, c['seed'], paths, c['width'], c['height'], c['steps'], c['cfg'], c['adapter'])
    vision = vision_path(gen)
    require(digest(vision) == VISION_HASH)
    args += image_args(d, c, vision)
    env = dict(os.environ, TMP=str(d), TEMP=str(d), VK_DRIVER_FILES=str(gen.driver()))
    with (d/'runtime.log').open('xb') as log:
        return subprocess.run(args, cwd=d, env=env, stdin=subprocess.DEVNULL, stdout=log,
                              stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW).returncode


def clear_cancelled(work):
    # Do not remove user output, live jobs, links or unknown files.
    known = {'settings.json','prompt.txt','runtime.log','image.png','mask.png','final.png'}
    known.update('input-%d.png' % i for i in range(4))
    for d in work.glob('reference-*'):
        m = re.fullmatch(r'reference-(\d{1,10})-[a-z0-9_]{8}', d.name)
        if not m or int(m[1]) >= 2**31 or psutil.pid_exists(int(m[1])):
            continue
        try:
            if not d.is_dir() or d.resolve() != d:
                continue
            items = list(d.iterdir())
            if all(p.name in known and p.resolve() == p and p.is_file() for p in items):
                for p in items:
                    p.unlink()
                d.rmdir()
        except OSError:
            continue


def render(gen, request):
    start = time.monotonic()
    request_hash = digest(request)
    text, dest, seed, width, height, steps, cfg, adapter = gen.request(request)
    spec = gen.read(request)['conditioning']
    require(request_hash == digest(request))
    gen.emit('progress', message='正在核对参考图和视觉组件')
    paths = gen.files()
    vision = vision_path(gen)
    gen.driver()
    dest.parent.mkdir(parents=True, exist_ok=True)
    require(shutil.disk_usage(dest.parent).free > 128*1024**2 and shutil.disk_usage(gen.ROOT).free > 512*1024**2,
            '磁盘空间不足，请先释放空间。')
    gen.WORK.mkdir(exist_ok=True)
    require(gen.WORK.resolve() == gen.WORK)
    clear_cancelled(gen.WORK)
    step = os.environ.get('LOCAL_AI_IMAGE_GUARD_STEP')
    with tempfile.TemporaryDirectory(prefix=f'reference-{os.getpid()}-', dir=gen.WORK) as tmp:
        d = Path(tmp)
        proof = prepare_inputs(d, dest, spec, (width,height))
        count = len(proof['references'])
        local = 'maskSha256' in proof
        if local:
            require(not any(dest.with_suffix(s).exists() for s in ('.mask.png','.raw.png')), '保留文件已存在，请新建任务。')
        # Per-process only. The existing supervisor is shared with text-to-image;
        # private acceptance runs retain its one-stage lock and release receipt.
        gen.BUDGET = dict(ram=2688 if count <= 2 else 3456, commit=14336 if count <= 2 else 16384, vram=6400)
        gen.available()
        prompt = text if adapter == 'none' else text + '\n<lora:' + paths[adapter].stem + ':1.0>'
        (d/'prompt.txt').write_bytes(prompt.encode('utf8'))
        config = dict(seed=seed,width=width,height=height,steps=steps,cfg=cfg,adapter=adapter)
        (d/'settings.json').write_text(json.dumps({**config, **proof}),encoding='ascii')
        cmd = [sys.executable, '-E', '-B', '-X', 'utf8', str(Path(__file__).resolve()),
               '--engine', str(gen.ROOT), '--worker', str(d)]
        stop = Event()
        watch = Thread(target=gen.progress,args=(d/'runtime.log',stop,steps),daemon=True)
        watch.start()
        try:
            result = gen.supervise(cmd, step)
        finally:
            stop.set()
            watch.join(2)
        if step:
            receipt = dest.with_suffix('.request.integration.json')
            evidence = dict(guard=result,parameters=config,model=gen.PROFILE,inputs=proof.copy(),
                            prompt_sha256=hashlib.sha256(text.encode()).hexdigest())
            receipt.write_text(json.dumps(evidence,ensure_ascii=False,indent=2), encoding='utf8')
        if result['status'] != 'ok' or not result['released']:
            raise ValueError(gen.explain(result['reason'],result.get('trigger',result.get('before',{}))))
        log = (d/'runtime.log').read_text(encoding='utf8',errors='replace')
        lora = gen.verified_log(log,paths,steps,adapter)
        raw = d/'image.png'
        sha = gen.verified_png(raw,width,height,paths,seed,steps,cfg,adapter)
        with Image.open(raw) as actual:
            names = verify_graph(actual.info['dgl'],log,count,local,text)
        image_args(d, proof, vision)
        proof.update(requestSha256=request_hash, visionSha256=VISION_HASH)
        final = raw
        if local:
            gen.emit('progress', message='正在合回选区并核对保护区')
            with Image.open(d/'input-0.png') as base, Image.open(raw) as output, Image.open(d/'mask.png') as m:
                merged, counts = compose(base, output, m.convert('L'), feather_pixels(spec['area'], base.size))
            final = d/'final.png'
            merged.save(final)
            with Image.open(final) as decoded:
                require(merged.tobytes() == decoded.convert('RGBA').tobytes(), '合成图未能无损保存。')
            proof.update(**counts, rawSha256=sha)
            gen.publish(raw,dest.with_suffix('.raw.png'),sha)
            gen.publish(d/'mask.png',dest.with_suffix('.mask.png'),proof['maskSha256'])
            sha = digest(final)
        require(request_hash == digest(request))
        gen.publish(final,dest,sha)
        elapsed = round(time.monotonic()-start,3)
        if step:
            evidence.update(sha256=sha,elapsed=elapsed,lora=lora,conditioning=proof,graphInputs=names,
                            stats=[row[:380] for row in log.splitlines() if any(x in row for x in
                                   ('enable llm vision','loading 352/352 tensors','sampling started:',
                                    'LoRA tensors have been applied','completed in','1/1 images saved'))])
            receipt.write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf8')
    gen.emit('done',output=str(dest),elapsed=elapsed,sha256=sha,lora=lora,conditioning=proof,**config)


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('--engine', required=True, type=Path)
    task = parser.add_mutually_exclusive_group(required=True)
    task.add_argument('--request', type=Path)
    task.add_argument('--worker', type=Path)
    options = parser.parse_args()
    sys.path.insert(0,str(options.engine.resolve(strict=True)))
    import generate as gen
    try:
        if options.worker:
            return worker(gen,options.worker)
        render(gen, options.request)
        return 0
    except (gen.Rejected, ValueError) as exc:
        message = str(exc)
    except Exception as exc:
        message = '生图组件或输入不完整，未采用结果。(' + type(exc).__name__ + ')'
    if not options.worker:
        gen.emit('error',message=message)
    return 1


if __name__ == '__main__':
    sys.exit(main())
