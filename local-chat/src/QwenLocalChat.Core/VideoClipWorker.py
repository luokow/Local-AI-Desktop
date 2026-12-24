"""Local AI short-clip worker. Read a single local file, write one new file, never call ComfyUI."""
import json
import sys
from itertools import chain
from fractions import Fraction

import av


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


def snapshot(source, dest, seconds):
    info = describe(source)
    if not 0 <= seconds <= info["durationSeconds"] + 0.1:
        raise ValueError("bad-range")
    chosen = None
    first = None
    for index, frame in enumerate(source.decode(video=0)):
        timestamp = frame.pts * frame.time_base
        if first is None:
            first = timestamp
        # The displayed frame covers [pts, next_pts). The player can stop at the end of the track.
        if float(timestamp - first) > seconds + 0.00000005:
            break
        chosen = frame
        info.update(frameSeconds=float(timestamp - first), frameIndex=index)
    if chosen is None:
        raise ValueError("invalid-video")
    with open(dest, "xb") as file:
        chosen.to_image().save(file, format="PNG")
    return info


def audio_segment(path, output, target, start, stop):
    rate, layout = target.rate, target.layout.name
    convert = av.AudioResampler(format="fltp", layout=layout, rate=rate)
    with open_media(path) as source:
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
                output.mux(target.encode(part))
    output.mux(target.encode())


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
    if not any(edges) and start == 0 and end >= info["durationSeconds"] - 0.000001:
        if not change.get("mute"):
            raise ValueError("no-change")
        return mute(source, dest)

    rate = video.average_rate or video.guessed_rate
    if not rate:
        raise ValueError("invalid-video")
    origin = (video.start_time or 0) * video.time_base
    stop = origin + video.duration * video.time_base
    keep_audio = source.streams.audio and not change.get("mute")
    decode = source.decode(video=0)
    first = next((f for f in decode if float(f.pts * f.time_base - origin) + 1e-8 >= start), None)
    if first is None or float(first.pts * first.time_base - origin) >= end - 1e-8:
        raise ValueError("bad-range")
    base = first.pts * first.time_base

    with open(dest, "xb") as file, av.open(file, "w", format="mp4") as output:
        target = output.add_stream("libx264", rate=rate, options={"crf": "16", "preset": "veryfast"})
        target.width, target.height, target.pix_fmt = w, h, "yuv420p"
        target.codec_context.time_base = video.time_base
        if keep_audio:
            audio = source.streams.audio[0]
            sound = output.add_stream("aac", rate=audio.rate)
            sound.layout = "mono" if audio.channels == 1 else "stereo"
        for frame in chain((first,), decode):
            timestamp = frame.pts * frame.time_base
            if float(timestamp - origin) >= end - 1e-8:
                stop = timestamp
                break
            if any(edges):
                rgb = frame.to_ndarray(format="rgb24")[y:y+h, x:x+w].copy()
                frame = av.VideoFrame.from_ndarray(rgb, format="rgb24")
            frame.time_base = video.time_base
            frame.pts = round((timestamp - base) / video.time_base)
            frame.pict_type = 0
            output.mux(target.encode(frame))
        output.mux(target.encode())
        if keep_audio:
            audio_segment(path, output, sound, base, stop)


def run(path, dest, change):
    with open_media(path) as source:
        if "positionSeconds" in change:
            return snapshot(source, dest, change["positionSeconds"])
        edit(path, source, dest, change)
    with open_media(dest) as output:
        return describe(output)


if __name__ == "__main__":
    try:
        print(json.dumps(run(sys.argv[1], sys.argv[2], json.loads(sys.argv[3]))))
    except (ValueError, OSError, IndexError, av.FFmpegError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
