# Tabi (旅): iOS app for the private travel chat

A native SwiftUI client for the chat server in `../server`. Not for the App Store:
it is installed on one phone straight from Xcode. Bundle `JoNori.Tabi`, team 3K5B66R38Z, iOS 18+.

## What it adds over the web page
- A list of past chats, stored on the phone (SwiftData). Photos are cached on the phone too.
- Video clips play in the chat, stay on the phone and can be saved to Photos or shared. A clip that is still being made when
  the app is closed is picked up at the next start (the server keeps it for a day).
- With a name set (the person button above the list), the chats are also saved on the server and shared with every
  device that uses the same name, the web page included (`Sync.swift`; rules in `../server/README.md`, "Saved chats").
- A map of each answer's places (MapKit): numbered pins and her own position.
- Location via iOS's own permission (asked the first time the model needs it).
- Picks up an answer that was still coming in after the app was closed or the connection dropped.

## Build and install
```bash
cd ios && xcodegen          # regenerates Tabi.xcodeproj from project.yml (commit both together)
open Tabi.xcodeproj                   # plug her iPhone in, pick it as the destination, Run
```
The phone needs Developer Mode on (Settings → Privacy & Security), and the first install needs her to trust
the developer under Settings → General → VPN & Device Management. A development install lasts as long as the
provisioning profile (about a year); after that, plug in and Run again.

## Testing in the simulator
Debug builds read launch arguments: `-server http://…` (another server), `-testPassword …` (log in on launch),
`-testPrompt …` (start a chat with that message), `-testOpenMap YES` (open the map when the answer is done),
`-syncName …` (save chats under that name).
```bash
xcrun simctl location booted set 35.0037,135.7788   # put the simulator in Kyoto
```

## Server contract
`GET /api/me` (logged in?), `POST /login`, `POST /api/chat` → job id, `GET /api/job/<id>?from=N` (long-poll events:
text, status, place, stats, need_location, error), `POST /api/location`, `POST /api/stop`, and for saved chats
`GET /api/chats`, `GET /api/chats/<id>`, `POST /api/chats/save`, `POST /api/chats/delete`. See `../server/server.py`.
Cloudflare blocks script user agents on this site; the iOS client (CFNetwork) is allowed.

## Server address
The app talks to the server in the build setting `TABI_SERVER`, which is not in this repo: `Tabi.xcconfig` reads it
from `Local.xcconfig` (ignored by git). For a build from Xcode, create it once:
```
TABI_SERVER = https:/$()/chat.example.com
```
(`$()` stops xcconfig reading `//` as a comment). Xcode Cloud writes the same file from the workflow's environment
variable `TABI_SERVER` (`ci_scripts/ci_post_clone.sh`); a build without it fails rather than ship an app that
cannot reach its server. Without a server set, a build from Xcode talks to `http://localhost:8787`.

## TestFlight
A release is a tag. Pushing a `vX.Y.Z` tag starts the Xcode Cloud workflow **TestFlight**, which archives the app
and hands the build to the internal group "Me"; pushing to `main` alone builds nothing.
```bash
cd ios && ./release.sh 1.0.1   # sets the version, regenerates the project, commits, tags v1.0.1, pushes
```
The build shows up in TestFlight a few minutes later (the first tagged build took 2 minutes); App Store Connect
shows how it is going (Xcode Cloud). Xcode Cloud numbers the builds itself and builds the
committed `Tabi.xcodeproj` (it does not run xcodegen), which is why the project is in the repo: after adding a file
or editing `project.yml`, run `xcodegen` and commit the project too (`release.sh` does this at every release).
TestFlight builds expire after 90 days: tag a fresh one before then.

### One-time Xcode Cloud setup
1. Open `ios/Tabi.xcodeproj` in Xcode, signed in to the Jonori team (Settings → Accounts).
2. **Integrate** menu → **Create Workflow…** (under the Xcode Cloud heading), pick the Tabi app, and grant
   Xcode Cloud access to the GitHub repository `JohnSchoonheydt/tabi` when asked.
3. Edit the workflow before saving:
   - **General:** name **TestFlight**, project `ios/Tabi.xcodeproj`, scheme **Tabi**.
   - **Environment:** latest released Xcode and macOS.
   - **Start Conditions:** delete **Branch Changes**; add **Tag Changes** → **Any Tag** (every tag in this repo is
     a release tag; "Tags beginning with" takes a literal prefix, so `v*` there matches nothing).
   - **Actions:** delete **Build** if present; add **Archive** → iOS → **App Store Connect** (older Xcode: "TestFlight
     and App Store"). Not "TestFlight (Internal Testing Only)": such a build can never be given to an external
     tester, and a tester outside the App Store Connect team is external.
   - **Post-Actions:** add **TestFlight Internal Testing** → group **Me**.
4. Save. Xcode adds `Tabi.xcodeproj/xcshareddata/xcodecloud/manifest.json`: commit it.

### Uploading from this Mac instead
`./testflight.sh` archives a Release build (build number = commit count) and uploads it with the Apple account
signed in to Xcode. It only works while the Mac is unlocked: with the screen locked, `xcodebuild` cannot read the
account and reports "Failed to Use Accounts". After an upload made this way, the next tag must carry a new version
(which `release.sh` always does), because Xcode Cloud's build numbers start lower than the commit count.
If the Mac has another keychain with its own "Apple Distribution" identity, signing picks it and fails: put
`HIDE_KEYCHAIN = <part of its file name>` in `Local.xcconfig` and the script hides it while it signs.
