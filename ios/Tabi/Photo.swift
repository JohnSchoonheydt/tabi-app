import PhotosUI
import SwiftUI
import UIKit

/// One piece of text the server found in a photo: what it says, its translation, and where it is
/// (x1, y1, x2, y2 as 0...1000 of the picture's width and height).
struct TextBlock: Codable, Hashable {
    var text: String
    var translation: String
    var box: [Int]
}

enum Photo {
    /// Shrinks a photo to at most 1600 px and JPEG: fast to send on a slow connection, plenty for reading text.
    static func prepare(_ image: UIImage) -> Data? {
        let k = min(1, 1600 / max(image.size.width, image.size.height))
        let size = CGSize(width: (image.size.width * k).rounded(), height: (image.size.height * k).rounded())
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.opaque = true
        return UIGraphicsImageRenderer(size: size, format: format)
            .image { _ in image.draw(in: CGRect(origin: .zero, size: size)) }
            .jpegData(compressionQuality: 0.8)
    }

    /// "ja" when the phone is set to Japanese, else "en": what a photo sent without a question is translated into.
    static var language: String { (Locale.preferredLanguages.first ?? "en").hasPrefix("ja") ? "ja" : "en" }
}

/// The system camera.
struct CameraPicker: UIViewControllerRepresentable {
    var onImage: (UIImage) -> Void
    @Environment(\.dismiss) private var dismiss

    func makeUIViewController(context: Context) -> UIImagePickerController {
        let c = UIImagePickerController()
        c.sourceType = .camera
        c.delegate = context.coordinator
        return c
    }

    func updateUIViewController(_ c: UIImagePickerController, context: Context) {}
    func makeCoordinator() -> Coordinator { Coordinator(self) }

    final class Coordinator: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate {
        let parent: CameraPicker
        init(_ parent: CameraPicker) { self.parent = parent }

        func imagePickerController(_ picker: UIImagePickerController, didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]) {
            if let image = info[.originalImage] as? UIImage { parent.onImage(image) }
            parent.dismiss()
        }

        func imagePickerControllerDidCancel(_ picker: UIImagePickerController) { parent.dismiss() }
    }
}

/// The photo with each translation drawn over the text it translates.
struct TranslatedPhoto: View {
    let image: UIImage
    let blocks: [TextBlock]
    var showTranslation = true

    var body: some View {
        Image(uiImage: image)
            .resizable()
            .aspectRatio(contentMode: .fit)
            .overlay {
                if showTranslation {
                    GeometryReader { geo in
                        ForEach(Array(blocks.enumerated()), id: \.offset) { _, b in
                            if b.box.count == 4 {
                                let w = CGFloat(b.box[2] - b.box[0]) / 1000 * geo.size.width
                                let h = CGFloat(b.box[3] - b.box[1]) / 1000 * geo.size.height
                                Text(b.translation)
                                    .font(.system(size: max(4, h * 0.8)))
                                    .minimumScaleFactor(0.15)
                                    .lineLimit(1)
                                    .foregroundStyle(.black)
                                    .padding(.horizontal, 1)
                                    .frame(width: w, height: h, alignment: .leading)
                                    .background(Color.white.opacity(0.93), in: RoundedRectangle(cornerRadius: 2))
                                    .position(x: CGFloat(b.box[0]) / 1000 * geo.size.width + w / 2,
                                              y: CGFloat(b.box[1]) / 1000 * geo.size.height + h / 2)
                            }
                        }
                    }
                }
            }
    }
}

/// Full screen: pinch to zoom (small print on a menu), drag to move, button to compare with the original.
struct PhotoViewer: View {
    let image: UIImage
    let blocks: [TextBlock]
    @Environment(\.dismiss) private var dismiss
    @State private var translated = true
    @State private var scale: CGFloat = 1
    @State private var base: CGFloat = 1
    @State private var offset: CGSize = .zero
    @State private var start: CGSize = .zero

    var body: some View {
        NavigationStack {
            TranslatedPhoto(image: image, blocks: blocks, showTranslation: translated)
                .scaleEffect(scale)
                .offset(offset)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .contentShape(Rectangle())
                .gesture(
                    MagnifyGesture()
                        .onChanged { scale = min(6, max(1, base * $0.magnification)) }
                        .onEnded { _ in
                            base = scale
                            if scale == 1 { withAnimation { offset = .zero }; start = .zero }
                        }
                        .simultaneously(with: DragGesture()
                            .onChanged { offset = CGSize(width: start.width + $0.translation.width, height: start.height + $0.translation.height) }
                            .onEnded { _ in start = offset })
                )
                .onTapGesture(count: 2) {
                    withAnimation { scale = scale > 1 ? 1 : 2.5; base = scale; if scale == 1 { offset = .zero; start = .zero } }
                }
                .background(.black)
                .toolbar {
                    ToolbarItem(placement: .topBarLeading) { Button("Close / 閉じる") { dismiss() } }
                    if !blocks.isEmpty {
                        ToolbarItem(placement: .topBarTrailing) {
                            Button(translated ? "Original / 原文" : "Translation / 翻訳") { translated.toggle() }
                        }
                    }
                }
                .toolbarBackground(.visible, for: .navigationBar)
        }
    }
}
