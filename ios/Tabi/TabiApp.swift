import SwiftData
import SwiftUI

@main
struct TabiApp: App {
    init() {
        // Photos are cached on the phone so past chats still show them offline.
        URLCache.shared = URLCache(memoryCapacity: 40_000_000, diskCapacity: 400_000_000)
        ClipFiles.clear()
    }

    var body: some Scene {
        WindowGroup { RootView() }
            .modelContainer(for: [Chat.self, Message.self])
    }
}

struct RootView: View {
    enum Auth { case checking, loggedOut, loggedIn }
    @State private var auth: Auth = .checking
    private let runner = ChatRunner.shared

    var body: some View {
        Group {
            switch auth {
            case .checking: ProgressView()
            case .loggedOut: LoginView { auth = .loggedIn }
            case .loggedIn: ChatListView()
            }
        }
        .tint(Theme.accent)
        .task { await check() }
        .onChange(of: runner.signedOut) { _, out in
            if out { auth = .loggedOut; runner.signedOut = false }
        }
    }

    private func check() async {
        #if DEBUG
        if let pw = UserDefaults.standard.string(forKey: "testPassword") { try? await API.shared.login(password: pw) }
        #endif
        do {
            try await API.shared.me()
            auth = .loggedIn
        } catch APIError.unauthorized {
            auth = .loggedOut
        } catch {
            // Offline: past chats are on the phone, so let her in if she has logged in before.
            auth = API.shared.hasCookie ? .loggedIn : .loggedOut
        }
    }
}

enum Theme {
    static let accent = Color(red: 0.18, green: 0.36, blue: 0.31)
    static let userBubble = Color(red: 0.18, green: 0.36, blue: 0.31).opacity(0.14)
}
