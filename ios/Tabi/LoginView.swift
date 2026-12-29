import SwiftUI

struct LoginView: View {
    var onLogin: () -> Void
    @State private var password = ""
    @State private var error = ""
    @State private var busy = false

    var body: some View {
        VStack(spacing: 16) {
            Spacer()
            Image(systemName: "sun.horizon.fill").font(.system(size: 54)).foregroundStyle(.red.opacity(0.8))
            Text("Tabi 旅").font(.largeTitle.bold())
            SecureField("Password / パスワード", text: $password)
                .textContentType(.password)
                .padding(14)
                .background(.thinMaterial, in: RoundedRectangle(cornerRadius: 12))
                .onSubmit(login)
            Button(action: login) {
                Group { if busy { ProgressView() } else { Text("Open / 開く") } }
                    .frame(maxWidth: .infinity).padding(.vertical, 6)
            }
            .buttonStyle(.borderedProminent)
            .disabled(password.isEmpty || busy)
            Text(error).foregroundStyle(.red).font(.callout).frame(minHeight: 20)
            Spacer()
            Spacer()
        }
        .padding(28)
    }

    private func login() {
        guard !password.isEmpty, !busy else { return }
        busy = true
        Task {
            defer { busy = false }
            do {
                try await API.shared.login(password: password)
                onLogin()
            } catch APIError.wrongPassword(let m) {
                error = m
            } catch {
                self.error = "No connection to the server. / サーバーに接続できません。"
            }
        }
    }
}
