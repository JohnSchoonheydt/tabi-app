import Foundation
import Observation
import SwiftData
import SwiftUI

/// Keeps this phone's chats and the server's copy under one name the same, so another device that uses the name
/// (the web page on a computer, another phone) shows the same chats and can carry on. Without a name nothing is
/// saved on the server. A chat is exchanged whole and the copy changed last wins. Photos and clips are never sent: they
/// stay on the device that has them. The name is a label, not a login: everyone with the password can open any name.
@MainActor
@Observable
final class Sync {
    static let shared = Sync()
    static let nameKey = "syncName"
    private static let deletesKey = "syncDeletes"

    private(set) var note = ""          // how the last run went, for the settings sheet
    private var running = false

    var name: String {
        (UserDefaults.standard.string(forKey: Self.nameKey) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Chats deleted here that the server has not been told about yet (the phone may be offline).
    private var deletes: [String] {
        get { UserDefaults.standard.stringArray(forKey: Self.deletesKey) ?? [] }
        set { UserDefaults.standard.set(newValue, forKey: Self.deletesKey) }
    }

    /// Call before deleting chats on the phone, so they go from the other devices too.
    func forget(_ chats: [Chat]) {
        guard !name.isEmpty else { return }
        deletes += chats.filter { !$0.messages.isEmpty }.map(\.key)
    }

    /// Both ways, every chat. `willRemove` is told before a chat deleted on another device is removed here.
    func run(_ context: ModelContext, willRemove: (Chat) -> Void = { _ in }) async {
        let name = name
        guard !name.isEmpty, !running else { return }
        running = true
        defer { running = false }
        do {
            while let id = deletes.first {
                try await API.shared.deleteSaved(name: name, id: id)
                deletes.removeAll { $0 == id }
            }
            let remote = try await API.shared.savedChats(name: name)
            var local = Dictionary(try context.fetch(FetchDescriptor<Chat>()).map { ($0.key, $0) }, uniquingKeysWith: { a, _ in a })
            for r in remote {
                guard let c = local.removeValue(forKey: r.id) else {
                    if r.deleted != true, let id = UUID(uuidString: r.id) {
                        let doc = try await API.shared.savedChat(name: name, id: r.id)
                        guard doc.deleted != true else { continue }
                        let c = Chat()
                        c.id = id
                        context.insert(c)
                        apply(doc, to: c, context: context)
                    }
                    continue
                }
                guard alive(c), !busy(c) else { continue }
                if r.updated > c.stamp {
                    if r.deleted == true {
                        ChatRunner.shared.dropVideos(of: c)
                        willRemove(c)
                        context.delete(c)
                    } else {
                        let doc = try await API.shared.savedChat(name: name, id: r.id)
                        if alive(c), !busy(c), doc.deleted != true, doc.updated > c.stamp { apply(doc, to: c, context: context) }
                    }
                } else if r.updated < c.stamp {
                    try await push(c, name: name)
                }
            }
            for c in local.values where alive(c) && !busy(c) { try await push(c, name: name) }      // the server has never seen these
            note = "Saved as “\(name)” at \(Date.now.formatted(date: .omitted, time: .shortened)) / 保存済み"
        } catch APIError.wrongPassword(let why) {      // the server said why it would not save
            note = why
        } catch {
            note = "Could not reach the server. It will try again. / サーバーに接続できません。"
        }
        try? context.save()
    }

    /// After an answer: send this chat now, so the other devices have it at once.
    func push(_ chat: Chat) async {
        let name = name
        guard !name.isEmpty, alive(chat), !busy(chat) else { return }
        try? await push(chat, name: name)
    }

    /// Before a message is sent: take the server's copy if another device has added to this chat meanwhile.
    func refresh(_ chat: Chat, context: ModelContext) async {
        let name = name
        guard !name.isEmpty, !busy(chat), !chat.messages.isEmpty else { return }
        guard let doc = try? await API.shared.savedChat(name: name, id: chat.key, timeout: 4) else { return }
        if alive(chat), !busy(chat), doc.deleted != true, doc.updated > chat.stamp {
            apply(doc, to: chat, context: context)
            try? context.save()
        }
    }

    private func alive(_ c: Chat) -> Bool { c.modelContext != nil && !c.isDeleted }
    /// An answer is coming in or about to: such a chat is left alone until it is done.
    private func busy(_ c: Chat) -> Bool { c.busy || ChatRunner.shared.starting.contains(c.id) }

    private func push(_ c: Chat, name: String) async throws {
        guard !c.messages.isEmpty else { return }
        let messages = c.sorted.suffix(400).map { m in
            SavedMessage(id: m.id.uuidString.lowercased(), role: m.role, content: m.content,
                         places: m.places.isEmpty ? nil : m.places, overlay: m.overlay.isEmpty ? nil : m.overlay,
                         stats: m.stats.map { SavedStats(model: $0.model, first: $0.first, answer: $0.answer, total: $0.total,
                                                         tok_out: $0.tokOut, tok_in: $0.tokIn, tps: $0.tps, load: $0.load, searches: $0.searches) },
                         error: m.error, video: m.hasVideo ? true : nil, photo: m.imageData != nil || m.remotePhoto ? true : nil)
        }
        try await API.shared.save(SavedChat(id: c.key, title: c.title, updated: c.stamp, model: c.model, messages: messages), name: name)
    }

    /// Make the chat on the phone match the saved one. Messages are matched by id, so a photo already here stays.
    private func apply(_ doc: SavedChat, to c: Chat, context: ModelContext) {
        c.title = doc.title
        if let model = doc.model { c.model = model == "gemma" ? "muse" : model }
        var old = Dictionary(c.messages.map { ($0.id.uuidString.lowercased(), $0) }, uniquingKeysWith: { a, _ in a })
        for (i, w) in (doc.messages ?? []).enumerated() {
            let m: Message
            if let have = old.removeValue(forKey: w.id.lowercased()) {
                m = have
            } else {
                m = Message(role: w.role, content: w.content, order: i)
                if let id = UUID(uuidString: w.id) { m.id = id }
                context.insert(m)
                m.chat = c
            }
            m.role = w.role
            m.content = w.content
            m.order = i
            m.error = w.error
            m.places = w.places ?? []
            m.overlay = w.overlay ?? []
            m.stats = w.stats.map { Stats(model: $0.model ?? "", first: $0.first ?? 0, answer: $0.answer ?? 0, total: $0.total ?? 0,
                                          tokOut: $0.tok_out ?? 0, tokIn: $0.tok_in ?? 0, tps: $0.tps ?? 0, load: $0.load ?? 0,
                                          searches: $0.searches ?? 0) }
            m.hasVideo = w.video == true || m.videoData != nil || m.videoID != nil
            m.remotePhoto = w.photo == true && m.imageData == nil
        }
        old.values.forEach(context.delete)
        c.changed = Date(timeIntervalSince1970: Double(doc.updated) / 1000)
    }
}

/// Where the name is typed (the person button above the chat list).
struct SyncSettingsView: View {
    @Environment(\.dismiss) private var dismiss
    @State private var draft = UserDefaults.standard.string(forKey: Sync.nameKey) ?? ""

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Name / 名前", text: $draft)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .accessibilityIdentifier("syncName")
                } header: {
                    Text("Open your chats on other devices / 他の端末で続きを開く")
                } footer: {
                    Text("""
                    With a name, the chats on this phone are also saved on the server. Any device that uses the same \
                    name shows the same chats: this app on another phone, or \(API.shared.base.host ?? "the chat's page") in a browser \
                    (Chats → Name). Anyone with the password can open any name. Photos and videos stay on this phone. \
                    Leave it empty to keep your chats on this phone only.

                    名前を入力すると、この端末のチャットがサーバーに保存され、同じ名前を使う他の端末（ブラウザの \
                    \(API.shared.base.host ?? "チャットのページ") など）でも続きが開けます。写真と動画は保存されません。空欄にすると、チャットはこの端末だけに残ります。
                    """)
                }
                if !Sync.shared.name.isEmpty, !Sync.shared.note.isEmpty {
                    Section { Text(Sync.shared.note).font(.footnote).foregroundStyle(.secondary) }
                }
            }
            .navigationTitle("Name / 名前")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done / 完了") {
                        UserDefaults.standard.set(draft.trimmingCharacters(in: .whitespacesAndNewlines), forKey: Sync.nameKey)
                        dismiss()
                    }
                    .accessibilityIdentifier("syncDone")
                }
            }
        }
    }
}
