"""CPU-only contract checks for Local AI H3 checkpoint serialization.

Run with the installed ComfyUI venv and its checkout path.  This never starts
ComfyUI, loads a model, or touches CUDA.
"""

import argparse
import importlib.util
import os
import pathlib
import tempfile

import torch


def load_module(comfy_root, module_path):
    import sys

    sys.path.insert(0, str(comfy_root))
    spec = importlib.util.spec_from_file_location("local_ai_h3_checkpoint_test", module_path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def expect_error(action, text):
    try:
        action()
    except (ValueError, FileNotFoundError) as error:
        assert text in str(error), error
        return
    raise AssertionError(f"Expected error containing {text!r}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--comfy-root", required=True, type=pathlib.Path)
    parser.add_argument("--module-path", type=pathlib.Path)
    args = parser.parse_args()
    source = args.module_path or pathlib.Path(__file__).with_name("__init__.py")
    module = load_module(args.comfy_root, source)

    import comfy.nested_tensor
    import comfy.utils
    import folder_paths

    original_output = folder_paths.get_output_directory()
    with tempfile.TemporaryDirectory(prefix="local-ai-h3-checkpoint-") as temp:
        folder_paths.set_output_directory(temp)
        try:
            video = torch.arange(1 * 24 * 2 * 2 * 2, dtype=torch.float32).reshape(1, 24, 2, 2, 2)
            audio = torch.arange(1 * 32 * 2 * 3, dtype=torch.float32).reshape(1, 32, 2, 3)
            # H3 saves after unpacking the packed solver state; those streams
            # are views of one storage in production, not independent tensors.
            packed, _ = comfy.utils.pack_latents((video, audio))
            viewed_video, viewed_audio = comfy.utils.unpack_latents(
                packed, [tuple(video.shape), tuple(audio.shape)])
            state = comfy.nested_tensor.NestedTensor((viewed_video, viewed_audio))
            run_id = "1" * 32
            workflow_sha = "2" * 64
            schedule_sha = "3" * 64

            path = module._save_checkpoint(
                state, run_id, workflow_sha, 17, 10, 5, 5, schedule_sha)
            assert path.endswith("local-ai\\checkpoints\\" + run_id + "_step5.h3latent")
            assert os.path.isfile(path)
            assert not os.path.exists(path + ".part")

            restored = module._load_checkpoint(
                run_id, workflow_sha, 17, 10, 5, 5, schedule_sha, (video, audio))
            restored_video, restored_audio = restored.unbind()
            assert torch.equal(restored_video, video)
            assert torch.equal(restored_audio, audio)
            assert restored_video.dtype is video.dtype
            assert restored_audio.dtype is audio.dtype

            expect_error(
                lambda: module._load_checkpoint(
                    run_id, "4" * 64, 17, 10, 5, 5, schedule_sha, (video, audio)),
                "workflow_sha256")
            expect_error(
                lambda: module._load_checkpoint(
                    run_id, workflow_sha, 17, 10, 5, 5, schedule_sha,
                    (video[:, :, :1], audio)),
                "本轮任务的形状")
            expect_error(
                lambda: module._save_checkpoint(state, "bad", workflow_sha, 17, 10, 5, 5, schedule_sha),
                "run_id")
            os.remove(path)
            pathlib.Path(path + ".part").write_bytes(b"incomplete")
            expect_error(
                lambda: module._load_checkpoint(
                    run_id, workflow_sha, 17, 10, 5, 5, schedule_sha, (video, audio)),
                "未找到")
        finally:
            folder_paths.set_output_directory(original_output)

    assert "LocalAiH3CheckpointSampler" in module.NODE_CLASS_MAPPINGS
    verify_raw_euler_resume(module)
    print("PASS local-ai-h3-checkpoint CPU format contract")


def verify_raw_euler_resume(module):
    """A segment restart must continue from raw x, without replaying step zero."""
    import comfy.utils

    class Sampling:
        @staticmethod
        def noise_scaling(sigma, noise, latent_image, max_denoise):
            assert max_denoise is True
            return noise

    class Inner:
        model_sampling = Sampling()

    class Model:
        inner_model = Inner()

        def __call__(self, x, sigma, model_options=None, seed=None):
            return torch.zeros_like(x)

    video = torch.ones((1, 24, 2, 2, 2), dtype=torch.float32)
    audio = torch.ones((1, 32, 2, 3), dtype=torch.float32)
    packed, shapes = comfy.utils.pack_latents((video, audio))
    sigmas = torch.tensor((1.0, 0.75, 0.5, 0.0), dtype=torch.float32)
    checkpoints = {}
    full_callbacks = []
    full = module._RawEulerSampler(
        0,
        2,
        shapes,
        lambda state, step: checkpoints.setdefault(step, state),
    ).sample(
        Model(), sigmas, {},
        lambda index, *_: full_callbacks.append(index),
        packed, packed)
    assert set(checkpoints) == {2}
    assert full_callbacks == [0, 1, 2]
    resume_callbacks = []
    resume_raw = comfy.nested_tensor.NestedTensor(checkpoints[2].unbind())
    resumed = module._RawEulerSampler(
        2,
        2,
        shapes,
        lambda state, step: (_ for _ in ()).throw(AssertionError("unexpected later checkpoint")),
        resume_raw=resume_raw,
    ).sample(
        Model(), sigmas, {},
        lambda index, *_: resume_callbacks.append(index),
        packed, packed)
    assert torch.equal(full, resumed), "raw H3 resume changed the final sampler state"
    assert resume_callbacks == [2]

    if torch.cuda.is_available():
        # A safetensors checkpoint is CPU resident.  The resumed raw state
        # must move to the active run's sampler device before Euler combines
        # it with CUDA sigmas.
        resumed_cuda = module._RawEulerSampler(
            2,
            2,
            shapes,
            lambda state, step: (_ for _ in ()).throw(AssertionError("unexpected later checkpoint")),
            resume_raw=resume_raw,
        ).sample(Model(), sigmas.cuda(), {}, None, packed.cuda(), packed.cuda())
        assert resumed_cuda.device.type == "cuda"
        assert resumed_cuda.dtype == packed.dtype
        assert torch.equal(full, resumed_cuda.cpu())
        print("PASS local-ai-h3-checkpoint CPU-to-CUDA resume device contract")


if __name__ == "__main__":
    main()
