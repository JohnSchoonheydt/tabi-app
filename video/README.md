# Video clips

Makes clips of 5 to 20 seconds with sound for the chat, from words or from a photo, with [LTX-2.5](https://huggingface.co/Lightricks/LTX-2.5)
on the machine with the GPU. The chat works without it: the model is offered its `make_video` tool only when the chat
server has `VIDEO_URL` and `VIDEO_KEY`.

| File | What |
|---|---|
| `video_service.py` | The service: a line of clips, the files, HTTP. Python standard library. Its first lines describe the requests |
| `make_clip.py` | Makes one clip and exits, in the Python environment of LTX-2, so that all GPU memory is free again after it |
| `make_still.py` | Makes pictures with words in them for clips that should say something, in its own Python environment |
| `tabi-video.service` | The systemd unit: a throwaway user, no internet, only the GPU devices, its own folder |
| `video.env.example` | The settings |
| `test_video.py` | `python3 -m unittest discover -s video`, with a stand-in for the clip maker |

## Sharing the GPU
A clip needs about 26 GB of GPU memory, as much as a chat model, so the two take turns. Before a clip the service
unloads Ollama's models; the next question loads one again in a few seconds. With `GPU_URL` set, requests wait instead of
failing: a small proxy in front of Ollama that
- answers `GET /gpu` with `{"held", "active", "waiting", "idle_seconds"}`: whether a clip has the GPU, how many model
  requests are being answered or wait, and how long there was none,
- begins or renews a hold at `POST /gpu/hold?lease=<seconds>` and ends it at `DELETE /gpu/hold`. While it is held, model
  requests wait; a hold that is not renewed ends with its lease.

A clip starts after 15 quiet seconds. Under steady use it waits 30 seconds, then lets the answer under way finish and
goes first. The chat server reads the same `GET /gpu` to tell people what their answer is waiting for.

`GET /metrics` gives Prometheus the number of clips, how they ended, and how long they waited and took. It needs no key
and holds nothing but numbers; let Prometheus's address in with a second `IPAddressAllow=` in the drop-in.

## Words in a clip
The video model cannot spell: of 11 clips that should have said something, 9 left words out or misspelt them, and all Japanese was
wrong (2027-01-01). But it keeps the writing of a picture it brings to life. So for a request with `words`:
1. `make_still.py` makes two pictures with the words in the scene, four for other scripts than Latin, with Qwen-Image, which can
   spell. It gets plain Latin letters right nearly always, Japanese about two times in three, but it cannot write œ and mixes up
   accents (vôeux, Noél). So French and Spanish words are written in capitals without accents: MEILLEURS VOEUX, FELIZ AÑO NUEVO.
2. `VIDEO_READER`, a model of Ollama's that can see, spells out what each picture says, letter by letter: asked only to copy it, even
   a careful model reads vœux where vôeux stands. Choose one that does not correct mistakes: Muse Glimmer 1.5 read あけましで as it
   stood, Qwen 3.8 read あけまして.
3. The first picture that is right becomes the clip, as a photo would; one with a stray quotation mark only if there is no better.

When none is right, for words on a person's own photo, or without `VIDEO_STILLS`, `make_clip.py` draws the words on the finished
frames instead: large, in the lower part of the picture. In Japanese a space shows where a line may end.

## Sound
The video model makes the sound together with the picture, and does what it is told: asked for "soft wind and magical chime sounds" it
made clips of -25 to -64 LUFS, all but silent; asked for a music box and sleigh bells, the same scene came out at -12 to -15
(2027-01-01). So the chat model has to give `sounds` apart from the scene: particular sounds with their source, and music for a
greeting. `make_clip.py` then brings every clip to -16 LUFS, but makes none more than 24 dB louder: what is left below that is a hum.

## Times and sizes
About 35 seconds for a clip of 5 seconds on an RTX 5090, 55 for 10 and 110 for 20, which is the most: it takes 29.5 of the
32 GB. Words in the scene add about 70. The size is 1280×704, 704×1280, or the size nearest to the photo's own shape with as many
pixels. A clip is ended after 5 minutes.

## Setting it up
1. The model's files, in the layout of `unsloth/LTX-2.5` on Hugging Face (`make_clip.py` names the five it needs, 67 GB).
2. [LTX-2](https://github.com/Lightricks/LTX-2) with its Python environment, outside any home directory: the unit cannot
   see those. Its Python too (`UV_PYTHON_INSTALL_DIR`).
3. A font for words drawn on top, e.g. `NotoSansCJKjp-Black.otf` of [Noto CJK](https://github.com/notofonts/noto-cjk)
   (`VIDEO_FONT`). The chat server's `DRAWN` lists what that one has.
4. For words in the scene: a Python environment with `torch diffusers transformers accelerate peft pillow`, and in `VIDEO_STILLS`
   [Qwen-Image](https://huggingface.co/Qwen/Qwen-Image) with [Lightning](https://huggingface.co/lightx2v/Qwen-Image-Lightning)'s 8-step
   weights merged in, so that a picture takes 10 seconds, not 40 (54 GB; both Apache 2.0). Once:
   ```python
   import math, torch
   from diffusers import DiffusionPipeline, FlowMatchEulerDiscreteScheduler
   p = DiffusionPipeline.from_pretrained("Qwen/Qwen-Image", torch_dtype=torch.bfloat16)
   p.load_lora_weights("lightx2v/Qwen-Image-Lightning", weight_name="Qwen-Image-Lightning-8steps-V2.0-bf16.safetensors")
   p.fuse_lora(); p.unload_lora_weights()
   p.scheduler = FlowMatchEulerDiscreteScheduler.from_config(dict(p.scheduler.config, base_shift=math.log(3),
       max_shift=math.log(3), shift=1.0, shift_terminal=None, use_dynamic_shifting=True, time_shift_type="exponential"))
   p.save_pretrained("/opt/models/qwen-image-8steps")
   ```
5. `video_service.py`, `make_clip.py` and `make_still.py` to `/opt/tabi-video/`, the unit to `/etc/systemd/system/` with a drop-in as its first
   lines say, the settings from `video.env.example`, then `systemctl enable --now tabi-video`.

## Privacy and the model's licence
A photo is deleted as soon as its clip is made, a clip after a day; what was asked for is never logged. LTX's community
licence is free below 10 million dollars of yearly revenue and asks that clips are recognisable as made by AI: the page and
the app label them, and a saved file is called `ai-video.mp4`. Say so as well when you post one.
