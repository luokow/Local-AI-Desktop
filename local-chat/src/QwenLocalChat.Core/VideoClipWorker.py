"""Local AI short-clip worker. Read a single local file, write one new file, never call ComfyUI."""
import json
import hashlib
import os
import sys
from contextlib import ExitStack
from itertools import chain
from fractions import Fraction

import av
from PIL import Image, ImageDraw, ImageFont


def open_media(path):
    # File handles plus a local-only demuxer protocol list keep playlists from opening network URLs.
    return av.open(path, options={"protocol_whitelist": "file"})


def describe(container):
    stream = container.streams.video[0]
    if not stream.duration or not stream.width or not stream.height:
        raise ValueError("invalid-video")
    return dict(width=stream.width, height=stream.height, durationSeconds=float(stream.duration * stream.time_base),
                hasAudio=bool(container.streams.audio))


def mute(source, dest):
    if not source.streams.audio:
        raise ValueError("no-audio")
    video = source.streams.video[0]
    with open(dest, "xb") as file, av.open(file, "w", format="mp4") as output:
        target = output.add_stream_from_template(video)
        for packet in source.demux(video):
            if packet.size:
                packet.stream = target
                output.mux(packet)


def snapshot(source, dest, seconds, edge=None, end=None):
    info = describe(source)
    if not 0 <= seconds <= info["durationSeconds"] + 0.1:
        raise ValueError("bad-range")
    if edge is not None and (edge not in ("first", "last") or end is None
                             or not seconds < end <= info["durationSeconds"] + 0.001):
        raise ValueError("bad-range")
    chosen = None
    first = None
    stream = source.streams.video[0]
    origin = (stream.start_time or 0) * stream.time_base
    for index, frame in enumerate(source.decode(video=0)):
        timestamp = frame.pts * frame.time_base
        if edge is None:
            if first is None:
                first = timestamp
            # The frame under the playhead can precede a fractional cut.
            at = float(timestamp - first)
            if at > seconds + 0.00000005:
                break
        else:
            at = float(timestamp - origin)
            if before_cut(at, seconds):
                continue
            if not before_cut(at, end):
                break
        chosen = frame
        info.update(frameSeconds=at, frameIndex=index)
        if edge == "first":
            break
    if chosen is None:
        raise ValueError("bad-range" if edge else "invalid-video")
    with open(dest, "xb") as file:
        chosen.to_image().save(file, format="PNG")
    return info


def tempo_factors(speed):
    """FFmpeg atempo permits 0.5 to 2 per node. Chain for the configured 0.25 to 4 range."""
    factors = []
    while speed > 2.0:
        factors.append(2.0)
        speed /= 2.0
    while speed < 0.5:
        factors.append(0.5)
        speed /= 0.5
    factors.append(speed)
    return factors


def audio_tempo_graph(rate, layout, speed):
    graph = av.filter.Graph()
    source = graph.add("abuffer", args=f"time_base=1/{rate}:sample_rate={rate}:sample_fmt=fltp:channel_layout={layout}")
    current = source
    for factor in tempo_factors(speed):
        tempo = graph.add("atempo", args=f"{factor:.9g}")
        current.link_to(tempo)
        current = tempo
    sink = graph.add("abuffersink")
    current.link_to(sink)
    graph.configure()
    return graph, source, sink


def audio_segment(path, output, target, start, stop, speed=1.0, output_duration=None):
    rate, layout = target.rate, target.layout.name
    convert = av.AudioResampler(format="fltp", layout=layout, rate=rate)
    output_convert = av.AudioResampler(format="fltp", layout=layout, rate=rate)
    written = 0
    max_samples = None if output_duration is None else round(output_duration * rate)
    graph = source_node = sink = None

    def write(frame):
        nonlocal written
        if max_samples is not None and written >= max_samples:
            return
        if max_samples is not None and written + frame.samples > max_samples:
            samples = frame.to_ndarray()[:, :max_samples - written].copy()
            frame = av.AudioFrame.from_ndarray(samples, format=frame.format.name, layout=frame.layout.name)
            frame.sample_rate = rate
        frame.pts, frame.time_base = written, Fraction(1, rate)
        written += frame.samples
        output.mux(target.encode(frame))

    def drain():
        while True:
            try:
                for converted in output_convert.resample(sink.pull()):
                    write(converted)
            except (av.BlockingIOError, av.EOFError):
                break

    with open_media(path) as source:
        if not source.streams.audio:
            raise ValueError("no-audio")
        for frame in source.decode(audio=0):
            for block in convert.resample(frame):
                offset = round((block.pts * block.time_base - start) * rate)
                lo = max(0, -offset)
                hi = min(block.samples, round((stop - start) * rate) - offset)
                if hi <= lo:
                    continue
                samples = block.to_ndarray()[:, lo:hi].copy()
                part = av.AudioFrame.from_ndarray(samples, format="fltp", layout=layout)
                part.sample_rate, part.pts, part.time_base = rate, offset + lo, Fraction(1, rate)
                if graph is None:
                    graph, source_node, sink = audio_tempo_graph(rate, layout, speed)
                source_node.push(part)
                drain()
    if graph is not None:
        source_node.push(None)
        drain()
        for converted in output_convert.resample(None):
            write(converted)
    output.mux(target.encode())


def replacement_audio_stream(source, dest, replacement, duration):
    """Copy the selected video's packets unchanged, then mux only the explicit replacement audio."""
    if not os.path.isabs(replacement) or not os.path.isfile(replacement):
        raise ValueError("bad-audio")
    video = source.streams.video[0]
    with open_media(replacement) as candidate:
        if not candidate.streams.audio:
            raise ValueError("no-audio")
        input_audio = candidate.streams.audio[0]
        with open(dest, "xb") as file, av.open(file, "w", format="mp4") as output:
            copied_video = output.add_stream_from_template(video)
            sound = output.add_stream("aac", rate=input_audio.rate)
            sound.layout = "mono" if input_audio.channels == 1 else "stereo"
            for packet in source.demux(video):
                if packet.size:
                    packet.stream = copied_video
                    output.mux(packet)
            audio_segment(replacement, output, sound, 0, duration, output_duration=duration)


def before_cut(at, boundary):
    # Use the exporter's original tolerance for presentation times, including VFR input.
    return at < boundary - 1e-8


def sign_box(box):
    if not isinstance(box, dict):
        raise ValueError("bad-sign")
    values = [float(box[k]) for k in ("x", "y", "width", "height")]
    x, y, w, h = values
    if not all(__import__('math').isfinite(v) for v in values) or min(x, y) < 0 or min(w, h) <= 0 or x+w > 1 or y+h > 1:
        raise ValueError("bad-sign")
    return values


def sign_at(keys, seconds):
    if seconds <= keys[0][0]: return keys[0][1:]
    if seconds >= keys[-1][0]: return keys[-1][1:]
    for left, right in zip(keys, keys[1:]):
        if seconds <= right[0]:
            ratio = (seconds-left[0])/(right[0]-left[0])
            mix = lambda a, b: [u+(v-u)*ratio for u, v in zip(a, b)]
            shape = mix(left[1],right[1])
            occlusion = mix(left[2],right[2]) if left[2] is not None and right[2] is not None else (left[2] if ratio < .5 else right[2])
            return shape, occlusion
    raise ValueError("bad-sign")


def sign_edit(path, source, dest, spec, audio_path=None):
    info = describe(source)
    start, end = float(spec['start']), float(spec['end'])
    text, logo_path = spec.get('text'), spec.get('logoPath')
    if not 0 <= start < end <= info['durationSeconds'] + .001 or bool(text) == bool(logo_path):
        raise ValueError('bad-sign')
    if text and (len(text) > 80 or any(ord(c) < 32 for c in text)):
        raise ValueError('bad-sign')
    keys = [(float(k['seconds']), sign_box(k['box']), sign_box(k['occlusion']) if k.get('occlusion') else None) for k in spec['keys']]
    if not 1 <= len(keys) <= 32 or any(not start <= k[0] <= end for k in keys) or any(a[0] >= b[0] for a,b in zip(keys,keys[1:])):
        raise ValueError('bad-sign')
    logo = None
    if logo_path:
        if not os.path.isabs(logo_path) or not os.path.isfile(logo_path): raise ValueError('bad-sign')
        with open(logo_path,'rb') as f:
            data = f.read(20_000_001)
        if len(data) > 20_000_000 or hashlib.sha256(data).hexdigest().lower() != spec.get('logoSha256','').lower():
            raise ValueError('source-changed')
        import io
        with Image.open(io.BytesIO(data)) as image:
            if image.format != 'PNG' or image.width * image.height > 16_777_216: raise ValueError('bad-sign')
            logo = image.convert('RGBA')
    video = source.streams.video[0]
    rate = video.average_rate or video.guessed_rate
    if not rate: raise ValueError('invalid-video')
    origin = (video.start_time or 0)*video.time_base
    def pixelbox(box):
        x,y,w,h = box
        left,top = min(video.width-1,round(x*video.width)),min(video.height-1,round(y*video.height))
        return left,top,min(video.width,max(left+1,round((x+w)*video.width))),min(video.height,max(top+1,round((y+h)*video.height)))
    # Repainting a sign after a voice mix needs two independent sources. Keep
    # the already mixed packets and their delay relative to their own picture.
    with open_media(audio_path or path) as original_audio, ExitStack() as output:
        tracks = original_audio.streams.audio
        if len(source.streams.video) != 1 or len(original_audio.streams.video) != 1 or len(tracks) > 1:
            raise ValueError('sign-streams')
        reference = original_audio.streams.video[0]
        if audio_path and (not tracks or (reference.width,reference.height) != (video.width,video.height) or
                           reference.average_rate != video.average_rate or reference.frames != video.frames or
                           not reference.duration or abs(reference.duration*reference.time_base -
                                                         video.duration*video.time_base) > .001):
            raise ValueError('sign-audio-sync')
        audio_origin = (reference.start_time or 0)*reference.time_base
        out_file = output.enter_context(open(dest,'xb'))
        out = output.enter_context(av.open(out_file,'w',format='mp4',options={'movie_timescale':'48000'}))
        target = out.add_stream('libx264',rate=rate,options={'crf':'16','preset':'veryfast'})
        target.width,target.height,target.pix_fmt = video.width,video.height,'yuv420p'
        target.codec_context.time_base = video.time_base
        sound = out.add_stream_from_template(tracks[0]) if tracks else None
        for frame in source.decode(video=0):
            at = float(frame.pts * frame.time_base - origin)
            if start <= at < end:
                box, occlusion = sign_at(keys,at)
                rect = pixelbox(box)
                base = frame.to_image().convert('RGBA')
                prior = base.copy()
                layer = Image.new('RGBA',(rect[2]-rect[0],rect[3]-rect[1]),(0,0,0,255) if spec.get('backplate') else (0,0,0,0))
                if logo:
                    item = logo.copy(); item.thumbnail(layer.size,Image.Resampling.LANCZOS)
                    layer.alpha_composite(item,((layer.width-item.width)//2,(layer.height-item.height)//2))
                else:
                    font_path = os.path.join(os.environ.get('WINDIR',r'C:\Windows'),'Fonts','msyhbd.ttc')
                    if not os.path.isfile(font_path): raise ValueError('no-font')
                    draw = ImageDraw.Draw(layer)
                    font = None
                    for size in range(max(8,layer.height),7,-1):
                        candidate = ImageFont.truetype(font_path,size)
                        bounds = draw.textbbox((0,0),text,font=candidate,stroke_width=1)
                        if bounds[2]-bounds[0] <= layer.width-4 and bounds[3]-bounds[1] <= layer.height-4:
                            font = candidate; break
                    if font is None: raise ValueError('sign-text-too-long')
                    draw.text(((layer.width-(bounds[2]-bounds[0]))/2-bounds[0],(layer.height-(bounds[3]-bounds[1]))/2-bounds[1]),
                              text,font=font,fill='white',stroke_width=1,stroke_fill='black')
                base.alpha_composite(layer,(rect[0],rect[1]))
                if occlusion:
                    r = pixelbox(occlusion)
                    base.paste(prior.crop(r),r)
                frame = av.VideoFrame.from_image(base.convert('RGB'))
                frame.pts = round((at) / video.time_base); frame.time_base = video.time_base
            else:
                frame.pts = round(at/video.time_base); frame.time_base = video.time_base
            frame.pict_type = 0
            out.mux(target.encode(frame))
        out.mux(target.encode())
        if sound:
            for packet in original_audio.demux(tracks[0]):
                if packet.size:
                    offset = round(audio_origin / packet.time_base)
                    if packet.pts is not None: packet.pts -= offset
                    if packet.dts is not None: packet.dts -= offset
                    packet.stream = sound
                    out.mux(packet)


def edit(path, source, dest, change):
    info = describe(source)
    video = source.streams.video[0]
    start = change.get("startSeconds", 0)
    end = change.get("endSeconds")
    if end is None:
        end = info["durationSeconds"]
    if not 0 <= start < end <= info["durationSeconds"] + 0.001:
        raise ValueError("bad-range")
    edges = [change.get(k, 0) for k in ("left", "top", "right", "bottom")]
    x, y, right, bottom = edges
    w, h = video.width - x - right, video.height - y - bottom
    if min(edges) < 0 or min(w, h) < 2 or w % 2 or h % 2:
        raise ValueError("bad-crop")
    speed = float(change.get("speed", 1.0))
    if not 0.25 <= speed <= 4:
        raise ValueError("bad-speed")
    replacement = change.get("replacementAudioPath")
    if replacement and (not isinstance(replacement, str) or not os.path.isabs(replacement) or not os.path.isfile(replacement)):
        raise ValueError("bad-audio")
    if replacement and not any(edges) and start == 0 and end >= info["durationSeconds"] - 0.000001 and speed == 1 and not change.get("stabilize"):
        replacement_audio_stream(source, dest, replacement, info["durationSeconds"])
        return
    if not any(edges) and start == 0 and end >= info["durationSeconds"] - 0.000001 and speed == 1 and not replacement and not change.get("stabilize"):
        if not change.get("mute"):
            raise ValueError("no-change")
        return mute(source, dest)

    rate = video.average_rate or video.guessed_rate
    if not rate:
        raise ValueError("invalid-video")
    origin = (video.start_time or 0) * video.time_base
    stop = origin + video.duration * video.time_base
    keep_audio = (source.streams.audio or replacement) and not change.get("mute")
    decode = source.decode(video=0)
    first = next((f for f in decode if not before_cut(float(f.pts * f.time_base - origin), start)), None)
    if first is None or not before_cut(float(first.pts * first.time_base - origin), end):
        raise ValueError("bad-range")
    base = first.pts * first.time_base

    stabilizer = None
    if change.get("stabilize"):
        try:
            stabilizer = av.filter.Graph()
            input_node = stabilizer.add_buffer(template=video)
            shaker = stabilizer.add("deshake")
            output_node = stabilizer.add("buffersink")
            input_node.link_to(shaker)
            shaker.link_to(output_node)
            stabilizer.configure()
        except (av.FFmpegError, ValueError) as error:
            raise ValueError("no-stabilizer") from error

    with open(dest, "xb") as file, av.open(file, "w", format="mp4") as output:
        target = output.add_stream("libx264", rate=rate, options={"crf": "16", "preset": "veryfast"})
        target.width, target.height, target.pix_fmt = w, h, "yuv420p"
        target.codec_context.time_base = video.time_base
        if keep_audio:
            if replacement:
                with open_media(replacement) as replacement_media:
                    if not replacement_media.streams.audio:
                        raise ValueError("no-audio")
                    audio = replacement_media.streams.audio[0]
            else:
                audio = source.streams.audio[0]
            sound = output.add_stream("aac", rate=audio.rate)
            sound.layout = "mono" if audio.channels == 1 else "stereo"
        def encode_frame(frame, timestamp):
            if any(edges):
                rgb = frame.to_ndarray(format="rgb24")[y:y+h, x:x+w].copy()
                frame = av.VideoFrame.from_ndarray(rgb, format="rgb24")
            frame.time_base = video.time_base
            frame.pts = round((timestamp - base) / (speed * video.time_base))
            frame.pict_type = 0
            output.mux(target.encode(frame))

        for frame in chain((first,), decode):
            timestamp = frame.pts * frame.time_base
            if not before_cut(float(timestamp - origin), end):
                stop = timestamp
                break
            if stabilizer is None:
                encode_frame(frame, timestamp)
                continue
            stabilizer.push(frame)
            while True:
                try:
                    corrected = stabilizer.pull()
                except (av.BlockingIOError, av.EOFError):
                    break
                corrected_time = corrected.pts * corrected.time_base
                encode_frame(corrected, corrected_time)
        if stabilizer is not None:
            stabilizer.push(None)
            while True:
                try:
                    corrected = stabilizer.pull()
                except (av.BlockingIOError, av.EOFError):
                    break
                corrected_time = corrected.pts * corrected.time_base
                encode_frame(corrected, corrected_time)
        output.mux(target.encode())
        if keep_audio:
            output_duration = float((stop - base) / speed)
            audio_segment(replacement or path, output, sound, base if not replacement else 0,
                          stop if not replacement else (stop - base), speed, output_duration)


def run(path, dest, change):
    with open_media(path) as source:
        if "previewEdge" in change:
            return snapshot(source, dest, change["startSeconds"], change["previewEdge"], change["endSeconds"])
        if "positionSeconds" in change:
            return snapshot(source, dest, change["positionSeconds"])
        if change.get("sign"):
            sign_edit(path, source, dest, change["sign"], change.get("signAudioPath"))
        else:
            edit(path, source, dest, change)
    with open_media(dest) as output:
        return describe(output)


if __name__ == "__main__":
    try:
        print(json.dumps(run(sys.argv[1], sys.argv[2], json.loads(sys.argv[3]))))
    except (ValueError, OSError, IndexError, av.FFmpegError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
