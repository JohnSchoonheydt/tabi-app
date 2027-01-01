import Foundation
import Observation
import SwiftData

/// Sends messages and follows the server's job for each answer until it is done.
/// A job survives dropped connections and app relaunches: the message keeps its job id and position.
@MainActor
@Observable
final class ChatRunner {
    static let shared = ChatRunner()

    private(set) var status: [UUID: String] = [:]
    private(set) var running: Set<UUID> = []
    private(set) var starting: Set<UUID> = []      // chats whose new message is on its way to the server
    private var videos: Set<UUID> = []             // answers whose clip is being followed
    var signedOut = false

    static let statusText: [String: String] = [
        "waiting": "Thinking… / 考え中…",
        "searching": "Searching / 検索中: ",
        "reading": "Opening / ページを開いています: ",
        "places": "Finding photos / 写真を探しています…",
        "locating": "Asking for your location… / 現在地を確認中…",
        "overlay": "Translating the picture… / 画像を翻訳中…",
    ]
    /// Other work is ahead of this answer.
    static let busyText: [String: String] = [
        "video": "A video is being made. Your answer comes right after it, in one to three minutes… / 動画を作成中です。終わりしだいお答えします（1〜3分）…",
        "other": "The AI is busy with another task. Your answer starts when that is done… / AIは別の作業中です。終わりしだいお答えします…",
    ]

    func send(_ text: String, image: Data? = nil, in chat: Chat, context: ModelContext) {
        let n = (chat.messages.map(\.order).max() ?? -1) + 1
        let user = Message(role: "user", content: text, order: n)
        user.imageData = image
        let answer = Message(role: "assistant", content: "", order: n + 1)
        context.insert(user)
        context.insert(answer)
        user.chat = chat
        answer.chat = chat
        if chat.title.isEmpty { chat.title = text.isEmpty ? "Photo / 写真" : String(text.prefix(60)) }
        chat.changed = .now
        try? context.save()

        // The model gets only the latest photo; earlier ones stay on the phone. The server decides how much of the
        // chat fits (HISTORY_TOKENS in server.py); 200 is its limit.
        let recent = chat.sorted.filter { !$0.content.isEmpty || $0.imageData != nil || $0.remotePhoto }.suffix(200)
        let lastPhoto = recent.last { $0.imageData != nil }?.id
        let history = recent.map { m -> [String: String] in
            var d = ["role": m.role, "content": m.content.isEmpty ? (m.id == lastPhoto ? "" : "(photo)") : m.content]
            if m.id == lastPhoto, let data = m.imageData { d["image"] = data.base64EncodedString() }
            return d
        }
        status[answer.id] = Self.statusText["waiting"]
        starting.insert(chat.id)
        Task {
            do {
                answer.jobID = try await { () async throws -> String in
                    defer { starting.remove(chat.id) }      // from here on the job id marks the chat as busy
                    return try await API.shared.startChat(model: chat.model, messages: Array(history))
                }()
                answer.jobNext = 0
                try? context.save()
                await follow(answer, context: context)
            } catch APIError.unauthorized {
                answer.error = "Signed out. Please log in again. / もう一度ログインしてください。"
                status[answer.id] = nil
                signedOut = true
            } catch APIError.wrongPassword(let msg) {      // the server said why (for example: the photo could not be read)
                answer.error = msg
                status[answer.id] = nil
            } catch {
                answer.error = "Could not send. Check the connection and try again. / 送信できませんでした。"
                status[answer.id] = nil
            }
            try? context.save()
        }
    }

    func follow(_ m: Message, context: ModelContext) async {
        guard m.jobID != nil, !running.contains(m.id) else { return }
        running.insert(m.id)
        defer {
            running.remove(m.id)
            status[m.id] = nil
        }
        var fails = 0
        while let job = m.jobID {
            do {
                let page = try await API.shared.poll(job: job, from: m.jobNext)
                guard m.jobID == job else { break }      // stopped while the poll was waiting
                fails = 0
                for e in page.events { apply(e, to: m, job: job) }
                m.jobNext = page.next
                if page.done { m.jobID = nil }
                m.chat?.changed = .now
                try? context.save()
            } catch APIError.gone {
                if m.content.isEmpty { m.error = "The answer was lost. Please send again. / もう一度送信してください。" }
                m.jobID = nil
            } catch APIError.unauthorized {
                m.error = "Signed out. Please log in again. / もう一度ログインしてください。"
                m.jobID = nil
                signedOut = true
            } catch {
                fails += 1
                status[m.id] = "Reconnecting… / 再接続中…"
                try? await Task.sleep(for: .seconds(min(8, fails)))
            }
        }
        try? context.save()
        if let chat = m.chat { await Sync.shared.push(chat) }      // saved under the name, if one is set
    }

    // Stop ends the answer here at once: the server may need minutes to notice (the model may still be reading the
    // chat), and until then the chat would stay busy. follow() leaves at its next poll; the server cancels on its own.
    func stop(_ m: Message) {
        guard let job = m.jobID else { return }
        m.jobID = nil
        m.error = "Stopped. / 停止しました。"
        status[m.id] = nil
        m.chat?.changed = .now
        try? m.modelContext?.save()
        Task { await API.shared.stop(job: job) }
    }

    /// Follows a clip until it is on this phone. Like an answer it survives lost connections and relaunches.
    func followVideo(_ m: Message) async {
        guard here(m), m.videoID != nil else { return }
        let key = m.id
        guard !videos.contains(key) else { return }
        videos.insert(key)
        defer { videos.remove(key) }
        var fails = 0
        while here(m), let id = m.videoID {
            do {
                let now = try await API.shared.video(id)
                let clip = now.state == "done" ? try await API.shared.clip(id) : nil
                guard here(m), m.videoID == id else { return }      // stopped or deleted meanwhile
                fails = 0
                if let clip {
                    m.videoData = clip
                    m.videoState = nil
                    m.videoID = nil
                } else if now.state == "failed" {
                    m.videoState = now.reason ?? "failed"
                    m.videoID = nil
                } else if m.videoState != now.state {
                    m.videoState = now.state
                }
                try? m.modelContext?.save()
            } catch APIError.gone {
                guard here(m), m.videoID == id else { return }
                m.videoState = "failed"
                m.videoID = nil
                try? m.modelContext?.save()
            } catch APIError.unauthorized {
                signedOut = true
                return          // followed again after the login
            } catch {
                fails += 1
            }
            try? await Task.sleep(for: .seconds(min(15, 2 * (1 + fails))))
        }
    }

    func stopVideo(_ m: Message) {
        guard let id = m.videoID else { return }
        m.videoState = "stopped"
        m.videoID = nil
        try? m.modelContext?.save()
        Task { await API.shared.stopVideo(id) }
    }

    /// Before a chat is deleted: a clip that is still being made for it is not needed.
    func dropVideos(of chat: Chat) {
        for m in chat.messages where m.hasVideo {
            if let id = m.videoID { Task { await API.shared.stopVideo(id) } }
            ClipFiles.remove(m.id)
        }
    }

    /// A deleted message must not be read: SwiftData ends the app.
    private func here(_ m: Message) -> Bool { m.modelContext != nil && !m.isDeleted }

    private func apply(_ e: ServerEvent, to m: Message, job: String) {
        switch e.type {
        case "text":
            m.content += e.t ?? ""
            status[m.id] = nil
        case "status":
            if e.s == "done" { status[m.id] = nil }
            else if let busy = e.busy { status[m.id] = Self.busyText[busy] ?? Self.busyText["other"] }
            else if e.s == "searching" || e.s == "reading" { status[m.id] = (Self.statusText[e.s ?? ""] ?? "") + (e.q ?? "") }
            else { status[m.id] = Self.statusText[e.s ?? ""] }
        case "place":
            guard let name = e.name, let maps = e.maps else { return }
            m.places.append(Place(name: name, maps: maps, img: e.img, lat: e.lat, lon: e.lon))
        case "overlay":
            m.overlay = e.blocks ?? []
        case "video":
            guard let id = e.id else { return }
            m.hasVideo = true
            m.videoID = id
            m.videoState = "waiting"
            Task { await followVideo(m) }
        case "stats":
            m.stats = Stats(model: e.model ?? "", first: e.first ?? 0, answer: e.answer ?? 0, total: e.total ?? 0,
                            tokOut: e.tok_out ?? 0, tokIn: e.tok_in ?? 0, tps: e.tps ?? 0, load: e.load ?? 0,
                            searches: e.searches ?? 0)
        case "need_location":
            Task {
                let loc = await LocationProvider.shared.current()
                await API.shared.sendLocation(job: job, location: loc)
            }
        case "error":
            m.error = e.m
        default:
            break
        }
    }
}
