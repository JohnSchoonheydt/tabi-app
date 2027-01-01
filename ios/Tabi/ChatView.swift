import PhotosUI
import SwiftData
import SwiftUI

struct ChatView: View {
    @Bindable var chat: Chat
    @Environment(\.modelContext) private var context
    @State private var input = ""
    @State private var mapPlaces: [Place]?
    @State private var photo: Data?                  // chosen but not sent yet
    @State private var pickerItem: PhotosPickerItem?
    @State private var showLibrary = false
    @State private var showCamera = false
    @State private var sending = false
    @FocusState private var focused: Bool
    private let runner = ChatRunner.shared

    private var messages: [Message] { chat.sorted }
    private var active: Message? { messages.last { $0.jobID != nil } }

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 14) {
                    ForEach(messages) { m in
                        MessageView(message: m, status: runner.status[m.id], photo: photo(for: m)) { mapPlaces = $0 }
                            .id(m.id)
                    }
                    Color.clear.frame(height: 1).id("bottom")
                }
                .padding(.horizontal, 12)
                .padding(.top, 10)
            }
            .scrollDismissesKeyboard(.interactively)
            // Open a chat at its newest message. scrollTo("bottom") in onAppear alone left it at the top: the stack is
            // lazy, so the bottom row does not exist yet when the view appears. Photos and place cards that load
            // later grow the content; the size-change anchor keeps the bottom in view while they do.
            .defaultScrollAnchor(.bottom, for: .initialOffset)
            .defaultScrollAnchor(.bottom, for: .sizeChanges)
            .onChange(of: messages.last?.content) { proxy.scrollTo("bottom", anchor: .bottom) }
            .onChange(of: messages.last?.overlayData) { withAnimation { proxy.scrollTo("bottom", anchor: .bottom) } }
            .onChange(of: messages.last?.placesData) { withAnimation { proxy.scrollTo("bottom", anchor: .bottom) } }
            .onChange(of: messages.last?.statsData) {
                withAnimation { proxy.scrollTo("bottom", anchor: .bottom) }
                #if DEBUG
                if UserDefaults.standard.bool(forKey: "testOpenMap"), let p = messages.last?.places, !p.isEmpty { mapPlaces = p }
                #endif
            }
            .onChange(of: messages.count) { withAnimation { proxy.scrollTo("bottom", anchor: .bottom) } }
            .onAppear {
                proxy.scrollTo("bottom", anchor: .bottom)
                // The starting offset comes from estimated row heights and can stop a few lines short; once the last
                // rows are laid out, "bottom" exists and the jump lands.
                Task { try? await Task.sleep(for: .milliseconds(150)); proxy.scrollTo("bottom", anchor: .bottom) }
            }
        }
        .safeAreaInset(edge: .bottom) { inputBar }
        .navigationTitle(chat.title.isEmpty ? "New chat" : chat.title)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Picker("Model", selection: $chat.model) {
                        Text("Qwen 3.8 27B").tag("qwen")
                        Text("Muse Glimmer 1.5").tag("muse")
                    }
                } label: {
                    Text(chat.model == "muse" ? "Muse" : "Qwen").font(.subheadline.weight(.semibold))
                }
            }
        }
        .onAppear { if chat.model == "gemma" { chat.model = "muse" } }     // Muse took Gemma's place
        .onChange(of: chat.model) { _, m in UserDefaults.standard.set(m, forKey: "lastModel") }
        .sheet(item: Binding(get: { mapPlaces.map { PlaceList(places: $0) } }, set: { mapPlaces = $0?.places })) {
            PlacesMapView(places: $0.places)
        }
        .photosPicker(isPresented: $showLibrary, selection: $pickerItem, matching: .images)
        .onChange(of: pickerItem) { _, item in
            guard let item else { return }
            Task {
                if let data = try? await item.loadTransferable(type: Data.self), let ui = UIImage(data: data) { photo = Photo.prepare(ui) }
                pickerItem = nil
            }
        }
        .fullScreenCover(isPresented: $showCamera) {
            CameraPicker { photo = Photo.prepare($0) }.ignoresSafeArea()
        }
        .task {
            for m in messages where m.jobID != nil { await runner.follow(m, context: context) }
        }
    }

    /// The photo an answer is about: the one sent in the message just before it.
    private func photo(for m: Message) -> Data? {
        guard m.role == "assistant", m.overlayData != nil else { return nil }
        return messages.last { $0.order < m.order && $0.role == "user" }?.imageData
    }

    private var inputBar: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let photo, let ui = UIImage(data: photo) {
                HStack(spacing: 8) {
                    Image(uiImage: ui).resizable().scaledToFill().frame(width: 52, height: 52)
                        .clipShape(RoundedRectangle(cornerRadius: 10))
                    Text("Photo attached / 写真を添付").font(.footnote).foregroundStyle(.secondary)
                    Button { self.photo = nil } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary) }
                        .accessibilityLabel("Remove photo")
                }
            }
            inputRow
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(.bar)
    }

    private var inputRow: some View {
        HStack(alignment: .bottom, spacing: 8) {
            Menu {
                if UIImagePickerController.isSourceTypeAvailable(.camera) {
                    Button { showCamera = true } label: { Label("Take a photo / 写真を撮る", systemImage: "camera") }
                }
                Button { showLibrary = true } label: { Label("Choose a photo / 写真を選ぶ", systemImage: "photo.on.rectangle") }
            } label: {
                Image(systemName: "camera.circle.fill").font(.system(size: 34)).symbolRenderingMode(.hierarchical)
            }
            .accessibilityLabel("Add photo / 写真")
            TextField("Ask anything / 何でも聞いてください", text: $input, axis: .vertical)
                .lineLimit(1...6)
                .focused($focused)
                .accessibilityIdentifier("input")
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
                .background(.background, in: RoundedRectangle(cornerRadius: 20))
                .overlay(RoundedRectangle(cornerRadius: 20).stroke(.quaternary))
            if let a = active {
                Button { runner.stop(a) } label: { Image(systemName: "stop.circle.fill").font(.system(size: 34)) }
            } else {
                Button(action: send) { Image(systemName: "arrow.up.circle.fill").font(.system(size: 34)) }
                    .accessibilityIdentifier("send")
                    .disabled(input.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && photo == nil)
            }
        }
    }

    private func send() {
        let text = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty || photo != nil, active == nil, !sending else { return }
        let image = photo
        input = ""
        photo = nil
        sending = true
        Task {
            // With a name set, another device may have added to this chat since the phone last looked.
            await Sync.shared.refresh(chat, context: context)
            runner.send(text, image: image, in: chat, context: context)
            sending = false
        }
    }
}

struct PlaceList: Identifiable {
    let places: [Place]
    var id: String { places.map(\.name).joined(separator: "|") }
}
