"""Makes one clip with LTX-2.5 and exits. Run by video_service.py with the Python environment of LTX-2
(github.com/Lightricks/LTX-2); the job comes as JSON on standard input:
{"prompt", "shape": "wide" | "tall", "photo": path or null, "out": path, "seed", "words": text or ""}. VIDEO_MODELS is the
folder with the model's files, laid out as in the repository unsloth/LTX-2.5 on Hugging Face.

The sound is brought to a usual loudness: left alone, the model's clips differ by 50 dB and some are all but silent.
The model cannot spell: it leaves words out and misspells them, so `words` are drawn on the finished frames, in the font
file VIDEO_FONT."""
import itertools, json, os, re, sys

FPS = 24                                # the number of frames must be a multiple of 8, and one more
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


# ---------- words on the picture ----------
CJK = "\u3005-\u3007\u3040-\u30ff\u3400-\u9fff"


def pieces(words):
    """What a line may be broken into: what stands between spaces, and in Japanese and Chinese also after 、。！？ and, where
    a stretch is long, before a new word (kanji after kana) or else anywhere. Each as (text, space before it)."""
    out = []
    for word in words.split():
        parts = [word]
        for split in ("(?<=[、。！？])(?![、。！？」』）])", "(?<=[\u3040-\u309f])(?=[\u4e00-\u9fff])", "(?<=[%s])(?=[%s])(?![ぁぃぅぇぉっゃゅょァィゥェォッャュョー々])" % (CJK, CJK)):
            parts = [q for p in parts for q in (re.split(split, p) if len(p) > 10 and re.search("[%s]" % CJK, p) else [p]) if q]
        out += [(q, bool(out) and i == 0) for i, q in enumerate(parts)]
    return out


def broken(words, n, width):
    """The words on n lines, as even as can be; None when there are too few pieces. width(text) measures."""
    parts = pieces(words)
    if len(parts) < n:
        return None
    best = None
    for cuts in itertools.combinations(range(1, len(parts)), n - 1):
        ends = (0,) + cuts + (len(parts),)
        lines = ["".join((" " if space else "") + text for text, space in parts[a:b]).strip() for a, b in zip(ends, ends[1:])]
        longest = max(map(width, lines))
        if best is None or longest < best[0]:
            best = (longest, lines)
    return best[1]


def laid_out(words, w, h, width):
    """(font size, lines): as large as fits in the lower part of the picture. width(text) is for a font of size 100."""
    largest, best = round(min(w, h) * .19), None
    for n in (1, 2, 3):
        lines = broken(words, n, width)
        if lines:
            size = int(min(largest, w * .88 / max(map(width, lines)) * 100, h * .42 / n / 1.15))
            if best is None or size > best[0] * 1.15:       # another line must be worth it
                best = (size, lines)
    return best


def drawn(words, w, h):
    """The words as a picture of the clip's size, clear around them: white, with a dark edge and shadow."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    def font(size):
        # Basic layout: the other engine fails on characters the font lacks.
        return ImageFont.truetype(os.environ["VIDEO_FONT"], size, layout_engine=ImageFont.Layout.BASIC)
    size, lines = laid_out(words, w, h, font(100).getlength)
    big, layer = font(size), Image.new("RGBA", (w, h), (0, 0, 0, 0))

    def write(color, edge, edge_color):
        draw = ImageDraw.Draw(layer)
        for i, line in enumerate(reversed(lines)):
            draw.text((w / 2, h * .92 - size * (.2 + 1.15 * i)), line, font=big, anchor="ms", fill=color, stroke_width=edge, stroke_fill=edge_color)
    write((0, 0, 0, 255), max(2, size // 12), (0, 0, 0, 255))
    layer = layer.filter(ImageFilter.GaussianBlur(size / 11))
    write((255, 255, 255, 255), max(1, size // 30), (20, 20, 30, 255))
    return layer


def with_words(segments, words):
    """The model's finished frames (RGB from 0 to 1, as frames x height x width x 3) with the words on them."""
    import dataclasses
    import numpy
    import torch
    color = alpha = None
    for segment in segments:
        video = segment.video
        if color is None:
            _, h, w, _ = video.shape
            layer = torch.from_numpy(numpy.array(drawn(words, w, h))).to(video.device, torch.float32) / 255
            alpha = layer[..., 3:]
            color = layer[..., :3] * alpha
        yield dataclasses.replace(segment, video=(video * (1 - alpha) + color).to(video.dtype))


# ---------- sound ----------
LOUDNESS, PEAK = -16.0, -1.0            # LUFS, as on most phones and sites; dB below full scale
LOUDER = 24.0                           # dB at most: what is quieter than that is a hum, and would be a loud one


def louder_by(loudness, peak):
    """dB to add to a sound of this loudness (LUFS) and highest peak (dB below full scale)."""
    if loudness < -100:
        return 0.0
    return min(LOUDNESS - loudness, PEAK - peak, LOUDER)


def loudness_of(waveform, rate):
    """LUFS of a whole sound (channels x samples), as in ITU-R BS.1770: what the ear hears best counts most, pauses do not."""
    import torch
    x = waveform.detach().to("cpu", torch.float64).reshape(-1, waveform.shape[-1])
    z = torch.exp(-2j * torch.pi * torch.fft.rfftfreq(x.shape[-1], 1 / rate).to(torch.float64) / 48000)
    shelf = (1.53512485958697 - 2.69169618940638 * z + 1.19839281085285 * z ** 2) / (1 - 1.69065929318241 * z + 0.73248077421585 * z ** 2)
    low_cut = (1 - 2 * z + z ** 2) / (1 - 1.99004745483398 * z + 0.99007225036621 * z ** 2)
    x = torch.fft.irfft(torch.fft.rfft(x) * shelf * low_cut, n=x.shape[-1])
    block = min(x.shape[-1], int(.4 * rate))
    power = x.unfold(-1, block, max(1, block // 4)).pow(2).mean(-1).sum(0)

    def level(p):
        return float(-0.691 + 10 * torch.log10(p.mean() + 1e-30))
    power = power[power > 10 ** ((-70 + .691) / 10)]
    if not len(power):
        return -200.0
    return level(power[power > 10 ** ((level(power) - 10 + .691) / 10)])


def at_usual_loudness(segments):
    """The model's finished segments, all louder or softer by what suits the first: a clip this short is one segment."""
    import dataclasses
    import math
    factor = None
    for segment in segments:
        sound = segment.audio
        if sound is not None:
            if factor is None:
                peak = 20 * math.log10(max(float(sound.waveform.abs().max()), 1e-10))
                factor = 10 ** (louder_by(loudness_of(sound.waveform, sound.sampling_rate), peak) / 20)
            segment = dataclasses.replace(segment, audio=dataclasses.replace(sound, waveform=(sound.waveform * factor).clamp(-1, 1)))
        yield segment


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
            "--quantization", "fp8-cast", "--width", str(w), "--height", str(h), "--num-frames", str(FPS * job.get("seconds", 5) + 1),
            "--seed", str(job["seed"]), "--output-path", job["out"], "--prompt=" + job["prompt"]] + photo


if __name__ == "__main__":
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    import runpy
    job = json.load(sys.stdin)
    from ltx_pipelines.utils import media_io
    encode = media_io.encode_media_segments

    def finished(segments, **more):
        segments = at_usual_loudness(segments)
        return encode(with_words(segments, job["words"]) if job.get("words") else segments, **more)
    media_io.encode_media_segments = finished
    sys.argv = ["distilled"] + arguments(job, os.environ["VIDEO_MODELS"])
    runpy.run_module("ltx_pipelines.distilled", run_name="__main__", alter_sys=False)
