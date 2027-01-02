"""Embedded, local-only timeline processing. No model service, shell or network calls."""
import hashlib
from contextlib import ExitStack, nullcontext
import base64
import io
import math
import json
import os
import sys
import time
from fractions import Fraction
from itertools import islice

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

RATE = 48000


def media(path):
    if not os.path.isabs(path) or not os.path.isfile(path):
        raise ValueError("missing-source")
    return av.open(path, options={"protocol_whitelist": "file"})


def describe(clip):
    with media(clip["path"]) as c:
        stream = c.streams.video[0]
        if not stream.duration or not stream.width or not stream.height:
            raise ValueError("invalid-video")
        origin = (stream.start_time or 0) * stream.time_base
        duration = stream.duration * stream.time_base
        fps = stream.average_rate or stream.guessed_rate
        length = Fraction(str(clip.get("seconds") or duration))
        if not fps or length <= 0 or length > duration + 1 / fps:
            raise ValueError("short-source")
        return dict(clip, width=stream.width, height=stream.height, rate=fps, length=length,
                    origin=origin, audio=bool(c.streams.audio))


class SubjectProbe:
    """Local NanoDet-Plus. Sampled boxes are evidence of visibility, never an identity match."""
    labels = {"person": 0, "bicycle": 1, "car": 2, "boat": 8, "bird": 14, "cat": 15, "dog": 16, "horse": 17}
    weight_id = "4b82da9944b88577175ee23a459dce2e26e6e4be573def65b1055dc2d9720186"
    runtime_id = "3272caddb02d58c700d8cbc3243072532bca55143599e476e0a4e3851158eadc"

    @classmethod
    def optional(cls, request):
        root, label = request.get("detectorRoot"), request.get("subject")
        if not root or not os.path.isabs(root) or label not in cls.labels:
            return None
        try:
            return cls(root, label)
        except Exception:
            # A missing optional CPU runtime never blocks editing or starts a different model.
            return None

    def __init__(self, root, label):
        from pathlib import Path
        base = Path(root)
        weights = base / "object_detection_nanodet_2022nov.onnx"
        if weights.stat().st_size != 3800954 or hashlib.sha256(weights.read_bytes()).hexdigest() != self.weight_id:
            raise ValueError("invalid-detector")
        runtime = base / "cpu"
        index = (runtime / "files.json").read_bytes()
        if hashlib.sha256(index).hexdigest() != self.runtime_id:
            raise ValueError("invalid-runtime")
        hashes = json.loads(index)
        actual = {p.relative_to(runtime).as_posix() for p in runtime.rglob("*") if p.is_file()}
        if actual != (set(hashes) | {"files.json"}):
            raise ValueError("unexpected-runtime-file")
        for name, expected in hashes.items():
            with open(runtime/name, "rb") as f:
                if hashlib.file_digest(f,"sha256").hexdigest() != expected:
                    raise ValueError("invalid-runtime-file")
        sys.path.append(str(runtime))
        try:
            import onnxruntime as ort
        finally:
            sys.path.pop()
        options = ort.SessionOptions()
        options.log_severity_level = 3
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(weights), options, providers=["CPUExecutionProvider"])
        self.label = self.labels[label]

    def boxes(self, img):
        # COCO NanoDet-Plus 416, RGB letterbox. Match score and distance heads by grid size.
        w, h = img.size
        scale = 416/max(w,h)
        size = (max(1,round(w*scale)),max(1,round(h*scale)))
        ox, oy = (416-size[0])//2, (416-size[1])//2
        canvas = np.zeros((416,416,3),np.float32)
        canvas[oy:oy+size[1],ox:ox+size[0]] = img.resize(size,Image.Resampling.BILINEAR)
        canvas -= [103.53,116.28,123.675]
        canvas /= [57.375,57.12,58.395]
        raw = self.session.run(None,{"input.1":canvas.transpose(2,0,1)[None]})
        byshape = {a.shape[1:]:a[0] for a in raw}
        candidates = []
        for (cells,kinds), scores in byshape.items():
            if kinds != 80 or (cells,32) not in byshape:
                continue
            side = math.isqrt(cells)
            stride = 416//side
            valid = np.flatnonzero((scores[:,self.label] >= .35) & (scores.argmax(axis=1)==self.label))
            if not len(valid):
                continue
            distances = byshape[cells,32][valid].reshape(-1,4,8)
            p = np.exp(distances-distances.max(axis=2,keepdims=True))
            offsets = ((p@np.arange(8))/p.sum(axis=2))*stride
            for cell,(l,t,r,b) in zip(valid,offsets):
                x = (cell%side+.5)*stride-.5-ox
                y = (cell//side+.5)*stride-.5-oy
                rect = (max(0,round((x-l)/scale)),max(0,round((y-t)/scale)),
                        min(w,round((x+r)/scale)),min(h,round((y+b)/scale)))
                if rect[2]-rect[0]>=4 and rect[3]-rect[1]>=4:
                    candidates.append((float(scores[cell,self.label]),rect))
        selected = []
        for score,(x,y,u,v) in sorted(candidates,reverse=True):
            area = (u-x)*(v-y)
            for _, (a,b,c,d) in selected:
                overlap = max(0,min(u,c)-max(x,a))*max(0,min(v,d)-max(y,b))
                if overlap > .52*(area+(c-a)*(d-b)-overlap):
                    break
            else:
                selected.append((score,(x,y,u,v)))
            if len(selected)>=12:
                break
        return selected


def subject_review(observations, expected, mark):
    if not observations:
        return {}
    count = sum(n>=expected for t,n in observations)
    if not count:
        mark("subject-unknown",observations[len(observations)//2][0])
    else:
        # Require sustained evidence. A blink or one missed detection is insufficient.
        start = None
        present = 0
        reported = False
        for i,(t,n) in enumerate(observations):
            if n>=expected:
                start = None
                present += 1
                reported = False
            elif present>=2:
                if start is None:
                    start = i
                if not reported and i-start>=3 and t-observations[start][0]>=1.4:
                    mark("subject-gap",observations[start][0],n)
                    reported = True
    return dict(subjectChecks=len(observations),subjectVisible=count,
                subjectPeak=max(n for t,n in observations))


def choose_reference(source, destination, request=None):
    """Select an actual mid-shot frame with useful detail. Never synthesize an identity or save face crops."""
    clip = describe(source)
    length = float(clip["length"])
    targets = [length*p for p in (.18, .27, .36, .45, .54, .63, .72)]
    detector = SubjectProbe.optional(request or {})
    expected = (request or {}).get("expected",1)
    candidate = None
    with media(clip["path"]) as c:
        for index, frame in enumerate(c.decode(video=0)):
            stamp = float(frame.pts*frame.time_base - clip["origin"])
            if stamp < targets[0]:
                continue
            targets.pop(0)
            small = frame.reformat(width=128, height=80, format="gray").to_ndarray().astype(np.float32)
            centre = small[10:-10,16:-16]
            edges = np.mean(abs(np.diff(centre,axis=1))) + np.mean(abs(np.diff(centre,axis=0)))
            visible = np.mean((centre > 22) & (centre < 242))
            score = edges * (.2+visible) + min(centre.std(),58)*.08 - abs(stamp/length-.4)*3
            crop = None
            if detector:
                boxes = detector.boxes(frame.to_image())
                if len(boxes) >= expected:
                    score += 75 + 12*boxes[0][0]
                    x,y,u,v = boxes[0][1]
                    if x>=3 and y>=3 and u<=frame.width-3 and v<=frame.height-3:
                        score += 12
                    # Only crop a confidently localized solo animal. Retain whole groups and people.
                    if (len(boxes)==1 and expected==1 and boxes[0][0]>=.42 and
                            request.get("subject") in ("dog","cat","bird") and min(u-x,v-y)>=34):
                        pad = max(10,round(.13*max(u-x,v-y)))
                        crop = [max(x-pad,0), max(y-pad,0), min(u+pad,frame.width), min(v+pad,frame.height)]
            if candidate is None or score > candidate[0]:
                candidate = score, index, stamp, frame.to_ndarray(format="rgb24"), crop
            if not targets:
                break
    if candidate is None:
        raise ValueError("short-source")
    _, index, stamp, rgb, crop = candidate
    if crop:
        x,y,u,v = crop
        rgb = rgb[y:v,x:u]
    with open(destination,"xb") as f:
        Image.fromarray(rgb).save(f,format="PNG")
    with open(destination,"rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    return dict(framePath=destination,sha256=digest,frameSeconds=stamp,frameIndex=index,crop=crop)


def decode_audio(path, origin, count):
    """Map decoder timestamps to PCM, retaining a real leading delay and clipping codec padding."""
    samples = np.zeros((2, count), np.float32)
    with media(path) as c:
        if not c.streams.audio:
            raise ValueError("no-audio")
        converter = av.AudioResampler(format="fltp", layout="stereo", rate=RATE)
        pos = 0
        for frame in c.decode(audio=0):
            for block in converter.resample(frame):
                if block.pts is not None:
                    pos = round((block.pts * block.time_base - origin) * RATE)
                if pos >= count:
                    return samples
                lo, hi = max(0, -pos), min(block.samples, count - pos)
                if hi > lo:
                    samples[:, pos+lo:pos+hi] = block.to_ndarray()[:, lo:hi]
                pos += block.samples
        for block in converter.resample(None):
            n = min(count - pos, block.samples)
            if n > 0 and pos >= 0:
                samples[:, pos:pos+n] = block.to_ndarray()[:, :n]
            pos += block.samples
    return samples


def sound_layer(path, limit, *, narration=False):
    with media(path) as c:
        if not c.streams.audio:
            raise ValueError("no-audio")
        stream = c.streams.audio[0]
        if not stream.duration:
            raise ValueError("audio-duration")
        origin = (stream.start_time or 0) * stream.time_base
        length = round(stream.duration * stream.time_base * RATE)
        if length <= 0 or (narration and length > limit + 1):
            raise ValueError("voice-too-long")
    pcm = decode_audio(path, origin, min(length, limit))
    if narration and not np.any(np.abs(pcm) > .0001):
        raise ValueError("silent-voice")
    return pcm


def mix_audio(clip, start, end, fps, finish, music, voices):
    first, stop = round(start * RATE / fps), round(end * RATE / fps)
    count = stop - first
    gain = finish.get("sourceGain", 1)
    pcm = (decode_audio(clip["path"], clip["origin"], count) * gain if clip["audio"] and gain
           else np.zeros((2, count), np.float32))
    if music is not None:
        # Continue across picture cuts. Do not restart the music at each shot.
        pcm += music[:, np.arange(first, stop) % music.shape[1]] * finish.get("musicGain", .22)
    for at, values in voices:
        lo, hi = max(first, at), min(stop, at + values.shape[1])
        if hi <= lo:
            continue
        use = slice(lo-first, hi-first)
        if finish.get("voiceGain", 1) != 0 and finish.get("sourceGain", 1) == 1 and not finish.get("keepLevel"):
            # Ramp into and out of narration, including narration spanning a cut.
            positions = np.arange(lo-at, hi-at)
            edge = np.minimum(positions, values.shape[1]-1-positions)
            pcm[:, use] *= 1 - .68 * np.minimum(edge / (.055*RATE), 1)
        pcm[:, use] += values[:, lo-at:hi-at] * finish.get("voiceGain", 1)
    if not np.isfinite(pcm).all():
        raise ValueError("invalid-audio")
    peak = float(np.max(np.abs(pcm)))
    if peak > .99:
        if finish.get('strictSourceLevel'):
            raise ValueError('audio-clipping')
        pcm *= .99 / peak
    return first, pcm


def word_lines(text, font, width):
    """Keep each word with its punctuation. Prefer a balanced break at a phrase."""
    output = []
    for paragraph in text.split("\n"):
        line = paragraph.strip()
        if font.getlength(line) <= width:
            output.append(line)
            continue
        if " " not in line or not any(c.isascii() and c.isalpha() for c in line):
            return None
        words = line.split(" ")
        rows = []
        current = ""
        for word in words:
            if font.getlength(word) > width:
                return None
            candidate = current + " " + word if current else word
            if font.getlength(candidate) > width:
                rows.append(current.rstrip())
                current = word
            else:
                current = candidate
        rows.append(current.rstrip())
        if len(rows) == 2:
            def cost(pair):
                a, b = (font.getlength(s) for s in pair)
                if max(a, b) > width:
                    return math.inf
                return abs(a - b) - (.18 * width if pair[0].endswith((",", ".", "!", "?")) else 0)
            options = ((line[:i].rstrip(), line[i+1:].lstrip()) for i, ch in enumerate(line) if ch == " ")
            rows = min(options, key=cost)
        output.extend(rows)
    return output


def subtitle_layer(text, size, *, legacy=False):
    """Fit each cue inside the title-safe area without ellipsis or horizontal cropping."""
    w, h = size
    font_path = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "msyhbd.ttc")
    if not os.path.isfile(font_path):
        raise ValueError("no-font")
    for pixels in range(max(14, round(min(w, h)*.055)), 10, -1):
        font = ImageFont.truetype(font_path, pixels)
        lines = None if legacy else word_lines(text.strip(), font, w * .86)
        if lines is None:
            lines = []
            line = ""
            for char in text.strip():
                if char == "\n" or font.getlength(line + char) > w * .86:
                    lines.append(line.strip())
                    line = ""
                if char != "\n":
                    line += char
            lines.append(line.strip())
        if len(lines) <= 3 and (pixels+6)*len(lines) < h*.36:
            break
    else:
        if not legacy:
            return subtitle_layer(text, size, legacy=True)
        raise ValueError("caption-too-long")
    if not any(lines):
        raise ValueError("missing-script")
    content = "\n".join(lines)
    overlay = Image.new("RGBA", size)
    draw = ImageDraw.Draw(overlay)
    stroke = max(1, round(pixels*.06))
    bbox = draw.multiline_textbbox((0, 0), content, font=font, align="center", stroke_width=stroke)
    xy = ((w-bbox[2]-bbox[0])//2, round(h*.92)-bbox[3])
    draw.multiline_text(xy, content, font=font, align="center", fill="white",
                        stroke_width=stroke, stroke_fill=(8, 13, 17, 242))
    box = overlay.getbbox()
    if not box or box[0] < 1 or box[1] < 1 or box[2] >= w or box[3] >= h:
        raise ValueError("caption-too-long")
    return overlay.crop(box), box[:2]


def intervals(items, seconds, source_end=None):
    previous = 0
    for index, item in enumerate(items):
        start, end = item["start"], item["end"]
        # layout rounds the total source length to complete output frames.
        # Only a final cue tied to that exact source end follows a shorter cut.
        if (source_end is not None and index == len(items)-1 and end > seconds
                and math.isclose(end, source_end, rel_tol=0, abs_tol=1e-9)):
            end = seconds
        if not 0 <= previous <= start < end <= seconds+.001:
            raise ValueError("bad-cue")
        yield start, end, item
        previous = end


class Upscaler:
    """Only load the pinned upstream weights. Use the existing H3 runtime, never pip or a download."""
    def __init__(self, path, allow_gpu):
        if not path or not os.path.isfile(path) or os.path.getsize(path) != 4885111:
            raise ValueError("no-upscaler")
        with open(path, "rb") as f:
            payload = f.read()
        if hashlib.sha256(payload).hexdigest() != "8dc7edb9ac80ccdc30c3a5dca6616509367f05fbc184ad95b731f05bece96292":
            raise ValueError("no-upscaler")
        import torch
        import spandrel
        weights = torch.load(io.BytesIO(payload), map_location="cpu", weights_only=True)
        self.model = spandrel.ModelLoader().load_from_state_dict(weights.get("params_ema", weights.get("params", weights)))
        if self.model.scale != 4:
            raise ValueError("no-upscaler")
        self.device = "cuda" if allow_gpu and torch.cuda.is_available() else "cpu"
        self.model.eval()
        self.torch = torch
        self.path = path
        if self.device == "cuda":
            try:
                self.model.half().cuda()
            except torch.cuda.OutOfMemoryError:
                self.cpu()

    def cpu(self):
        self.device = "cpu"
        self.model.cpu().float()
        self.torch.cuda.empty_cache()

    def __call__(self, image):
        with self.torch.inference_mode():
            try:
                return self.predict(image)
            except self.torch.cuda.OutOfMemoryError:
                self.cpu()
            return self.predict(image)

    def predict(self, image):
        # Keep inference memory independent of the length of the film and tile large frames.
        # The 3x3 convolution chain needs a context halo at internal tile edges.
        torch = self.torch
        w, h = image.size
        output = Image.new("RGB", (w*2, h*2))
        tile = min(max(w, h), 384)
        halo = 40
        for y in range(0, h, tile):
            for x in range(0, w, tile):
                left, top = max(0, x-halo), max(0, y-halo)
                right, bottom = min(x+tile+halo, w), min(y+tile+halo, h)
                data = np.array(image.crop((left, top, right, bottom)), dtype=np.float32) / 255
                tensor = torch.from_numpy(data).permute(2, 0, 1).unsqueeze(0).to(self.device)
                scaled = self.model(tensor.half() if self.device == "cuda" else tensor)
                if not torch.isfinite(scaled).all():
                    raise ValueError("invalid-upscale")
                data = (scaled[0].clamp(0, 1) * 255).round().byte().permute(1, 2, 0).cpu().numpy()
                patch = Image.fromarray(data).resize(((right-left)*2, (bottom-top)*2), Image.Resampling.LANCZOS)
                patch = patch.crop(((x-left)*2, (y-top)*2, (min(x+tile,w)-left)*2, (min(y+tile,h)-top)*2))
                output.paste(patch, (x*2, y*2))
        return output


def write_audio(out, audio, pcm, start):
    for i in range(0, pcm.shape[1], 4096):
        values = np.ascontiguousarray(pcm[:, i:i+4096])
        frame = av.AudioFrame.from_ndarray(values, format="fltp", layout="stereo")
        frame.sample_rate, frame.pts, frame.time_base = RATE, start+i, Fraction(1, RATE)
        out.mux(audio.encode(frame))


def frames(clip, size, fps, count):
    """Sample the source's display intervals. Never stretch a truncated shot to fill a request."""
    with media(clip["path"]) as c:
        last = None
        index = 0
        last_time = Fraction(0)
        for frame in c.decode(video=0):
            stamp = frame.pts * frame.time_base - clip["origin"]
            if stamp < last_time:
                raise ValueError("bad-timeline")
            if last is not None:
                while index < count and index / fps < stamp:
                    yield last
                    index += 1
            if index >= count:
                return
            last_time = stamp
            last = frame.to_image()
            if last.size != size:
                last = ImageOps.pad(last, size, method=Image.Resampling.LANCZOS, color="black")
        if last is None or last_time + 2 / clip["rate"] < clip["length"]:
            raise ValueError("short-source")
        while index < count:
            yield last
            index += 1


def layout(clips, fps):
    elapsed = Fraction(0)
    ends = []
    for clip in clips:
        elapsed += clip["length"]
        end = round(elapsed * fps)
        if end <= (ends[-1] if ends else 0):
            raise ValueError("bad-timeline")
        ends.append(end)
    return ends


def movie_segments(clips, base_fps, fps, timing):
    """Use the same cumulative rounding as VideoFilmPlan.RenderTiming, never per-shot rounding."""
    if timing is None:
        return None
    ends = timing["boundaries"]
    if (len(clips) != 1 or clips[0]["rate"] != base_fps or timing["fps"] != float(base_fps)
            or len(ends) < 2 or any(type(n) is not int or n <= prev for n, prev in zip(ends, [0]+ends))
            or ends[-1] != round(clips[0]["length"] * base_fps)):
        raise ValueError("bad-timeline")
    result = []
    before = after = 0
    for end in ends:
        next_end = round(float(end / base_fps) * float(fps))
        if next_end <= after:
            raise ValueError("bad-timeline")
        result.append((end-before, next_end-after))
        before, after = end, next_end
    return result


def filtered_frames(clip, size, base_fps, fps, count, denoise, segments=None):
    """Decode once. Keep temporal filters and their lookahead inside each recorded shot."""
    if base_fps == fps and not denoise:
        yield from frames(clip, size, fps, count)
        return
    if segments is None:
        source_count = max(1, round(clip["length"] * base_fps)) if base_fps != fps else count
        segments = [(source_count, count)]
    source = iter(frames(clip, size, base_fps, sum(n for n, _ in segments)))
    for source_count, target_count in segments:
        yield from filter_shot(islice(source, source_count), size, base_fps, fps,
                               source_count, target_count, denoise)


def filter_shot(images, size, base_fps, fps, source_count, count, denoise):
    if source_count == 1:
        image = next(images, None)
        if image is None:
            raise ValueError("short-source")
        for _ in range(count):
            yield image
        return
    graph = av.filter.Graph()
    node = graph.add("buffer", args=f"video_size={size[0]}x{size[1]}:pix_fmt=yuv420p:"
                     f"time_base={base_fps.denominator}/{base_fps.numerator}:"
                     f"frame_rate={base_fps.numerator}/{base_fps.denominator}:pixel_aspect=1/1")
    if denoise:
        smooth = graph.add("atadenoise", args="s=5")
        node.link_to(smooth)
        node = smooth
    if base_fps != fps:
        motion = graph.add("minterpolate", args=f"fps={fps.numerator}/{fps.denominator}:mi_mode=mci:scd=fdiff")
        node.link_to(motion)
        node = motion
    node.link_to(graph.add("buffersink"))
    graph.configure()

    produced = 0

    def drain():
        nonlocal produced
        while produced < count:
            try:
                frame = graph.pull()
            except (av.BlockingIOError, av.EOFError):
                break
            if abs(float(frame.pts * frame.time_base - produced / fps)) > .5/float(fps):
                raise ValueError("bad-timeline")
            yield frame.to_image()
            produced += 1

    def push(image, pts):
        current = av.VideoFrame.from_image(image).reformat(format="yuv420p")
        current.pts, current.time_base = pts, 1 / base_fps
        graph.push(current)

    for i, image in enumerate(images):
        push(image, i)
        yield from drain()
    if base_fps != fps:
        for i in range(source_count, source_count+3):
            push(image, i)
            yield from drain()
    graph.push(None)
    yield from drain()
    if produced != count:
        raise ValueError("bad-timeline")


def check_result(dest, width, height, fps, ends, audio):
    with media(dest) as c:
        stream = c.streams.video[0]
        count = 0
        for frame in c.decode(video=0):
            if abs(frame.pts * frame.time_base - count/fps) > stream.time_base:
                raise ValueError("bad-timeline")
            count += 1
        if count != ends[-1] or stream.width != width or stream.height != height:
            raise ValueError("bad-timeline")
        duration = stream.duration * stream.time_base
        if abs(duration - count/fps) > stream.time_base or bool(c.streams.audio) != audio:
            raise ValueError("bad-timeline")
        if audio:
            sound = c.streams.audio[0]
            if not sound.duration or abs(sound.duration * sound.time_base - duration) > Fraction(1, RATE)+stream.time_base:
                raise ValueError("audio-sync")
    result = dict(width=width, height=height, durationSeconds=float(duration), hasAudio=audio, frames=count,
                  fps=float(fps), boundaries=ends)
    if fps.denominator > 1:
        result["fpsDenominator"] = fps.denominator
    return result


class DetailReview:
    """Find sustained changes in fine detail inside a shot, not anatomical defects.

    A far-away animal can remain in the picture as its feet begin to break up.
    Compare short windows at the same scale. A cut, a moving subtitle, uniform
    grain or a brief burst alone is insufficient evidence of instability.
    """
    def __init__(self, start=0.):
        self.previous = None
        self.points = []
        self.next = start

    def observe(self, frame, stamp):
        if stamp + 1e-5 < self.next:
            return
        self.next = max(self.next+1/12, stamp+.04)
        width, height = (352, 192) if frame.width >= frame.height else (192, 352)
        image = frame.reformat(width=width, height=height, format="gray").to_ndarray()
        # Ignore border padding and the caption strip. Compare 16-pixel regions.
        y = image[:(height*3//64)*16+2,15:-15].astype(np.float32)
        level = y[1:-1,1:-1]
        high = level - .25*(y[:-2,1:-1]+y[2:,1:-1]+y[1:-1,:-2]+y[1:-1,2:])
        if self.previous is not None:
            last, texture = self.previous

            def blocks(a):
                return np.abs(a).reshape(a.shape[0]//16,16,-1,16).mean((1,3))

            delta = blocks(level-last)
            fine = blocks(high-texture)
            # Moving edges normally change luminance as well as texture.
            score = float(np.maximum(fine-.28*delta,0).mean())
            spread = float(((fine>1.5)&(fine>.32*delta)&(delta<10)).mean())
            if score>.78 and spread>.20 and self.translation(high,texture):
                score = spread = 0.
            self.points.append((stamp,score,spread))
        self.previous = level,high

    @staticmethod
    def translation(current, previous):
        # Only on suspect pairs, look for translation of the same detail.
        h,w = current.shape
        patch = current[8:h-8:6,8:w-8:6]
        initial = np.mean(np.abs(patch-previous[8:h-8:6,8:w-8:6]))
        for d in (1,-1,2,-2,3,-3,4,-4,5,-5,6,-6):
            for x,y in ((d,0),(0,d),(d,d),(d,-d)):
                other = previous[8+y:h-8+y:6,8+x:w-8+x:6]
                if np.mean(np.abs(patch-other)) < .42*initial:
                    return True
        return False

    def finish(self, mark):
        if len(self.points) < 12:
            return
        data = np.asarray(self.points)
        windows = []
        for i in range(0,len(data)-7,2):
            window = data[i:i+8]
            if not .48 <= window[-1,0]-window[0,0] <= .78:
                continue
            windows.append((window[0,0],float(np.median(window[:,1])),
                            float(np.median(window[:,2])),
                            np.count_nonzero((window[:,1]>.78)&(window[:,2]>.20))))
        # One useful lead-in per shot. Require both a quiet region and
        # repeated changes across a substantial fraction of the frame.
        if not windows:
            return
        quiet = min(row[1] for row in windows)
        choices = [p for p in windows if p[1]>=max(1.,quiet*2.25) and p[2]>=.29 and p[3]>=7]
        if choices:
            at, _, spread, _ = max(choices,key=lambda row:row[1]*row[2])
            mark("unstable-detail", at, spread)


class MotionBreakReview:
    """Find a single locally inconsistent frame, not gait, anatomy, or ordinary motion.

    The centre image is compared with linear continuity between its neighbours.
    A camera pan, a stop, and a cut either remain coherent locally or affect too
    much of the frame. This intentionally leaves sustained deformation and
    ambiguous action to human review.
    """
    def __init__(self, start=0.):
        self.before = self.centre = None
        self.points = []
        self.next = start

    def observe(self, image, stamp):
        """Use review's already-decoded every-frame thumbnail; never phase-subsample motion."""
        # Caption strips and narrow encoded borders are weak evidence of a motion defect.
        height = image.shape[0]
        image = image[:height*7//8, 4:-4]
        if self.before is not None:
            before, _ = self.before
            centre, centre_stamp = self.centre
            residual = np.abs(centre-(before+image)*.5)
            bridge = np.abs(image-before)

            def blocks(a):
                h, w = a.shape
                return a[:h//4*4,:w//4*4].reshape(h//4,4,w//4,4).mean((1,3))

            residual, bridge = blocks(residual), blocks(bridge)
            local = np.maximum(0, residual-.35*bridge)
            active = (local>14) & (residual>18)
            count = int(np.count_nonzero(active))
            # A single warped region normally touches several compact blocks, but a
            # cut, white flash or whole-frame stylisation has a much wider footprint.
            if 4 <= count <= 32 and count <= active.size*.16:
                value = float(local[active].mean())
                if value >= 16 and float(np.median(local)) < value*.27:
                    self.points.append((centre_stamp, value))
        self.before, self.centre = self.centre, (image, stamp)

    def finish(self, mark):
        # A one-frame break can make its two neighbours suspect as well. Group that
        # compact burst, but reject longer active/stylised sequences.
        groups = []
        for point in self.points:
            if not groups or point[0]-groups[-1][-1][0] > .13:
                groups.append([point])
            else:
                groups[-1].append(point)
        short = [group for group in groups if group[-1][0]-group[0][0] <= .17]
        if len(short) == 1:
            at, value = max(short[0], key=lambda point: point[1])
            mark("motion-break", at, value)


def audio_levels(blocks, origin):
    peak, start, end, peak_at = 0., None, None, None
    for block in blocks:
        raw = block.to_ndarray()
        values = raw.astype(np.float32)
        if raw.dtype == np.uint8:
            # Unsigned PCM encodes silence at the midpoint.
            values -= 128
            scale = 128
        else:
            scale = 1 if np.issubdtype(raw.dtype, np.floating) else np.iinfo(raw.dtype).max
        np.abs(values, out=values)
        level = float(np.max(values)) / scale
        at = None
        if block.pts is not None and block.time_base is not None:
            at = float(block.pts * block.time_base - origin)
            if start is None:
                start = at
            end = at + block.samples / block.sample_rate
        if level > peak:
            peak, peak_at = level, None
            if at is not None:
                offset = int(np.argmax(values))
                sample = offset % block.samples if block.format.is_planar else offset // len(block.layout.channels)
                peak_at = at + sample / block.sample_rate
    return peak, start, end, peak_at


def review(path, request, reuse=None):
    """Decode each frame. Flag places to inspect, not claims about aesthetics, identity or intent."""
    clip = describe(dict(path=path))
    duration, fps = float(clip["length"]), float(clip["rate"])
    issues, samples = [], []
    # Hold only two thumbnails and a compact set of optional face samples.
    cuts = sorted(set(float(x) for x in request.get("cuts", []) if 0 < x < duration))
    targets = []
    detector = reuse if reuse is not None else SubjectProbe.optional(request)
    gait = None
    if (detector and request.get("subject") in ("person","cat","dog") and request.get("expected",1)==1
            and not request.get("skipMotionBreak") and "VideoGait" in globals()):
        gait = VideoGait["GaitReview"](request,clip,VideoPose["PoseEstimator"])
    objects = []
    if request.get("faceSamples") or detector:
        targets = sorted(set(np.linspace(0, max(0, duration-1.25/fps),
                                         min(33, max(5, int(duration*2)+1))).tolist() + cuts))
    last_report = {}

    def mark(code, stamp, value=0):
        if code != 'cut' and stamp-last_report.get(code, -10) < .4:
            return
        if code != 'cut' and len(issues) >= 100:
            return
        last_report[code] = stamp
        issues.append(dict(code=code, seconds=round(max(0, stamp), 4), value=round(float(value), 4)))

    def unlike(a, b):
        return float(np.mean(np.abs(a-b)))

    black = fixed = anchor = None
    strongest = motion_at = 0.
    edge_frame = None
    edge_time = -1.
    motion_centres = []
    detail = DetailReview()
    skip_motion_shots = {int(index) for index in request.get("skipMotionShots", [])
                         if isinstance(index, (int, float)) and int(index) >= 0}
    shot = 0
    motion_break = None if request.get("skipMotionBreak") or shot in skip_motion_shots else MotionBreakReview()
    previous = before = None
    prev_time = -1.
    count = cut_at = sample_at = 0
    with media(path) as c:
        for frame in c.decode(video=0):
            stamp = float(frame.pts * frame.time_base - clip["origin"])
            if stamp <= prev_time or prev_time >= 0 and stamp-prev_time > max(.15, 3/fps):
                mark("timing", max(0, prev_time), stamp-prev_time)
            tiny = frame.reformat(width=96, height=54, format="gray").to_ndarray().astype(np.float32)
            pose_boxes = None
            if sample_at < len(targets) and stamp+.5/fps >= targets[sample_at]:
                thumb = frame.to_image()
                thumb.thumbnail((512, 512))
                if detector:
                    boxes = detector.boxes(thumb)
                    # Evaluate an exposure-normalized thumbnail only when a very dark frame was missed.
                    if not boxes and tiny.mean() < 72 and tiny.std()>7:
                        boxes = detector.boxes(ImageOps.autocontrast(thumb,cutoff=1))
                    objects.append((stamp,len(boxes)))
                    if gait:
                        factors = (frame.width/thumb.width,frame.height/thumb.height)*2
                        pose_boxes = [(score,tuple(round(n*k) for n,k in zip(box,factors))) for score,box in boxes]
                if request.get("faceSamples"):
                    with io.BytesIO() as data:
                        thumb.save(data, "JPEG", quality=89)
                        samples.append(dict(seconds=round(stamp,4), jpeg=base64.b64encode(data.getvalue()).decode("ascii")))
                while sample_at < len(targets) and stamp+.5/fps >= targets[sample_at]:
                    sample_at += 1
            if cut_at < len(cuts) and stamp+.5/fps >= cuts[cut_at]:
                detail.finish(mark)
                detail = DetailReview(stamp)
                if motion_break is not None:
                    motion_break.finish(mark)
                shot += 1
                motion_break = None if request.get("skipMotionBreak") or shot in skip_motion_shots else MotionBreakReview(stamp)
                mark("cut", cuts[cut_at], unlike(tiny, previous) if previous is not None else 0)
                cut_at += 1
                before, previous, fixed, black = None, None, None, None
                edge_frame = None
            detail.observe(frame,stamp)
            if gait:
                gait.observe(frame,count,stamp,shot,pose_boxes,motion_break is None)
            if motion_break is not None:
                motion_break.observe(tiny,stamp)
            if request.get("stillCamera") and (edge_frame is None or stamp-edge_time >= .33):
                if edge_frame is not None:
                    shift = background_shift(edge_frame, tiny)
                    if shift >= 2.8:
                        mark("camera", stamp, shift)
                edge_frame = tiny
                edge_time = stamp
            if previous is not None:
                delta = np.abs(tiny-previous)
                energy = float(delta.mean())
                if energy > strongest:
                    strongest, motion_at = energy, stamp
                if request.get("direction"):
                    y,x = np.where(delta>14)
                    if 26 <= x.size <= tiny.size*.22:
                        motion_centres.append((stamp,float(np.median(x))/tiny.shape[1]))
            if tiny.mean() <= 3 and tiny.std() <= 3:
                if black is None:
                    black = stamp
            elif black is not None:
                if stamp-black >= .12:
                    mark("black", black, stamp-black)
                black = None
            if before is not None:
                if (abs(float(previous.mean()-tiny.mean())) >= 34 and
                        abs(float(previous.mean()-before.mean())) >= 34 and unlike(tiny,before)<15):
                    mark("flash", prev_time)
            if previous is not None and request.get("expectMotion"):
                if fixed is None:
                    anchor, fixed = previous, prev_time
                # A moving edge in a mostly fixed shot must not be called a freeze.
                if unlike(tiny, anchor) > .35 or np.count_nonzero(np.abs(tiny-anchor)>8) >= 8:
                    if stamp-fixed >= .9:
                        mark("freeze", fixed, stamp-fixed)
                    anchor, fixed = tiny, stamp
            before, previous, prev_time = previous, tiny, stamp
            count += 1
    if count == 0:
        raise ValueError("invalid-video")
    detail.finish(mark)
    if motion_break is not None:
        motion_break.finish(mark)
    if abs(prev_time+1/fps-duration) > max(.1,2/fps):
        mark("timing", prev_time, duration-prev_time)
    if black is not None and duration-black >= .12:
        mark("black", black, duration-black)
    if fixed is not None and duration-fixed >= .9:
        mark("freeze", fixed, duration-fixed)
    if len(motion_centres) >= 12 and not cuts:
        n = len(motion_centres)//4
        track = np.asarray(motion_centres)
        displacement = np.median(track[-n:,1])-np.median(track[:n,1])
        if displacement*request["direction"] < -.25:
            mark("direction",track[len(track)//2,0],displacement)
    expect = request.get("expectAudio")
    if expect is True and not clip["audio"]:
        mark("missing-audio", 0)
    if expect is False and clip["audio"]:
        mark("unexpected-audio", 0)
    peak, amin, amax, peak_at = 0., None, None, None
    if clip["audio"]:
        with media(path) as c:
            peak, amin, amax, peak_at = audio_levels(c.decode(audio=0), clip["origin"])
        if (amin is None or abs(amin) > max(.10,2/fps) or
                abs(amax-duration) > max(.12,2/fps)):
            mark("audio-timing", max(0, min(duration, amax or 0)), (amax or 0)-duration)
        if peak < .0003 and expect is True:
            mark("quiet", 0, peak)
    subject = subject_review(objects,max(1,request.get("expected",1)),mark)
    pose = gait.finish(mark) if gait else {}
    if request.get("verifyFrames") and (not gait or gait.confirmed!=request["verifyFrames"]):
        raise ValueError("unverified-contact")
    localized = [i["seconds"] for i in issues if i["code"]=="limb-break"]
    issues = [i for i in issues if i["code"]!="motion-break" or
              not any(abs(i["seconds"]-t)<.13 for t in localized)]
    report = dict(width=clip["width"], height=clip["height"], durationSeconds=duration, fps=fps, frames=count, **subject, **pose,
                hasAudio=clip["audio"], peak=peak, audioPeakSeconds=peak_at, audioStart=amin, audioEnd=amax, samples=samples,
                motionAt=motion_at, motionPeak=strongest,
                issues=sorted(issues, key=lambda it:it["seconds"]))
    destination = request.get("repairDestination")
    if gait and destination and not os.path.exists(destination) and (fixes := gait.fixes()):
        _try_repair(path,destination,request,fixes,report,detector)
    return report


def _try_repair(path, destination, request, fixes, original, detector):
    """At most one local attempt. Keep only a rechecked copy, never call the generator."""
    if any(i["code"] in ("timing","audio-timing","flash","black") for i in original["issues"]):
        return
    start = time.perf_counter()
    created = False
    try:
        result = VideoLightRepair["light_repair"](path,destination,fixes)
        created = result["changed"]>0
        if not created or result["changed"]!=len(fixes):
            return
        checked = review(destination,dict(request,repairDestination=None,
                         verifyFrames={f["frame"] for f in fixes},verifyJoints=fixes[0]["joints"]),detector)
        if (any(checked[k]!=original[k] for k in ("width","height","frames","fps","hasAudio")) or
            abs(checked["durationSeconds"]-original["durationSeconds"])>.002 or
            checked.get("poseStatus")!="sampled" or
            checked.get("poseSamples",0)<original["poseSamples"]*.95 or
            checked.get("footSamples",0)<original["footSamples"]*.95):
            return
        for item in checked["issues"]:
            if item["code"] in ("limb-break","foot-slide") or not any(
                    x["code"]==item["code"] and abs(x["seconds"]-item["seconds"])<.16
                    for x in original["issues"]):
                return
        original.update(verifiedRepair=checked,repairedFrames=result["changed"])
    except Exception:
        pass  # Optional export failure leaves the original report and file usable.
    finally:
        if created and "verifiedRepair" not in original:
            try:
                os.remove(destination)
            except OSError:
                pass
        original["repairSeconds"] = round(time.perf_counter()-start,4)


def background_shift(a,b):
    """Only vote for camera movement if multiple textured edges agree about a translation."""
    moves=[]
    for crop in [(slice(0,20),slice(0,48)),(slice(0,20),slice(48,96)),
                 (slice(34,54),slice(0,48)),(slice(34,54),slice(48,96))]:
        x,y=a[crop],b[crop]
        if min(x.std(),y.std())<7:
            continue
        cross=np.fft.rfft2(x-x.mean()) * np.conjugate(np.fft.rfft2(y-y.mean()))
        corr=np.fft.irfft2(cross/np.maximum(1e-6,np.abs(cross)))
        if corr.max()<.20:
            continue
        dy,dx=np.unravel_index(corr.argmax(),corr.shape)
        moves.append((dx if dx<=24 else dx-48,dy if dy<=10 else dy-20))
    if len(moves)<3:
        return 0.
    centre=np.median(moves,axis=0)
    return float(np.linalg.norm(centre)) if np.sum(np.linalg.norm(moves-centre,axis=1)<=1.5)>=3 else 0.


def caption_candidates(text, size):
    # Older exports can contain hard breaks inside a word. Verify both known
    # drawings of the same saved cue, never an arbitrary patch over the picture.
    current = subtitle_layer(text, size)
    if " " not in text or not any(c.isascii() and c.isalpha() for c in text):
        return (current,)
    try:
        old = subtitle_layer(text, size, legacy=True)
    except ValueError as error:
        if str(error) != "caption-too-long":
            raise
        return (current,)
    return (current,) if old == current else (current, old)


def check_master(master, width, height, fps, count, previous):
    """Require the same cut. Accept compression noise and the saved lettering only."""
    if ((master["width"], master["height"]) != (width, height) or master["rate"] != fps
            or master["origin"] != 0 or abs(master["length"] - count/fps) > Fraction(1, RATE)):
        raise ValueError("caption-cut-changed")
    intervals_before = iter(intervals(previous, float(count / fps)))
    cue = next(intervals_before, None)
    layer = None
    with media(master["path"]) as clip:
        for pos, frame in enumerate(clip.decode(video=0)):
            if pos >= count or abs(frame.pts * frame.time_base - pos/fps) > frame.time_base:
                raise ValueError("caption-cut-changed")
            stamp = float(pos/fps)
            while cue and stamp >= cue[1]:
                cue, layer = next(intervals_before, None), None
            if cue and stamp >= cue[0] and layer is None:
                layer = caption_candidates(cue[2]["text"], (width, height))
            yield frame.to_image(), layer if cue and stamp >= cue[0] else None


def verify_picture(original, prior, clean):
    def close(candidate):
        delta = np.abs(np.asarray(original, dtype=np.int16) - np.asarray(candidate, dtype=np.int16))
        return delta.mean() <= 5 and np.count_nonzero(delta > 40) <= delta.size * .01
    if close(clean):
        return
    for tile, position in prior or ():
        previous = clean.copy()
        previous.paste(tile, position, tile)
        if close(previous):
            return
    raise ValueError("caption-cut-changed")


def master_packets(container, out=None, stream=None):
    digest = hashlib.sha256()
    for packet in container.demux(audio=0):
        if not packet.size:
            continue
        if packet.dts is None:
            raise ValueError("caption-audio")
        digest.update(bytes(packet))
        if out is not None:
            packet.stream = stream
            out.mux(packet)
    return digest.digest()


def mix_recording(clip, dest, fps, ends, finish, voices, clock):
    # This is a complete, already assembled picture. Only its audio needs a new encode.
    with media(clip["path"]) as source:
        if len(source.streams.audio) != 1 or len(source.streams.video) != 1:
            raise ValueError("voice-mix-streams")
        picture = source.streams.video[0]
        if not picture.duration or abs(picture.duration * picture.time_base - ends[0]/fps) > picture.time_base:
            raise ValueError("audio-sync")
        first, pcm = mix_audio(clip, 0, ends[0], fps, finish, None, voices)
        with open(dest, "xb") as f, av.open(f, "w", format="mp4", options={"movie_timescale": str(clock)}) as out:
            video = out.add_stream_from_template(picture)
            audio = out.add_stream("aac", rate=RATE)
            audio.layout, audio.bit_rate = "stereo", 192000
            for packet in source.demux(picture):
                if not packet.size:
                    continue
                offset = round(clip["origin"]/packet.time_base)
                if packet.pts is not None:
                    packet.pts -= offset
                if packet.dts is not None:
                    packet.dts -= offset
                packet.stream = video
                out.mux(packet)
            write_audio(out, audio, pcm, first)
            out.mux(audio.encode())
    return check_result(dest, clip["width"], clip["height"], fps, ends, True)


def run(path, dest, request):
    if os.path.exists(dest):
        raise FileExistsError(dest)
    clips = [describe(item) for item in request["sources"]]
    if not clips or clips[0]["path"] != path:
        raise ValueError("bad-timeline")
    finish = request["finish"]
    base_fps = Fraction(request.get("fps") or clips[0]["rate"])
    fps = base_fps
    if finish.get("frameRate") is not None:
        fps = Fraction(finish["frameRate"] or 2*base_fps)
        if fps <= base_fps:
            raise ValueError("bad-frame-rate")
    width, height = clips[0]["width"], clips[0]["height"]
    if width % 2 or height % 2 or fps <= 0:
        raise ValueError("invalid-video")
    size = (width, height)
    up = None
    if finish.get("upscale"):
        up = Upscaler(request.get("weights"), request.get("allowGpu", True))
        width, height = width*2, height*2
    segments = movie_segments(clips, base_fps, fps, request.get("sourceTiming"))
    ends = [sum(n for _, n in segments)] if segments else layout(clips, fps)
    duration = float(ends[-1] / fps)
    source_end = float(sum(clip["length"] for clip in clips))
    voices = [(round(start*RATE), sound_layer(item["path"], round(end*RATE)-round(start*RATE), narration=True))
              for start, end, item in intervals(request.get("voices", []), duration, source_end)]
    music = sound_layer(finish["musicPath"], round(duration*RATE)) if finish.get("musicPath") else None
    if finish.get("silent") and (voices or music is not None):
        raise ValueError("audio-conflict")
    sound = not finish.get("silent") and bool(voices or music is not None or (
        finish.get("sourceGain", 1) and any(c["audio"] for c in clips)))
    master = describe(request["captionMaster"]) if request.get("captionMaster") else None
    source_frames = None
    if master:
        sound = master["audio"]
        source_frames = check_master(master, width, height, fps, ends[-1], request["priorCaptions"])
    captions = iter(intervals(request.get("subtitles", []), duration, source_end))
    cue = next(captions, None)
    layer = None
    # The default MP4 movie clock is millisecond based. At 24 fps a full 124-frame H3 shot
    # cannot be represented exactly. Use a clock shared by both frame ticks and audio samples.
    clock = math.lcm(RATE, fps.numerator)
    if clock > 2**31-1:
        clock = RATE
    if (finish.get("strictSourceLevel") and finish.get("keepLevel") and voices and len(clips) == 1
            and not master and not cue and not up and not finish.get("denoise")
            and music is None and clips[0]["rate"] == fps and finish.get("frameRate") is None):
        return mix_recording(clips[0], dest, fps, ends, finish, voices, clock)
    soundtrack = media(master["path"]) if master and sound else nullcontext()
    with soundtrack as final_mix, open(dest, "xb") as f, av.open(f, "w", format="mp4", options={"movie_timescale": str(clock)}) as out:
        video = out.add_stream("libx264", rate=fps, options={"crf": "16", "preset": "veryfast"})
        video.width, video.height, video.pix_fmt = width, height, "yuv420p"
        video.codec_context.time_base = 1 / fps
        if final_mix is not None:
            tracks = final_mix.streams.audio
            if len(tracks) != 1 or tracks[0].codec_context.name != "aac" or not hasattr(out, "add_stream_from_template"):
                raise ValueError("caption-audio")
            audio = out.add_stream_from_template(tracks[0])
        elif sound:
            audio = out.add_stream("aac", rate=RATE)
            audio.layout = "stereo"
            audio.bit_rate = 192000
        start = 0
        for clip, end in zip(clips, ends):
            pictures = filtered_frames(clip, size, base_fps, fps, end-start, finish.get("denoise"), segments)
            for pos, image in enumerate(pictures, start):
                if up is not None:
                    image = up(image)
                if source_frames is not None:
                    check = next(source_frames, None)
                    if check is None:
                        raise ValueError("caption-cut-changed")
                    verify_picture(*check, image)
                stamp = float(pos/fps)
                while cue and stamp >= cue[1]:
                    cue, layer = next(captions, None), None
                if cue and stamp >= cue[0]:
                    if layer is None:
                        layer = subtitle_layer(cue[2]["text"], image.size)
                    image = image.copy()
                    image.paste(layer[0], layer[1], layer[0])
                frame = av.VideoFrame.from_image(image)
                frame.pts, frame.time_base = pos, 1/fps
                out.mux(video.encode(frame))
            if sound and not master:
                first, pcm = mix_audio(clip, start, end, fps, finish, music, voices)
                write_audio(out, audio, pcm, first)
            start = end
        if source_frames is not None and next(source_frames, None) is not None:
            raise ValueError("caption-cut-changed")
        out.mux(video.encode())
        if final_mix is not None:
            original_audio = master_packets(final_mix, out, audio)
        elif sound:
            out.mux(audio.encode())
    receipt = check_result(dest, width, height, fps, ends, sound)
    if master and sound:
        with media(dest) as output:
            if master_packets(output) != original_audio:
                raise ValueError("caption-audio")
    if base_fps != fps:
        receipt["interpolation"] = "minterpolate"
    if up is not None:
        receipt.update(upscaler="realesr-general-x4v3", weights=up.path, device=up.device)
    return receipt


def mandarin(request):
    """Synthesize a whole set of Mandarin cues in a single, CPU-only private process.

    Legacy takes keep their original engine. No device playback, remote API or package install.
    """
    from pathlib import Path
    import re
    import wave
    engine = request.get("engine")
    if engine != "kokoro-zh-19":
        raise ValueError("no-natural-voice")
    items = request["cues"]
    if not items or any(not s.get("text","").strip() for s in items):
        raise ValueError("missing-script")
    # Validate all dependencies before importing the private native binding.
    try:
        root = Path(request["voiceRoot"])
        if not root.is_absolute() or root.resolve()!=root:
            raise ValueError
        index = (root/"files.json").read_bytes()
        if hashlib.sha256(index).hexdigest() != "9a73bf0a1d66ab67362392f0a1dade1e29ed3e3676c070788e5a7a4df10a9b56":
            raise ValueError
        hashes = json.loads(index)
        actual = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
        if actual != (set(hashes) | {"files.json"}):
            raise ValueError
        for name, expected in hashes.items():
            path = root/name
            if path.resolve()!=path:
                raise ValueError
            with path.open("rb") as source:
                if hashlib.file_digest(source,"sha256").hexdigest()!=expected:
                    raise ValueError
        sys.path.insert(0,str(root))
        try:
            import sherpa_onnx as sh
        finally:
            sys.path.pop(0)

        def asset(name):
            return str(root/"kokoro"/name)

        model=sh.OfflineTtsKokoroModelConfig(model=asset("model.int8.onnx"),voices=asset("voices.bin"),
            tokens=asset("tokens.txt"),lexicon=asset("lexicon-zh.txt")+","+asset("lexicon-us-en.txt"))
        config=sh.OfflineTtsConfig(model=sh.OfflineTtsModelConfig(kokoro=model,debug=False,num_threads=2,provider="cpu"),
            rule_fsts=",".join(asset(n+"-zh.fst") for n in ("phone","date","number")),max_num_sentences=1)
        if not config.validate():
            raise ValueError
        voice=sh.OfflineTts(config)
    except Exception:
        raise ValueError("no-natural-voice") from None
    result=[]
    for cue in items:
        text=cue["text"]
        if not re.search(r"[\u3400-\u9fff]",text):
            raise ValueError("voice-language")
        budget=cue["end"]-cue["start"]
        if not math.isfinite(budget) or budget<=0:
            raise ValueError("bad-cue")
        rate=.96
        for attempt in range(3):
            output=voice.generate(text=text,sid=19,speed=rate)
            pcm=np.asarray(output.samples,dtype=np.float32)
            sr=output.sample_rate
            if sr!=24000 or not len(pcm) or not np.isfinite(pcm).all() or np.max(np.abs(pcm))<.0001:
                raise ValueError("silent-voice")
            if len(pcm)<=math.floor(budget*sr):
                break
            if rate>=1.35 or attempt==2:
                raise ValueError("voice-too-long")
            rate=min(1.35,rate*len(pcm)/(budget*sr)*1.025)
        # Preserve the entire sentence. Add only as much head and tail room as the shot allows.
        margin=min(round(.32*sr),max(0,math.floor(budget*sr)-len(pcm)))
        active=pcm[np.abs(pcm)>.01]
        if not active.size:
            raise ValueError("silent-voice")
        gain=min(.84/float(abs(pcm).max()),.135/float(np.sqrt(np.mean(active**2))))
        signal=np.pad(pcm*gain,(margin//2,margin-margin//2))
        with io.BytesIO() as buffer:
            with wave.open(buffer,"wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(sr)
                wav.writeframes(np.rint(signal*32767).astype("<i2").tobytes())
            result.append(base64.b64encode(buffer.getvalue()).decode("ascii"))
    return result


def render_boards(request):
    """Each held panel is a real timeline source, never a synthetic model job."""
    fps = Fraction(request["fps"])
    shots = request["sources"]
    targets = request["destinations"]
    if fps <= 0 or not shots or len(shots) != len(targets):
        raise ValueError("bad-timeline")
    framing = describe(request["framing"]) if request.get("framing") else None
    with ExitStack() as rollback:
        results = []
        for shot, target in zip(shots, targets):
            count = round(Fraction(str(shot["seconds"])) * fps)
            if count < 1:
                raise ValueError("bad-timeline")
            with Image.open(shot["path"]) as source:
                pic = ImageOps.exif_transpose(source).convert("RGBA")
            width, height = pic.width + pic.width % 2, pic.height + pic.height % 2
            canvas = Image.new("RGB", (width, height), "black")
            canvas.paste(pic, mask=pic.getchannel("A"))
            if framing and (width, height) != (framing["width"], framing["height"]):
                width, height = framing["width"], framing["height"]
                canvas = ImageOps.pad(canvas, (width, height), method=Image.Resampling.LANCZOS, color="black")
            with open(target, "xb") as stream:
                rollback.callback(os.remove, target)
                with av.open(stream, "w", format="mp4") as out:
                    video = out.add_stream("libx264", rate=fps, options={"crf": "14", "preset": "veryfast"})
                    video.width, video.height, video.pix_fmt = width, height, "yuv420p"
                    video.codec_context.time_base = 1 / fps
                    frame = av.VideoFrame.from_image(canvas).reformat(format="yuv420p")
                    for index in range(count):
                        frame.pts = index
                        for packet in video.encode(frame):
                            out.mux(packet)
                    for packet in video.encode():
                        out.mux(packet)
            results.append(check_result(target, width, height, fps, [count], False))
        rollback.pop_all()
        return results


def main(request):
    kind = request["operation"]
    if kind == "boards":
        return render_boards(request)
    if kind == "mandarin":
        return mandarin(request)
    if kind == "reference":
        return choose_reference(request["source"], request["destination"],request)
    if kind == "review":
        return review(request["path"], request)
    if kind == "info":
        items = []
        for source in request["sources"]:
            clip = describe(source)
            items.append(dict(width=clip["width"], height=clip["height"], durationSeconds=float(clip["length"]),
                              fps=float(clip["rate"]), hasAudio=clip["audio"]))
        return items
    if kind != "export":
        raise ValueError("invalid-operation")
    if request.get("captionMaster"):
        # A rejected reconstruction must never appear as a usable MP4 on disk.
        import tempfile
        target = request["destination"]
        with tempfile.TemporaryDirectory(dir=os.path.dirname(target)) as staging:
            temporary = os.path.join(staging, "checked.mp4")
            receipt = run(request["sources"][0]["path"], temporary, request)
            if os.path.exists(target):
                raise FileExistsError(target)
            os.rename(temporary, target)
            return receipt
    return run(request["sources"][0]["path"], request["destination"], request)


if __name__ == "__main__":
    # User-provided scripts and paths travel as JSON on a separate stream from program text.
    try:
        print(json.dumps(main(json.loads(sys.stdin.buffer.read())), ensure_ascii=True, allow_nan=False))
    except (ValueError, FileNotFoundError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(2)

