"""Atomic resumable sampling for the local MiniMax H3 AV workflow.

The stock SaveLatent node only accepts one contiguous tensor.  MiniMax H3
uses a NestedTensor containing separate video and audio streams, so this
node persists the raw packed sampler state at deterministic Euler boundaries.
"""

import hashlib
import json
import os
import re

import safetensors
import safetensors.torch
import torch

import comfy.model_management
import comfy.nested_tensor
import comfy.sample
import comfy.samplers
import comfy.utils
import comfy.k_diffusion.sampling
import folder_paths
import latent_preview


FORMAT_VERSION = "local-ai-h3-checkpoint-v1"
CHECKPOINT_DIRECTORY = os.path.join("local-ai", "checkpoints")
RUN_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def _require_run_id(value):
    if not isinstance(value, str) or RUN_ID_PATTERN.fullmatch(value) is None:
        raise ValueError("run_id 必须是 32 位小写十六进制标识。")
    return value


def _require_sha256(value, field_name):
    if not isinstance(value, str) or SHA256_PATTERN.fullmatch(value) is None:
        raise ValueError(f"{field_name} 必须是 64 位小写 SHA-256。")
    return value


def _checkpoint_path(run_id, completed_step):
    _require_run_id(run_id)
    if not isinstance(completed_step, int) or completed_step <= 0:
        raise ValueError("检查点步数必须为正整数。")
    return os.path.join(
        folder_paths.get_output_directory(),
        CHECKPOINT_DIRECTORY,
        f"{run_id}_step{completed_step}.h3latent",
    )


def _tensor_sha256(tensor):
    value = tensor.detach().to(device="cpu", dtype=torch.float32).contiguous()
    return hashlib.sha256(value.numpy().tobytes()).hexdigest()


def _metadata_value(metadata, key):
    value = metadata.get(key)
    if not isinstance(value, str):
        raise ValueError(f"H3 检查点缺少元数据 {key}。")
    return value


def _serialize_shape(tensor):
    return json.dumps(list(tensor.shape), separators=(",", ":"))


def _validate_streams(video, audio):
    if video.ndim != 5 or audio.ndim != 4:
        raise ValueError("H3 检查点必须包含五维视频 latent 和四维音频 latent。")
    if video.shape[0] != audio.shape[0]:
        raise ValueError("H3 音视频 latent 的 batch 大小不一致。")


def _save_checkpoint(raw_state, run_id, workflow_sha256, seed, steps, segment_size, completed_step, schedule_sha256):
    streams = raw_state.unbind()
    if len(streams) != 2:
        raise ValueError("MiniMax H3 检查点只支持视频和音频两路 latent。")
    video, audio = streams
    _validate_streams(video, audio)
    _require_run_id(run_id)
    _require_sha256(workflow_sha256, "workflow_sha256")
    _require_sha256(schedule_sha256, "schedule_sha256")
    if completed_step <= 0 or completed_step >= steps:
        raise ValueError("只保存尚未完成的 H3 采样边界。")

    path = _checkpoint_path(run_id, completed_step)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".part"
    if os.path.exists(temporary):
        os.remove(temporary)
    payload = {
        # unpack_latents returns views into one packed storage.  Clone each
        # stream so the atomic file has independent immutable tensor buffers.
        "video": video.detach().to(device="cpu").contiguous().clone(),
        "audio": audio.detach().to(device="cpu").contiguous().clone(),
    }
    metadata = {
        "format": FORMAT_VERSION,
        "run_id": run_id,
        "workflow_sha256": workflow_sha256,
        "seed": str(seed),
        "steps": str(steps),
        "segment_size": str(segment_size),
        "completed_step": str(completed_step),
        "schedule_sha256": schedule_sha256,
        "video_shape": _serialize_shape(payload["video"]),
        "audio_shape": _serialize_shape(payload["audio"]),
        "video_dtype": str(payload["video"].dtype),
        "audio_dtype": str(payload["audio"].dtype),
    }
    try:
        safetensors.torch.save_file(payload, temporary, metadata=metadata)
        with safetensors.safe_open(temporary, framework="pt", device="cpu") as handle:
            if set(handle.keys()) != {"audio", "video"}:
                raise ValueError("H3 检查点包含未知或缺失的 tensor 键。")
            saved = handle.metadata() or {}
            if saved.get("format") != FORMAT_VERSION:
                raise ValueError("H3 检查点格式验证失败。")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    return path


def _load_checkpoint(run_id, workflow_sha256, seed, steps, segment_size, completed_step,
                     schedule_sha256, expected_streams):
    path = _checkpoint_path(run_id, completed_step)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"未找到 H3 第 {completed_step} 步检查点。", path)
    with safetensors.safe_open(path, framework="pt", device="cpu") as handle:
        metadata = handle.metadata() or {}
        expected = {
            "format": FORMAT_VERSION,
            "run_id": run_id,
            "workflow_sha256": workflow_sha256,
            "seed": str(seed),
            "steps": str(steps),
            "segment_size": str(segment_size),
            "completed_step": str(completed_step),
            "schedule_sha256": schedule_sha256,
        }
        for key, value in expected.items():
            if _metadata_value(metadata, key) != value:
                raise ValueError(f"H3 检查点元数据不匹配：{key}。")
        if set(handle.keys()) != {"audio", "video"}:
            raise ValueError("H3 检查点包含未知或缺失的 tensor 键。")
        video = handle.get_tensor("video")
        audio = handle.get_tensor("audio")
    _validate_streams(video, audio)
    if _metadata_value(metadata, "video_shape") != _serialize_shape(video):
        raise ValueError("H3 视频 latent 形状不匹配。")
    if _metadata_value(metadata, "audio_shape") != _serialize_shape(audio):
        raise ValueError("H3 音频 latent 形状不匹配。")
    if _metadata_value(metadata, "video_dtype") != str(video.dtype):
        raise ValueError("H3 视频 latent 类型不匹配。")
    if _metadata_value(metadata, "audio_dtype") != str(audio.dtype):
        raise ValueError("H3 音频 latent 类型不匹配。")
    expected_video, expected_audio = expected_streams
    for saved, expected, stream_name in (
            (video, expected_video, "视频"), (audio, expected_audio, "音频")):
        if tuple(saved.shape) != tuple(expected.shape):
            raise ValueError(f"H3 {stream_name} latent 与本轮任务的形状不匹配。")
        if saved.dtype != expected.dtype:
            raise ValueError(f"H3 {stream_name} latent 与本轮任务的类型不匹配。")
    print(f"[Local AI H3 Checkpoint] restored run_id={run_id} start_step={completed_step}")
    return comfy.nested_tensor.NestedTensor((video, audio))


class _RawEulerSampler(comfy.samplers.Sampler):
    """Euler sampler that saves raw packed state after each requested boundary."""

    def __init__(self, start_at_step, segment_size, latent_shapes, checkpoint, resume_raw=None):
        self.start_at_step = start_at_step
        self.segment_size = segment_size
        self.latent_shapes = latent_shapes
        self.checkpoint = checkpoint
        self.resume_raw = resume_raw

    def sample(self, model_wrap, sigmas, extra_args, callback, noise, latent_image=None,
               denoise_mask=None, disable_pbar=False):
        extra_args["denoise_mask"] = denoise_mask
        model_sampling = model_wrap.inner_model.model_sampling
        if self.start_at_step:
            # `noise` remains the normal deterministic noise passed through
            # sample_custom for conditioner/media setup.  Only the solver's
            # internal raw x is replaced with the checkpointed state.
            current, _ = comfy.utils.pack_latents(self.resume_raw.unbind())
            # safetensors loads on CPU.  sample_custom has already packed the
            # current run's noise on the active sampler device; use it as the
            # authoritative device/dtype so Euler never mixes CPU x with CUDA
            # sigmas (and keep the run's precision policy intact).
            current = current.to(device=noise.device, dtype=noise.dtype)
        else:
            current = model_sampling.noise_scaling(
                sigmas[0], noise, latent_image, max_denoise=True)

        model_k = comfy.samplers.KSamplerX0Inpaint(model_wrap, sigmas)
        model_k.latent_image = latent_image
        model_k.noise = noise
        total_steps = len(sigmas) - 1
        step = self.start_at_step
        while step < total_steps:
            end = min(step + self.segment_size, total_steps)
            segment_sigmas = sigmas[step:end + 1]

            def segment_callback(event):
                if callback is not None:
                    callback(step + event["i"], event["denoised"], event["x"], total_steps)

            current = comfy.k_diffusion.sampling.sample_euler(
                model_k,
                current,
                segment_sigmas,
                extra_args=extra_args,
                callback=segment_callback,
                disable=disable_pbar,
            )
            step = end
            if step < total_steps:
                streams = comfy.utils.unpack_latents(current, self.latent_shapes)
                self.checkpoint(comfy.nested_tensor.NestedTensor(streams), step)
        return current


class LocalAiH3CheckpointSampler:
    """Sample MiniMax H3 in resumable Euler segments with atomic AV checkpoints."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "model": ("MODEL",),
            "seed": ("INT", {"default": 0, "min": 0, "max": 0xffffffffffffffff}),
            "steps": ("INT", {"default": 20, "min": 2, "max": 10000}),
            "cfg": ("FLOAT", {"default": 1.0, "min": 0.0, "max": 100.0, "step": 0.1}),
            "sampler_name": (["euler"],),
            "scheduler": (["simple"],),
            "positive": ("CONDITIONING",),
            "negative": ("CONDITIONING",),
            "latent_image": ("LATENT",),
            "denoise": ("FLOAT", {"default": 1.0, "min": 1.0, "max": 1.0, "step": 0.01}),
            "run_id": ("STRING", {"default": "0" * 32}),
            "workflow_sha256": ("STRING", {"default": "0" * 64}),
            "segment_size": ("INT", {"default": 5, "min": 1, "max": 1000}),
            "start_at_step": ("INT", {"default": 0, "min": 0, "max": 9999}),
        }}

    RETURN_TYPES = ("LATENT",)
    FUNCTION = "sample"
    CATEGORY = "model/sampling/local-ai"

    def sample(self, model, seed, steps, cfg, sampler_name, scheduler, positive, negative,
               latent_image, denoise, run_id, workflow_sha256, segment_size, start_at_step):
        if sampler_name != "euler" or scheduler != "simple" or denoise != 1.0:
            raise ValueError("H3 检查点仅支持 euler、simple 和 denoise=1。")
        _require_run_id(run_id)
        _require_sha256(workflow_sha256, "workflow_sha256")
        if start_at_step < 0 or start_at_step >= steps:
            raise ValueError("start_at_step 必须位于 0 到 steps 之间。")
        if segment_size <= 0:
            raise ValueError("segment_size 必须为正整数。")
        samples = latent_image.get("samples")
        if not isinstance(samples, comfy.nested_tensor.NestedTensor):
            raise ValueError("LocalAiH3CheckpointSampler 仅接受 MiniMax H3 双流 NestedTensor latent。")
        streams = samples.unbind()
        if len(streams) != 2:
            raise ValueError("LocalAiH3CheckpointSampler 仅接受视频和音频两路 latent。")
        _validate_streams(*streams)
        latent_shapes = [tuple(stream.shape) for stream in streams]
        schedule = comfy.samplers.KSampler(
            model, steps=steps, device=model.load_device, sampler="euler", scheduler="simple",
            denoise=1.0, model_options=model.model_options).sigmas
        schedule_sha256 = _tensor_sha256(schedule)
        noise = comfy.sample.prepare_noise(samples, seed)
        resume_raw = None
        if start_at_step:
            resume_raw = _load_checkpoint(
                run_id, workflow_sha256, seed, steps, segment_size, start_at_step,
                schedule_sha256, streams)

        def checkpoint(raw_state, completed_step):
            _save_checkpoint(
                raw_state, run_id, workflow_sha256, seed, steps, segment_size,
                completed_step, schedule_sha256)

        sampler = _RawEulerSampler(
            start_at_step, segment_size, latent_shapes, checkpoint, resume_raw=resume_raw)
        callback = latent_preview.prepare_callback(model, steps)
        output = comfy.sample.sample_custom(
            model, noise, cfg, sampler, schedule, positive, negative, samples,
            callback=callback, disable_pbar=not comfy.utils.PROGRESS_BAR_ENABLED, seed=seed)
        result = latent_image.copy()
        result["samples"] = output
        return (result,)


NODE_CLASS_MAPPINGS = {
    "LocalAiH3CheckpointSampler": LocalAiH3CheckpointSampler,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "LocalAiH3CheckpointSampler": "Local AI H3 Checkpoint Sampler",
}
