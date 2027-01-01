# Video clips

Makes 5-second clips with sound for the chat, from words or from a photo, with [LTX-2.5](https://huggingface.co/Lightricks/LTX-2.5)
on the machine with the GPU. The chat works without it: the model is offered its `make_video` tool only when the chat
server has `VIDEO_URL` and `VIDEO_KEY`.

| File | What |
|---|---|
| `video_service.py` | The service: a line of clips, the files, HTTP. Python standard library. Its first lines describe the requests |
| `make_clip.py` | Makes one clip and exits, in the Python environment of LTX-2, so that all GPU memory is free again after it |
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

## Times and sizes
About 50 seconds for a clip on an RTX 5090: 1280×704, 704×1280, or the size nearest to the photo's own shape with as many
pixels. A clip is ended after 5 minutes.

## Setting it up
1. The model's files, in the layout of `unsloth/LTX-2.5` on Hugging Face (`make_clip.py` names the five it needs, 67 GB).
2. [LTX-2](https://github.com/Lightricks/LTX-2) with its Python environment, outside any home directory: the unit cannot
   see those. Its Python too (`UV_PYTHON_INSTALL_DIR`).
3. `video_service.py` and `make_clip.py` to `/opt/tabi-video/`, the unit to `/etc/systemd/system/` with a drop-in as its first
   lines say, the settings from `video.env.example`, then `systemctl enable --now tabi-video`.

## Privacy and the model's licence
A photo is deleted as soon as its clip is made, a clip after a day; what was asked for is never logged. LTX's community
licence is free below 10 million dollars of yearly revenue and asks that clips are recognisable as made by AI: the page and
the app label them, and a saved file is called `ai-video.mp4`. Say so as well when you post one.
