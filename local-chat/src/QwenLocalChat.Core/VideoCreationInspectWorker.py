import json
import os
import sys


def empty(reason):
    return {
        "width": 0, "height": 0, "durationSeconds": None, "hasAudio": None,
        "averageLuma": None, "subjectCoverage": None, "motionScore": None,
        "faceCandidateCount": 0, "sampledFrames": 0, "evidence": reason,
    }


def image_metrics(array):
    import numpy as np
    if array.ndim == 2:
        rgb = np.stack((array, array, array), axis=-1)
    else:
        rgb = array[..., :3]
    rgb = rgb.astype(np.float32)
    luma = (rgb[..., 0] * .2126 + rgb[..., 1] * .7152 + rgb[..., 2] * .0722) / 255.0
    # This is a measured salience proxy, not an object label. It only says how
    # much of the frame departs from its broad background illumination.
    low = luma[::max(1, luma.shape[0] // 32), ::max(1, luma.shape[1] // 32)]
    background = float(np.median(low))
    coverage = float(np.mean(np.abs(luma - background) > .12))
    return float(np.mean(luma)), coverage


def inspect_image(path):
    from PIL import Image
    import numpy as np
    with Image.open(path) as image:
        width, height = image.size
        image.thumbnail((512, 512))
        luma, coverage = image_metrics(np.asarray(image.convert("RGB")))
    return {
        "width": width, "height": height, "durationSeconds": None, "hasAudio": False,
        "averageLuma": luma, "subjectCoverage": coverage, "motionScore": None,
        "faceCandidateCount": 0, "sampledFrames": 1,
        "evidence": "decoded image: geometry, mean luminance, and contrast-area proxy",
    }


def inspect_av(path):
    import av
    import numpy as np
    with av.open(path, options={"protocol_whitelist": "file"}) as container:
        videos = [stream for stream in container.streams if stream.type == "video"]
        audios = [stream for stream in container.streams if stream.type == "audio"]
        duration = None
        if container.duration is not None:
            duration = float(container.duration / av.time_base)
        if not videos:
            return {
                "width": 0, "height": 0, "durationSeconds": duration, "hasAudio": bool(audios),
                "averageLuma": None, "subjectCoverage": None, "motionScore": None,
                "faceCandidateCount": 0, "sampledFrames": 0,
                "evidence": "decoded audio container metadata",
            }
        stream = videos[0]
        width, height = stream.codec_context.width, stream.codec_context.height
        samples = []
        previous = None
        changes = []
        # Sample the first few frames. This avoids a
        # full media scan and reports only coarse motion, never a semantic action.
        for frame in container.decode(stream):
            if len(samples) >= 3:
                break
            image = frame.to_ndarray(format="rgb24")
            stride_y = max(1, image.shape[0] // 256)
            stride_x = max(1, image.shape[1] // 256)
            sample = image[::stride_y, ::stride_x]
            samples.append(sample)
            if previous is not None:
                h = min(previous.shape[0], sample.shape[0])
                w = min(previous.shape[1], sample.shape[1])
                changes.append(float(np.mean(np.abs(previous[:h, :w].astype(np.float32) - sample[:h, :w].astype(np.float32))) / 255.0))
            previous = sample
        if not samples:
            return empty("video stream had no decodable frames")
        luma, coverage = image_metrics(samples[0])
        return {
            "width": width, "height": height, "durationSeconds": duration, "hasAudio": bool(audios),
            "averageLuma": luma, "subjectCoverage": coverage,
            "motionScore": float(sum(changes) / len(changes)) if changes else None,
            "faceCandidateCount": 0, "sampledFrames": len(samples),
            "evidence": "decoded video: stream geometry, audio stream, up to three frames, luminance, contrast-area proxy, and coarse frame difference",
        }


def main():
    path = sys.argv[1]
    extension = os.path.splitext(path)[1].lower()
    try:
        if extension in {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".wav", ".mp3", ".aac", ".flac", ".m4a", ".ogg"}:
            result = inspect_av(path)
        else:
            result = inspect_image(path)
    except Exception as error:
        result = empty("offline decoder unavailable: " + type(error).__name__)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
