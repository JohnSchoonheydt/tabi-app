"""Makes one clip with LTX-2.5 and exits. Run by video_service.py with the Python environment of LTX-2
(github.com/Lightricks/LTX-2); the job comes as JSON on standard input:
{"prompt", "shape": "wide" | "tall", "photo": path or null, "out": path, "seed"}. VIDEO_MODELS is the folder with the model's
files, laid out as in the repository unsloth/LTX-2.5 on Hugging Face."""
import json, os, sys

FRAMES = 121                            # at 24 a second: 5 seconds
SIZES = {"wide": (1280, 704), "tall": (704, 1280)}
AREA = 1280 * 704                       # what fits in 32 GB with the 8-bit model; both sides must be multiples of 64


def size_for(w, h):
    """The clip size nearest to a photo's own proportions, so that little of it is cut off."""
    best = None
    for cw in range(704, 1281, 64):
        ch = min(1280, max(704, AREA // cw // 64 * 64))
        for side in (ch, ch + 64):
            if side <= 1280 and cw * side <= AREA * 1.03:
                off = max(cw / side / (w / h), (w / h) / (cw / side))
                if best is None or (off, -cw * side) < best[0]:
                    best = ((off, -cw * side), (cw, side))
    return best[1]


def fitted(path):
    """The photo upright, cut to the clip's proportions and size. Returns (path of the copy, width, height)."""
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 40_000_000
    with Image.open(path, formats=("JPEG", "PNG")) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        w, h = size_for(*im.size)
        im = ImageOps.fit(im, (w, h), Image.Resampling.LANCZOS)
    im.save(path, format="PNG")
    return path, w, h


def arguments(job, models):
    w, h = SIZES[job["shape"]]
    photo = []
    if job.get("photo"):
        path, w, h = fitted(job["photo"])
        photo = ["--image", path, "0", "1.0"]
    return ["--transformer-path", models + "/diffusion_models/ltx-2.5-22b-distilled-transformer-bf16.safetensors",
            "--text-encoder-path", models + "/text_encoders/gemma4-12b-with-proj-ltx-2.5-bf16.safetensors",
            "--video-vae-path", models + "/vae/ltx-2.5-video-vae-conv-bf16.safetensors",
            "--audio-vae-path", models + "/vae/ltx-2.5-audio-vae-bf16.safetensors",
            "--spatial-upsampler-path", models + "/latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors",
            "--quantization", "fp8-cast", "--width", str(w), "--height", str(h), "--num-frames", str(FRAMES),
            "--seed", str(job["seed"]), "--output-path", job["out"], "--prompt=" + job["prompt"]] + photo


if __name__ == "__main__":
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    import runpy
    sys.argv = ["distilled"] + arguments(json.load(sys.stdin), os.environ["VIDEO_MODELS"])
    runpy.run_module("ltx_pipelines.distilled", run_name="__main__", alter_sys=False)
