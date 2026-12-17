"""Real-files oracle for a muxed film. Uses H3 Python offline, no server or playback."""
import argparse
import hashlib
import json
import runpy
import time
import wave
from pathlib import Path

import av
import numpy as np


def sha(file):
    with Path(file).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def probe(path, picks=()):
    with av.open(str(path)) as c:
        video = c.streams.video[0]
        sound = c.streams.audio[0] if c.streams.audio else None
        pts, samples = [], {}
        for index, frame in enumerate(c.decode(video=0)):
            pts.append(float(frame.pts * frame.time_base))
            if index in picks:
                samples[index] = frame.to_ndarray(format='rgb24')
        assert pts and pts[0] == 0 and all(a < b for a, b in zip(pts, pts[1:]))
        return dict(width=video.width, height=video.height, frames=len(pts), fps=float(video.average_rate),
                    video=float(video.duration * video.time_base),
                    audio=float(sound.duration * sound.time_base) if sound else None), samples


def exercise(args):
    run = runpy.run_path(str(args.worker))['run']
    first, second = map(str, (args.first.resolve(), args.second.resolve()))
    before = [sha(first), sha(second)]
    args.out.mkdir(parents=True, exist_ok=False)
    choose = runpy.run_path(str(args.worker))['choose_reference']
    anchor = args.out / 'identity.png'
    detail = choose(dict(path=first, seconds=3), str(anchor))
    from PIL import Image
    assert 0 < detail['frameIndex'] < 72 and .45 <= detail['frameSeconds'] <= 2.4
    assert detail['sha256'] == sha(anchor)
    _, actual = probe(first,[detail['frameIndex']])
    assert np.array_equal(actual[detail['frameIndex']],np.asarray(Image.open(anchor)))
    try:
        choose(dict(path=second,seconds=2),str(anchor))
        raise AssertionError("Overwrote an existing picture")
    except FileExistsError:
        assert detail['sha256']==sha(anchor)
    result = args.out / 'film.mp4'
    request = dict(sources=[dict(path=first, seconds=3), dict(path=second, seconds=2)],
                   finish=dict(), voices=[], fps=24)
    start = time.monotonic()
    saved = run(first, str(result), request)
    metrics, samples = probe(result, [0, 71, 72, 119])
    assert metrics['video'] == 5 and metrics['frames'] == 120 and metrics['fps'] == 24, metrics
    assert metrics['audio'] and abs(metrics['audio'] - 5) < .025, metrics
    assert [sha(first), sha(second)] == before, "A source was overwritten"
    assert saved['frames'] == 120 and saved['boundaries'] == [72, 120], saved
    # Two different pixel dimensions. Compare the centre against the source, not the letterbox.
    errors = []
    for path, src, dst in [(first, 0, 0), (first, 71, 71), (second, 0, 72), (second, 47, 119)]:
        _, original = probe(path, [src])
        from PIL import Image, ImageOps
        base = ImageOps.pad(Image.fromarray(original[src]), (metrics['width'], metrics['height']), color='black')
        errors.append(round(float(np.abs(np.asarray(base, dtype=float) - samples[dst]).mean()), 3))
    assert max(errors) < 12, errors
    assert sha(first) == before[0]
    existing = sha(result)
    try:
        run(first, str(result), request)
    except FileExistsError:
        pass
    else:
        raise AssertionError('Must refuse to overwrite an existing export')
    assert sha(result) == existing
    if args.effects:
        # Known independent vocal windows. Three notes separated by silence are checked
        # AFTER the AAC encode, not inferred from cue metadata.
        for i, hz in enumerate((440, 660, 880)):
            with wave.open(str(args.out / f'note{i}.wav'), 'wb') as w:
                w.setparams((1, 2, 24000, 0, 'NONE', ''))
                w.writeframes((np.sin(2*np.pi*hz*np.arange(12000)/24000)*16000).astype('<i2').tobytes())
        layers = dict(request, finish=dict(sourceGain=0, voiceGain=1, musicGain=.1,
                        musicPath=str((args.out/'note2.wav').resolve())),
                      voices=[dict(path=str((args.out/f'note{i}.wav').resolve()), start=start, end=start+1)
                              for i, start in enumerate((.25, 3.25))],
                      subtitles=[dict(text='第一幕  风吹过小船', start=.25, end=1.25),
                                 dict(text='第二幕  The path home', start=3.25, end=4.25)])
        post = args.out / 'with-layers.mp4'
        summary = run(first, str(post), layers)
        _, plain = probe(result, [0, 12, 77, 90, 118])
        met, painted = probe(post, list(plain))
        amounts = {i: int((np.abs(plain[i].astype(float)-painted[i])>52).sum()) for i in plain}
        assert min(amounts[12], amounts[90])>150 and max(amounts[0],amounts[77],amounts[118])<100, amounts
        with av.open(str(post)) as c:
            sound=c.streams.audio[0]
            rate=sound.rate
            wav=np.concatenate([f.to_ndarray()[0] for f in c.decode(audio=0)])
        found=[]
        for time_at, expected in ((.05,880),(.3,440),(.56,440),(1.5,880),(3.05,880),(3.35,660),(3.57,660),(4.6,880)):
            region=wav[round(time_at*rate):round((time_at+.1)*rate)]
            peak=int(np.argmax(abs(np.fft.rfft(region)))*10)
            found.append(peak)
            assert peak==expected, (time_at,peak,expected)
        assert met['frames']==120 and abs(met['audio']-5)<.025
        report_effects=dict(pixels=amounts, peaks=found, saved=summary)
        (args.out / 'layers.json').write_text(json.dumps(report_effects,indent=2),encoding='utf8')
    report = dict(status='PASS', sources=before, metrics=metrics, output=existing, meanAbsoluteErrors=errors,
                  receipt=saved, elapsed=time.monotonic()-start)
    # Whole H3 takes often have 124 frames at 24 Hz. A millisecond movie clock truncates 16 audio
    # samples on the pair even though a test using only whole seconds appears to pass.
    original,_ = probe(first)
    if abs(original['fps']-24)<.001:
        whole = args.out/'whole.mp4'
        combined = run(first,str(whole),dict(sources=[dict(path=first),dict(path=first)],finish={},fps=0))
        info,_ = probe(whole)
        assert info['frames']==2*original['frames']
        assert abs(info['video']-info['frames']/24) < 1/48000
        if original['audio']: assert abs(info['audio']-info['frames']/24) <= 1/48000
        report['whole'] = dict(info=info, receipt=combined)
    if args.interpolate or args.weights:
        change = dict(sources=[dict(path=first, seconds=1)], fps=24, finish=dict(frameRate=48, denoise=True))
        path = args.out/'motion.mp4'
        receipt = run(first, str(path), change)
        info, sample = probe(path, range(0,48))
        assert info['frames']==48 and info['video']==1 and abs(info['audio']-1)<.025, info
        count=sum(not np.array_equal(sample[i],sample[i-1]) and not np.array_equal(sample[i],sample[i+1])
                  for i in range(1,47,2))
        assert count>=15 and receipt.get('interpolation')=='minterpolate', (count,receipt)
        report['motion'] = dict(info=info, changedIntermediates=count)
    if args.weights:
        request = dict(sources=[dict(path=first, seconds=.25)], fps=24, finish=dict(upscale=True), weights=str(args.weights))
        path = args.out/'upscaled.mp4'
        up = run(first, str(path), request)
        info, sample = probe(path, [0])
        assert info['frames']==6 and info['width']==2*metrics['width'] and info['height']==2*metrics['height'], info
        assert up['upscaler']=='realesr-general-x4v3' and Path(up['weights']).samefile(args.weights)
        from PIL import Image
        lanczos = np.array(Image.fromarray(samples[0]).resize((info['width'],info['height']), Image.Resampling.LANCZOS))
        delta = float(np.mean(np.abs(sample[0].astype(float)-lanczos)))
        assert .1<delta<35, delta
        report['upscale']=dict(info=info, model=up['upscaler'], delta=delta, device=up['device'])
    (args.out / 'receipt.json').write_text(json.dumps(report, indent=2), encoding='utf8')
    print(json.dumps(report))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--effects', action='store_true')
    parser.add_argument('--interpolate', action='store_true')
    parser.add_argument('--weights', type=Path)
    for name in ('first', 'second', 'worker', 'out'):
        parser.add_argument('--'+name, type=Path, required=True)
    exercise(parser.parse_args())
