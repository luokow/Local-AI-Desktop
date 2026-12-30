"""Local AI short-clip worker. Read a single local file, write one new file, never call ComfyUI."""
import json
import os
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
        edit(path, source, dest, change)
    with open_media(dest) as output:
        return describe(output)


if __name__ == "__main__":
    try:
        print(json.dumps(run(sys.argv[1], sys.argv[2], json.loads(sys.argv[3]))))
    except (ValueError, OSError, IndexError, av.FFmpegError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
