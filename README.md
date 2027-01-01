# Tabi 旅

A private travel and general chat for one person, answering from local models on a home GPU machine, so it works
where Claude and ChatGPT are not available. Built November 2026.

| Folder | What |
|---|---|
| `ios/` | **Tabi**, the SwiftUI iPhone app (TestFlight only, never released) |
| `server/` | The chat server (Python standard library), plus the web page |
| `video/` | Makes short video clips on the GPU machine, from words or a photo |
| `searxng/` | Self-hosted search engine that the model uses for current information |

How our instance is hosted and deployed is kept outside this repo.

## Flow
Phone (app or browser) → Cloudflare tunnel → nginx → `server.py` → over a private network to Ollama (Qwen 3.8 27B,
Muse Glimmer 1.5 30B) and SearXNG on the GPU machine. Photos and coordinates come from Wikipedia and are relayed through the
server, so the phone only ever talks to the chat's own site. Flight fares come from Google Flights by way of SerpApi,
European train times from Transitous, and a car trip's road distance and fuel cost from OpenStreetMap and
official fuel prices. A video clip is made on the GPU machine and then kept only on the device that asked for it.
Chats are stored only on the phone, unless a name is set on it: then they are
also saved on the server under that name, and any device using the same name (the app, or the web page on a
computer) shows the same chats and can carry on. See "Saved chats" in `server/README.md`.

See `server/README.md`, `video/README.md` and `ios/README.md` for each part.

## Licence
MIT (`LICENSE`). The code is published at https://github.com/JohnSchoonheydt/tabi-app as snapshots: one commit
there for each publish, without this repo's history.
