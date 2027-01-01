import SwiftUI

struct MessageView: View {
    let message: Message
    let status: String?
    var photo: Data? = nil              // for an answer: the photo it is about
    var showMap: ([Place]) -> Void
    @State private var viewer: ViewerItem?

    var body: some View {
        if message.role == "user" {
            HStack {
                Spacer(minLength: 40)
                VStack(alignment: .trailing, spacing: 6) {
                    if let data = message.imageData, let ui = UIImage(data: data) {
                        Image(uiImage: ui).resizable().scaledToFit()
                            .frame(maxWidth: 220, maxHeight: 220)
                            .clipShape(RoundedRectangle(cornerRadius: 14))
                            .onTapGesture { viewer = ViewerItem(image: ui, blocks: []) }
                    } else if message.remotePhoto {
                        Label("Photo on another device / 写真は別の端末にあります", systemImage: "photo")
                            .font(.footnote).foregroundStyle(.secondary)
                    }
                    if !message.content.isEmpty {
                        SelectableText(text: message.content)
                            .padding(.horizontal, 14).padding(.vertical, 10)
                            .background(Theme.userBubble, in: RoundedRectangle(cornerRadius: 18))
                    }
                }
            }
            .fullScreenCover(item: $viewer) { PhotoViewer(image: $0.image, blocks: $0.blocks) }
        } else {
            VStack(alignment: .leading, spacing: 10) {
                if !message.content.isEmpty { MarkdownText(text: message.content) }
                let blocks = message.overlay
                if !blocks.isEmpty, let photo, let ui = UIImage(data: photo) {
                    TranslatedPhoto(image: ui, blocks: blocks)
                        .clipShape(RoundedRectangle(cornerRadius: 12))
                        .onTapGesture { viewer = ViewerItem(image: ui, blocks: blocks) }
                        .accessibilityIdentifier("translatedPhoto")
                    Text("Tap the picture to zoom / タップで拡大").font(.caption).foregroundStyle(.secondary)
                }
                if message.hasVideo { VideoCard(message: message) }
                let places = message.places
                if !places.isEmpty {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 10) { ForEach(places) { PlaceCard(place: $0) } }
                    }
                    if places.contains(where: { $0.lat != nil }) {
                        Button { showMap(places) } label: { Label("Show on map / 地図で見る", systemImage: "map") }
                            .buttonStyle(.bordered).controlSize(.small)
                    }
                }
                if let status {
                    HStack(spacing: 6) { ProgressView().controlSize(.mini); Text(status) }
                        .font(.footnote).foregroundStyle(.secondary)
                }
                if let e = message.error { Text(e).font(.footnote).foregroundStyle(.red) }
                if message.jobID == nil, !message.content.isEmpty { CopyButton(text: message.content) }
                if let s = message.stats { StatsView(stats: s) }
            }
            .fullScreenCover(item: $viewer) { PhotoViewer(image: $0.image, blocks: $0.blocks) }
        }
    }
}

struct ViewerItem: Identifiable {
    let id = UUID()
    let image: UIImage
    let blocks: [TextBlock]
}

struct PlaceCard: View {
    let place: Place
    @Environment(\.openURL) private var openURL

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Group {
                if let img = place.img {
                    AsyncImage(url: API.shared.url(img)) { phase in
                        if let image = phase.image { image.resizable().scaledToFill() } else { Color.secondary.opacity(0.15) }
                    }
                } else {
                    Color.secondary.opacity(0.12).overlay(Image(systemName: "mappin.and.ellipse").foregroundStyle(.secondary))
                }
            }
            .frame(width: 190, height: 120).clipped()
            Text(place.name).font(.subheadline.weight(.semibold)).lineLimit(2)
                .padding(.horizontal, 10).padding(.top, 8)
            Spacer(minLength: 6)
            Button { if let u = URL(string: place.maps) { openURL(u) } } label: {
                Label("Maps / 地図", systemImage: "arrow.triangle.turn.up.right.diamond").font(.footnote)
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent).controlSize(.small)
            .padding([.horizontal, .bottom], 10)
        }
        .frame(width: 190, height: 220)
        .background(.background.secondary, in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(.quaternary))
        .clipShape(RoundedRectangle(cornerRadius: 14))
    }
}

struct StatsView: View {
    let stats: Stats
    @State private var open = false

    var body: some View {
        DisclosureGroup("Details", isExpanded: $open) {
            Grid(alignment: .leading, horizontalSpacing: 12, verticalSpacing: 3) {
                row("Model", stats.model)
                row("First word", String(format: "%.1f s", stats.first))
                row("Answer", String(format: "%.1f s (with photos %.1f s)", stats.answer, stats.total))
                row("Tokens out", "\(stats.tokOut) at \(String(format: "%.0f", stats.tps)) tok/s")
                row("Tokens in", "\(stats.tokIn)")
                row("Model load", String(format: "%.1f s", stats.load))
                row("Web searches", "\(stats.searches)")
            }
            .font(.caption.monospacedDigit())
            .padding(.top, 4)
        }
        .font(.caption)
        .foregroundStyle(.secondary)
    }

    private func row(_ k: String, _ v: String) -> some View {
        GridRow { Text(k); Text(v).textSelection(.enabled) }
    }
}
