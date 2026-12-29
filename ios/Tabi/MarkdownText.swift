import SwiftUI
import UIKit

/// Renders the model's markdown: headings, bullet and numbered lists, tables, paragraphs,
/// with bold/italic/code/links inside lines. Good enough for chat answers; not a full parser.
/// Text is one selectable block; each table is a grid of its own between the text blocks.
struct MarkdownText: View {
    let text: String

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(Array(Markdown.parts(text).enumerated()), id: \.offset) { _, part in
                switch part {
                case .text(let s): SelectableText(text: s, markdown: true)
                case .table(let t): MarkdownTable(table: t)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// Text the reader can select part of (drag the handles), then copy, look up, translate or share.
/// A UITextView, because SwiftUI's `.textSelection(.enabled)` on iOS only offers "Copy" for a whole
/// `Text`, and every paragraph and bullet was its own `Text`: no way to copy one address or one phrase.
struct SelectableText: UIViewRepresentable {
    let text: String
    var markdown = false
    @Environment(\.dynamicTypeSize) private var typeSize

    func makeUIView(context: Context) -> UITextView {
        let v = UITextView()
        v.isEditable = false
        v.isSelectable = true
        v.isScrollEnabled = false
        v.backgroundColor = .clear
        v.textContainerInset = .zero
        v.textContainer.lineFragmentPadding = 0
        v.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        v.setContentHuggingPriority(.required, for: .vertical)
        return v
    }

    func updateUIView(_ v: UITextView, context: Context) {
        // Only when the text really changed: setting it again would drop the reader's selection.
        let key = "\(typeSize)|\(text)"
        guard context.coordinator.key != key else { return }
        context.coordinator.key = key
        v.attributedText = markdown ? Markdown.attributed(text) : Markdown.plainAttributed(text)
        v.invalidateIntrinsicContentSize()
    }

    func sizeThatFits(_ proposal: ProposedViewSize, uiView: UITextView, context: Context) -> CGSize? {
        let width = proposal.width.flatMap { $0.isFinite ? $0 : nil } ?? 10_000
        guard width >= 1 else { return CGSize(width: 0, height: UIFont.preferredFont(forTextStyle: .body).lineHeight) }
        let fit = uiView.sizeThatFits(CGSize(width: width, height: .greatestFiniteMagnitude))
        return CGSize(width: min(ceil(fit.width), width), height: ceil(fit.height))
    }

    func makeCoordinator() -> Coordinator { Coordinator() }
    final class Coordinator { var key = "" }
}

enum Markdown {
    struct Table: Hashable {
        var header = false                       // the first row is a header
        var rows: [[String]] = []                // every row has `columns` cells
        var columns = 0
        var alignment: [HorizontalAlignment] = []

        static func == (a: Table, b: Table) -> Bool { a.header == b.header && a.rows == b.rows }
        func hash(into h: inout Hasher) { h.combine(header); h.combine(rows) }
    }

    enum Part: Hashable { case text(String), table(Table) }

    /// The answer cut into runs of text and tables, in order.
    static func parts(_ text: String) -> [Part] {
        var out: [Part] = [], lines: [String] = [], rows: [String] = []
        func flushText() {
            if lines.contains(where: { !$0.trimmingCharacters(in: .whitespaces).isEmpty }) { out.append(.text(lines.joined(separator: "\n"))) }
            lines = []
        }
        func flushTable() {
            if !rows.isEmpty { out.append(.table(table(rows))) }
            rows = []
        }
        for raw in text.components(separatedBy: "\n") {
            let line = raw.trimmingCharacters(in: .whitespaces)
            if line.count > 1, line.hasPrefix("|"), line.hasSuffix("|") {
                flushText(); rows.append(line)
            } else {
                flushTable(); lines.append(raw)
            }
        }
        flushTable(); flushText()
        return out
    }

    private static func isRule(_ line: String) -> Bool {
        line.contains("-") && line.range(of: #"^\|[\s:|-]+\|$"#, options: .regularExpression) != nil
    }

    private static func cells(_ line: String) -> [String] {
        let bar = "\u{1}"   // stands in for an escaped \| while the line is split
        return line.dropFirst().dropLast().replacingOccurrences(of: "\\|", with: bar).components(separatedBy: "|").map {
            $0.replacingOccurrences(of: bar, with: "|")
                .replacingOccurrences(of: #"<br\s*/?>"#, with: "\n", options: [.regularExpression, .caseInsensitive])
                .trimmingCharacters(in: .whitespaces)
        }
    }

    private static func table(_ lines: [String]) -> Table {
        var t = Table()
        t.rows = lines.filter { !isRule($0) }.map(cells)
        // The first row is the header even without a |---| line under it: the models sometimes leave that line out.
        t.header = t.rows.count > 1
        t.columns = t.rows.map(\.count).max() ?? 0
        t.rows = t.rows.map { $0 + Array(repeating: "", count: t.columns - $0.count) }
        // |:--|:-:|--:| = left, centre, right
        let marks = lines.count > 1 && isRule(lines[1]) ? cells(lines[1]) : []
        t.alignment = (0..<t.columns).map { c in
            guard c < marks.count, marks[c].hasSuffix(":") else { return .leading }
            return marks[c].hasPrefix(":") ? .center : .trailing
        }
        return t
    }

    // Table metrics, shared by the layout and the view.
    static let cellPadding: CGFloat = 8
    static let ruleWidth: CGFloat = 0.5

    static func cellFont(header: Bool) -> UIFont {
        let size = UIFont.preferredFont(forTextStyle: .footnote).pointSize
        return .systemFont(ofSize: size, weight: header ? .semibold : .regular)
    }

    /// For each column, the width its widest cell needs on one line, at most `cap`.
    static func naturalWidths(_ t: Table, cap: CGFloat) -> [CGFloat] {
        var widths = Array(repeating: CGFloat(8), count: t.columns)
        let big = CGSize(width: CGFloat.greatestFiniteMagnitude, height: .greatestFiniteMagnitude)
        for (r, row) in t.rows.enumerated() {
            let font = cellFont(header: t.header && r == 0)
            for (c, cell) in row.enumerated() where !cell.isEmpty {
                let w = inline(cell, font).boundingRect(with: big, options: [.usesLineFragmentOrigin], context: nil).width
                widths[c] = max(widths[c], min(cap, ceil(w) + 1))
            }
        }
        return widths
    }

    static func tableWidth(_ widths: [CGFloat]) -> CGFloat {
        widths.reduce(0, +) + CGFloat(widths.count) * 2 * cellPadding + CGFloat(max(0, widths.count - 1)) * ruleWidth
    }

    /// Column widths for a table shown in `available` points. A table that is a little too wide gets its widest
    /// columns narrowed (their text wraps); one that would need columns under 72 points scrolls sideways instead.
    static func layout(_ t: Table, available: CGFloat) -> (widths: [CGFloat], scrolls: Bool) {
        let natural = naturalWidths(t, cap: 220)
        let room = available - (tableWidth(natural) - natural.reduce(0, +))
        if natural.reduce(0, +) <= room { return (natural, false) }
        let floor: CGFloat = 72
        guard natural.map({ min($0, floor) }).reduce(0, +) <= room else { return (natural, true) }
        var lo = floor, hi: CGFloat = 220
        for _ in 0..<16 {
            let mid = (lo + hi) / 2
            if natural.map({ min($0, mid) }).reduce(0, +) <= room { lo = mid } else { hi = mid }
        }
        return (natural.map { min($0, Foundation.floor(lo)) }, false)
    }

    private enum Block: Hashable {
        case heading(String), bullet(String), numbered(String, String), row([String]), para(String), gap
    }

    private static func blocks(_ text: String) -> [Block] {
        var out: [Block] = []
        for raw in text.components(separatedBy: "\n") {
            let line = raw.trimmingCharacters(in: .whitespaces)
            if line.isEmpty || line.range(of: #"^(-{3,}|\*{3,})$"#, options: .regularExpression) != nil {
                if out.last != .gap { out.append(.gap) }
            } else if let r = line.range(of: #"^#{1,6}\s+"#, options: .regularExpression) {
                out.append(.heading(String(line[r.upperBound...])))
            } else if let r = line.range(of: #"^[-*•]\s+"#, options: .regularExpression) {
                out.append(.bullet(String(line[r.upperBound...])))
            } else if let r = line.range(of: #"^\d+[.)]\s+"#, options: .regularExpression) {
                out.append(.numbered(String(line[..<r.upperBound]).trimmingCharacters(in: .whitespaces), String(line[r.upperBound...])))
            } else if line.hasPrefix("|") && line.hasSuffix("|") {
                if line.range(of: #"^\|[\s:|-]+\|$"#, options: .regularExpression) == nil {
                    out.append(.row(line.dropFirst().dropLast().components(separatedBy: "|").map { $0.trimmingCharacters(in: .whitespaces) }))
                }
            } else {
                out.append(.para(line))
            }
        }
        return out
    }

    /// The answer as the reader sees it, without the markdown symbols: what "Copy" puts on the clipboard.
    static func plain(_ text: String) -> String {
        attributed(text).string.replacingOccurrences(of: "\t", with: " ")
    }

    static func plainAttributed(_ text: String) -> NSAttributedString {
        NSAttributedString(string: text, attributes: [.font: UIFont.preferredFont(forTextStyle: .body), .foregroundColor: UIColor.label])
    }

    static func attributed(_ text: String) -> NSAttributedString {
        let body = UIFont.preferredFont(forTextStyle: .body)
        let out = NSMutableAttributedString()
        var gap = false
        for block in blocks(text) {
            if block == .gap { gap = true; continue }
            let style = NSMutableParagraphStyle()
            style.paragraphSpacing = 5
            style.paragraphSpacingBefore = gap && out.length > 0 ? 7 : 0
            gap = false
            let line: NSMutableAttributedString
            switch block {
            case .heading(let s):
                if out.length > 0 { style.paragraphSpacingBefore += 4 }
                line = inline(s, UIFont.preferredFont(forTextStyle: .headline))
            case .bullet(let s): line = item("•", s, body, style)
            case .numbered(let n, let s): line = item(n, s, body, style)
            case .row(let cells): line = inline(cells.joined(separator: "  ·  "), UIFont.preferredFont(forTextStyle: .callout))
            case .para(let s): line = inline(s, body)
            case .gap: continue
            }
            line.addAttribute(.paragraphStyle, value: style, range: NSRange(location: 0, length: line.length))
            if out.length > 0 { out.append(NSAttributedString(string: "\n", attributes: [.font: body])) }
            out.append(line)
        }
        return out
    }

    /// A list line: marker, tab, text, with wrapped lines aligned under the text.
    private static func item(_ marker: String, _ s: String, _ font: UIFont, _ style: NSMutableParagraphStyle) -> NSMutableAttributedString {
        let attrs: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: UIColor.label]
        let width = max((marker as NSString).size(withAttributes: attrs).width, ("0." as NSString).size(withAttributes: attrs).width)
        let indent = 4 + ceil(width) + 6
        style.firstLineHeadIndent = 4
        style.headIndent = indent
        style.tabStops = [NSTextTab(textAlignment: .left, location: indent)]
        let line = NSMutableAttributedString(string: marker + "\t", attributes: attrs)
        line.append(inline(s, font))
        return line
    }

    /// Bold, italic, code, strikethrough and links inside one line.
    static func inline(_ s: String, _ font: UIFont) -> NSMutableAttributedString {
        let opts = AttributedString.MarkdownParsingOptions(interpretedSyntax: .inlineOnlyPreservingWhitespace)
        guard let parsed = try? AttributedString(markdown: s, options: opts) else {
            return NSMutableAttributedString(string: s, attributes: [.font: font, .foregroundColor: UIColor.label])
        }
        let out = NSMutableAttributedString()
        for run in parsed.runs {
            let intent = run.inlinePresentationIntent ?? []
            var traits = font.fontDescriptor.symbolicTraits
            if intent.contains(.stronglyEmphasized) { traits.insert(.traitBold) }
            if intent.contains(.emphasized) { traits.insert(.traitItalic) }
            var f = font
            if intent.contains(.code) {
                f = UIFont.monospacedSystemFont(ofSize: font.pointSize * 0.94, weight: .regular)
            } else if traits != font.fontDescriptor.symbolicTraits, let d = font.fontDescriptor.withSymbolicTraits(traits) {
                f = UIFont(descriptor: d, size: 0)
            }
            var attrs: [NSAttributedString.Key: Any] = [.font: f, .foregroundColor: UIColor.label]
            if let link = run.link { attrs[.link] = link }
            if intent.contains(.strikethrough) { attrs[.strikethroughStyle] = NSUnderlineStyle.single.rawValue }
            out.append(NSAttributedString(string: String(parsed[run.range].characters), attributes: attrs))
        }
        return out
    }
}

/// One tap puts the whole answer on the clipboard.
struct CopyButton: View {
    let text: String
    @State private var copied = false

    var body: some View {
        Button {
            UIPasteboard.general.string = Markdown.plain(text)
            copied = true
            Task { try? await Task.sleep(for: .seconds(1.5)); copied = false }
        } label: {
            Label(copied ? "Copied / コピーしました" : "Copy / コピー", systemImage: copied ? "checkmark" : "doc.on.doc")
        }
        .buttonStyle(.plain)
        .font(.footnote)
        .foregroundStyle(.secondary)
        .accessibilityIdentifier("copyAnswer")
    }
}

/// A table from the answer, drawn as a grid. It fits the screen when it can; a wide one scrolls sideways,
/// and "Share" sends the whole table as one picture (a wide table does not fit a screenshot).
struct MarkdownTable: View {
    let table: Markdown.Table
    @State private var available: CGFloat = 0
    @State private var shared: SharedFile?
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        let layout = Markdown.layout(table, available: available)
        VStack(alignment: .leading, spacing: 6) {
            if layout.scrolls {
                ScrollView(.horizontal) { TableGrid(table: table, widths: layout.widths) }
            } else {
                TableGrid(table: table, widths: layout.widths)
            }
            Button(action: share) { Label("Share table as image / 表を画像で共有", systemImage: "square.and.arrow.up") }
                .buttonStyle(.plain)
                .font(.footnote)
                .foregroundStyle(.secondary)
                .accessibilityIdentifier("shareTable")
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { available = $0 }
        .sheet(item: $shared) { ActivityView(url: $0.url).presentationDetents([.medium, .large]) }
    }

    /// The whole table at its natural width, dark on white, as a PNG handed to the share sheet.
    private func share() {
        let picture = TableGrid(table: table, widths: Markdown.naturalWidths(table, cap: 260))
            .padding(12)
            .background(Color.white)
            .environment(\.colorScheme, .light)
            .environment(\.dynamicTypeSize, typeSize)
        let renderer = ImageRenderer(content: picture)
        renderer.scale = 3
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("table.png")
        guard let png = renderer.uiImage?.pngData(), (try? png.write(to: url)) != nil else { return }
        shared = SharedFile(url: url)
    }
}

struct SharedFile: Identifiable {
    let id = UUID()
    let url: URL
}

struct ActivityView: UIViewControllerRepresentable {
    let url: URL
    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: [url], applicationActivities: nil)
    }
    func updateUIViewController(_ vc: UIActivityViewController, context: Context) {}
}

/// The grid itself: every width is given, so it draws the same on screen and in the shared picture.
struct TableGrid: View {
    let table: Markdown.Table
    let widths: [CGFloat]
    private var rule: Color { .primary.opacity(0.22) }

    var body: some View {
        let width = Markdown.tableWidth(widths)
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(table.rows.enumerated()), id: \.offset) { r, row in
                let header = table.header && r == 0
                if r > 0 { rule.frame(width: width, height: Markdown.ruleWidth) }
                HStack(alignment: .top, spacing: 0) {
                    ForEach(Array(row.enumerated()), id: \.offset) { c, cell in
                        if c > 0 { rule.frame(width: Markdown.ruleWidth) }
                        Text(Self.text(cell))
                            .font(.footnote)
                            .fontWeight(header ? .semibold : .regular)
                            .multilineTextAlignment(c < table.alignment.count ? Self.textAlignment(table.alignment[c]) : .leading)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(width: c < widths.count ? widths[c] : nil,
                                   alignment: Alignment(horizontal: c < table.alignment.count ? table.alignment[c] : .leading, vertical: .top))
                            .padding(.horizontal, Markdown.cellPadding)
                            .padding(.vertical, 6)
                            .textSelection(.enabled)
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
                .background(header ? Color.primary.opacity(0.12) : r % 2 == 0 ? Color.primary.opacity(0.04) : .clear)
            }
        }
        .frame(width: width, alignment: .leading)
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(rule, lineWidth: Markdown.ruleWidth))
        .accessibilityIdentifier("answerTable")
    }

    private static func text(_ cell: String) -> AttributedString {
        let opts = AttributedString.MarkdownParsingOptions(interpretedSyntax: .inlineOnlyPreservingWhitespace)
        return (try? AttributedString(markdown: cell, options: opts)) ?? AttributedString(cell)
    }

    private static func textAlignment(_ a: HorizontalAlignment) -> TextAlignment {
        a == .center ? .center : a == .trailing ? .trailing : .leading
    }
}
