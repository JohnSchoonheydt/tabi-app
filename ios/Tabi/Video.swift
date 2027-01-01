import AVKit
import SwiftUI

/// The clip that belongs to an answer: how far it is, then the clip itself, which stays on this phone.
struct VideoCard: View {
    let message: Message
    @State private var player: AVPlayer?
    @State private var file: URL?
    @State private var ratio: CGFloat = 16 / 9

    static func text(_ state: String?) -> String {
        switch state {
        case "making": "Making the video, one to three minutes… / 動画を作成中（1〜3分）…"
        case "stopped": "Video stopped. / 動画を停止しました。"
        case "busy": "The AI was busy for too long to make the video. Please ask again later. / AIが混み合っていて動画を作成できませんでした。"
        case nil, "waiting": "The video starts as soon as the AI is free… / AIが空きしだい動画を作成します…"
        default: "The video could not be made. Please ask again. / 動画を作成できませんでした。"
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if message.videoData != nil {
                ZStack {
                    Color.black
                    if let player { VideoPlayer(player: player) } else { ProgressView().tint(.white) }
                }
                .aspectRatio(ratio, contentMode: .fit)
                .frame(maxHeight: 420)
                .clipShape(RoundedRectangle(cornerRadius: 12))
                .accessibilityIdentifier("videoPlayer")
                HStack {
                    Label("AI video / AI動画", systemImage: "sparkles").foregroundStyle(.secondary)
                    Spacer()
                    if let file {
                        ShareLink(item: file) { Label("Save or share / 保存・共有", systemImage: "square.and.arrow.up") }
                            .accessibilityIdentifier("videoShare")
                    }
                }
                .font(.footnote)
            } else if message.videoID != nil {
                HStack(spacing: 6) {
                    ProgressView().controlSize(.mini)
                    Text(Self.text(message.videoState)).foregroundStyle(.secondary)
                    Spacer(minLength: 4)
                    Button("Stop / 停止") { ChatRunner.shared.stopVideo(message) }
                        .buttonStyle(.bordered).controlSize(.small)
                        .accessibilityIdentifier("videoStop")
                }
                .font(.footnote)
            } else if let why = message.videoState {
                Text(Self.text(why)).font(.footnote).foregroundStyle(.secondary)
            } else {
                Label("Video on another device / 動画は別の端末にあります", systemImage: "film")
                    .font(.footnote).foregroundStyle(.secondary)
            }
        }
        .task(id: message.videoData == nil) { await open() }
        .onDisappear { player?.pause() }
    }

    /// AVPlayer plays files, so the clip is written out for as long as the app runs (see ClipFiles).
    private func open() async {
        guard player == nil, let data = message.videoData, let url = ClipFiles.write(data, id: message.id) else { return }
        let asset = AVURLAsset(url: url)
        if let track = try? await asset.loadTracks(withMediaType: .video).first,
           let size = try? await track.load(.naturalSize), size.height > 0 { ratio = size.width / size.height }
        // With the sound switch on silent a clip the user starts should still be heard.
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .moviePlayback)
        file = url
        player = AVPlayer(playerItem: AVPlayerItem(asset: asset))
    }
}

/// Copies of clips for the player and the share sheet. The clips themselves are in the app's database and go with
/// their chat; these copies are cleared at every start.
enum ClipFiles {
    private static let folder = FileManager.default.temporaryDirectory.appending(path: "clips")

    static func write(_ data: Data, id: UUID) -> URL? {
        let dir = folder.appending(path: id.uuidString)
        let url = dir.appending(path: "ai-video.mp4")      // the name a saved or shared clip gets
        if FileManager.default.fileExists(atPath: url.path) { return url }
        do {
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            try data.write(to: url, options: .atomic)
            return url
        } catch { return nil }
    }

    static func remove(_ id: UUID) { try? FileManager.default.removeItem(at: folder.appending(path: id.uuidString)) }
    static func clear() { try? FileManager.default.removeItem(at: folder) }
}
