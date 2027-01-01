import SwiftData
import SwiftUI

struct ChatListView: View {
    @Environment(\.modelContext) private var context
    @Environment(\.scenePhase) private var phase
    @AppStorage(Sync.nameKey) private var syncName = ""
    @State private var showSync = false
    @Query(sort: \Chat.changed, order: .reverse) private var chats: [Chat]
    @State private var path: [Chat] = []

    var body: some View {
        NavigationStack(path: $path) {
            List {
                ForEach(chats) { chat in
                    NavigationLink(value: chat) {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(chat.title.isEmpty ? "New chat / 新しいチャット" : chat.title).lineLimit(2)
                            Text(chat.changed, format: .relative(presentation: .named))
                                .font(.caption).foregroundStyle(.secondary)
                        }
                        .padding(.vertical, 2)
                    }
                }
                .onDelete { idx in
                    let gone = idx.map { chats[$0] }
                    Sync.shared.forget(gone)
                    gone.forEach(ChatRunner.shared.dropVideos)
                    gone.forEach(context.delete)
                    try? context.save()
                    Task { await sync() }
                }
            }
            .overlay {
                if chats.isEmpty {
                    ContentUnavailableView("No chats yet", systemImage: "bubble.left.and.text.bubble.right",
                                           description: Text("Tap ✎ to ask about a trip, a place, or anything else.\n旅行のこと、何でもどうぞ。"))
                }
            }
            .navigationTitle("Tabi 旅")
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button { showSync = true } label: {
                        Image(systemName: syncName.isEmpty ? "person.crop.circle" : "person.crop.circle.badge.checkmark")
                    }
                    .accessibilityLabel("Name / 名前")
                    .accessibilityIdentifier("syncSettings")
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button { newChat() } label: { Image(systemName: "square.and.pencil") }
                        .accessibilityIdentifier("newChat")
                }
            }
            .refreshable { await sync() }
            .sheet(isPresented: $showSync, onDismiss: { Task { await sync() } }) { SyncSettingsView() }
            .navigationDestination(for: Chat.self) { ChatView(chat: $0) }
        }
        .task {
            // Pick up answers that were still coming in when the app was closed.
            for chat in chats {
                for m in chat.messages where m.jobID != nil {
                    Task { await ChatRunner.shared.follow(m, context: context) }
                }
                for m in chat.messages where m.videoID != nil {
                    Task { await ChatRunner.shared.followVideo(m) }
                }
            }
            #if DEBUG
            if let q = UserDefaults.standard.string(forKey: "testPrompt") {
                let chat = newChat()
                // `-testPhoto /path/to.jpg` sends that picture with the prompt (an empty prompt = just translate it).
                let photo = UserDefaults.standard.string(forKey: "testPhoto").flatMap { UIImage(contentsOfFile: $0) }.flatMap(Photo.prepare)
                ChatRunner.shared.send(q, image: photo, in: chat, context: context)
            }
            #endif
            await sync()
        }
        .onChange(of: phase) { _, p in
            if p == .active { Task { await sync() } }
        }
    }

    /// Exchange chats with the server when a name is set (Sync.swift). A chat deleted elsewhere closes if it is open.
    private func sync() async {
        await Sync.shared.run(context) { gone in path.removeAll { $0.id == gone.id } }
    }

    @discardableResult
    private func newChat() -> Chat {
        // Reuse an empty chat rather than piling them up.
        if let empty = chats.first(where: { $0.messages.isEmpty }) {
            path = [empty]
            return empty
        }
        let chat = Chat()
        let last = UserDefaults.standard.string(forKey: "lastModel") ?? "qwen"
        chat.model = last == "gemma" ? "muse" : last
        context.insert(chat)
        try? context.save()
        path = [chat]
        return chat
    }
}
