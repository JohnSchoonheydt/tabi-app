"""Makes pictures with words in them, with Qwen-Image, and exits. Run by video_service.py with a Python environment that has
diffusers; the job comes as JSON on standard input: {"prompt", "words", "shape": "wide" | "tall", "outs": [paths], "seed"}: one
picture for each path. VIDEO_STILLS is the folder with the model, with the 8-step Lightning weights merged in (README.md)."""
import json, os, re, sys

import make_clip

STEPS = 8


# What only a film has. Left in, the picture shows a camera and floating notes.
FILM = re.compile(r"camera|\b(?:sounds?|music|melody|chimes?|audio|noise|wind|crackl\w*|cheer(?:s|ing))\b", re.I)


def asked(job):
    parts = [p for p in re.split(r"(?<=[.,;])\s+", job["prompt"]) if not FILM.search(p)]
    scene = " ".join(parts).rstrip(" ,;.") or job["prompt"]
    return '%s. The writing reads "%s", large, sharp and easy to read. Ultra HD, cinematic composition.' % (scene, job["words"])


if __name__ == "__main__":
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    import torch
    from diffusers import DiffusionPipeline
    from diffusers.hooks import apply_group_offloading
    job = json.load(sys.stdin)
    pipe = DiffusionPipeline.from_pretrained(os.environ["VIDEO_STILLS"], torch_dtype=torch.bfloat16, local_files_only=True)
    gpu, ram = torch.device("cuda"), torch.device("cpu")
    # The model is larger than the GPU: its layers go there in turn.
    pipe.transformer.enable_group_offload(onload_device=gpu, offload_device=ram, offload_type="leaf_level", use_stream=True)
    apply_group_offloading(pipe.text_encoder, onload_device=gpu, offload_device=ram, offload_type="block_level", num_blocks_per_group=4)
    pipe.vae.to(gpu)
    w, h = make_clip.SIZES[job["shape"]]
    for i, out in enumerate(job["outs"]):
        pipe(prompt=asked(job), num_inference_steps=STEPS, true_cfg_scale=1.0, width=w, height=h,
             generator=torch.Generator("cpu").manual_seed(job["seed"] + i)).images[0].save(out, format="PNG")
