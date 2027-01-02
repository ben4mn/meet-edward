import AppKit
import EdwardCore
import SwiftUI

/// Asks the backend what he is thinking: every 2 s while the panel is open, and
/// more slowly while he thinks with it shut (for the menu's line and the
/// bubble when the owner points at him). Nothing is asked otherwise.
@MainActor
final class ThoughtReader: ObservableObject {
    @Published private(set) var along = ReadAlong()
    @Published private(set) var unreachable = false
    @Published private(set) var asked = false
    var token: () async -> String? = { nil }
    var onChange: () -> Void = {}

    var open = false { didSet { if oldValue != open { along.revealAll(); restart() } } }
    var thinking = false { didSet { if oldValue != thinking { restart() } } }

    private var polling: Task<Void, Never>?
    private var revealing: Task<Void, Never>?
    private var endTries = 0

    private func restart() {
        polling?.cancel()
        guard open || thinking else {
            // Shut and quiet: one last look, so the menu stops quoting a wake that ended.
            polling = Task { [weak self] in await self?.poll() }
            return
        }
        polling = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                await self.poll()
                try? await Task.sleep(for: .seconds(self.open ? ReadAlong.pollSeconds : 5))
            }
        }
    }

    private func get<T: Decodable>(_ path: String, as type: T.Type) async throws -> T {
        guard let token = await token() else { throw URLError(.userAuthenticationRequired) }
        var r = URLRequest(url: Settings.url(path))
        r.timeoutInterval = 10
        r.setValue("\(Settings.cookieName)=\(token)", forHTTPHeaderField: "Cookie")
        r.nameThisMac()
        let (data, response) = try await URLSession.shared.data(for: r)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
        return try JSONDecoder().decode(T.self, from: data)
    }

    private func poll() async {
        do {
            let now = try await get("/api/screen/live", as: ThinkingNow.self)
            if Task.isCancelled { return }
            var next = along
            let late = next.take(now)
            if !open { next.revealAll() }
            publish(next)
            unreachable = false
            asked = true
            guard open else { return }
            if let id = late ?? along.unsettled, let answer = try? await get("/api/mind/wake/\(id)", as: WakeAnswer.self) {
                if Task.isCancelled { return }
                var next = along
                next.take(answer, for: id)
                // The row lands a few seconds after the wake; a minute is long enough.
                endTries = along.unsettled == id ? endTries + 1 : 0
                if endTries > (answer.state == "gone" ? 5 : 30) { next.giveUp(on: id); endTries = 0 }
                publish(next)
            }
        } catch {
            if !Task.isCancelled { unreachable = true; asked = true }
        }
    }

    private func publish(_ next: ReadAlong) {
        if next != along { along = next; onChange() }
        guard open, revealing == nil else { return }
        revealing = Task { [weak self] in
            while let self, let wait = self.along.revealNext() { try? await Task.sleep(for: .seconds(wait)) }
            self?.revealing = nil
        }
    }
}

/// His thoughts as they come: earlier ones above, the newest large, then what he concluded.
struct ReadAlongView: View {
    @ObservedObject var reader: ThoughtReader
    var onThought: (String) -> Void
    var onClose: () -> Void
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// Following the newest line, until the owner scrolls up to read an earlier one.
    @State private var atEnd = true

    private let emerald = Color(red: 0.24, green: 0.81, blue: 0.62)
    private static let end = "end"

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            head
            Divider().opacity(0.5)
            ScrollViewReader { scroll in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 12) {
                        if reader.along.turns.isEmpty { quiet(emptyText) }
                        ForEach(reader.along.turns) { turn in
                            section(turn, last: turn.id == reader.along.current?.id)
                        }
                        Color.clear.frame(height: 1).id(Self.end)
                            .onAppear { atEnd = true }
                            .onDisappear { atEnd = false }
                    }
                    .padding(16)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .defaultScrollAnchor(.bottom)
                .onChange(of: reader.along) {
                    guard atEnd else { return }
                    withAnimation(reduceMotion ? nil : .easeOut(duration: 0.3)) { scroll.scrollTo(Self.end, anchor: .bottom) }
                }
            }
        }
        .frame(minWidth: 320, maxWidth: .infinity, minHeight: 220, maxHeight: .infinity)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(Color.primary.opacity(0.08)))
        .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
    }

    private var emptyText: String {
        if reader.unreachable { return "I can't reach my Mac. Trying again…" }
        return reader.asked ? "I'm not thinking about anything right now. Leave this open and you can read along when I start." : "Opening it…"
    }

    private var head: some View {
        HStack(spacing: 8) {
            Image(nsImage: EdwardIcon.menuBar(size: 16)).renderingMode(.template)
                .foregroundStyle(reader.along.running == nil ? Color.secondary : emerald)
            Text(reader.unreachable ? "I can't reach my Mac. Trying again…"
                 : reader.along.running?.headline ?? "Resting")
                .font(.headline).lineLimit(1)
            Spacer()
            Button(action: onClose) { Image(systemName: "xmark") }
                .buttonStyle(.borderless).help("Close (Esc)").keyboardShortcut(.cancelAction)
        }
        .padding(.horizontal, 16).padding(.vertical, 10)
    }

    @ViewBuilder private func section(_ turn: ReadAlong.Turn, last: Bool) -> some View {
        let items = turn.items
        let newest = items.last(where: \.isLine)?.id
        if !last || !turn.running {
            Text([turn.headline, clock(turn.since)].compactMap { $0 }.joined(separator: " · "))
                .font(.caption.weight(.medium)).foregroundStyle(.secondary)
        }
        if items.isEmpty, turn.conclusion == nil { quiet(turn.emptyLine) }
        ForEach(Array(items.enumerated()), id: \.element.id) { i, item in
            row(item, newest: turn.running && item.id == newest)
                .opacity(turn.running ? ReadAlong.opacity(index: i, count: items.count) : last ? 0.8 : 0.6)
                .transition(.opacity)
        }
        if let line = turn.conclusion, turn.waiting == 0 {
            Text(line).font(.title3.weight(.semibold)).textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .opacity(last ? 1 : 0.7)
            if let id = turn.thoughtID {
                Button("Read my thinking") { onThought(id) }.buttonStyle(.link)
            }
        }
        if !last { Divider().padding(.vertical, 4) }
    }

    @ViewBuilder private func row(_ item: ReadAlong.Item, newest: Bool) -> some View {
        switch item.kind {
        case .line(let text):
            Text(text)
                .font(newest ? .title2.weight(.semibold) : .body)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
        case .tool(_, let state):
            Label(item.text, systemImage: state == "error" ? "xmark" : state == "running" ? "circle" : "checkmark")
                .font(.caption)
                .foregroundStyle(state == "running" ? emerald : Color.secondary)
        }
    }

    private func quiet(_ text: String) -> some View {
        Text(text).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
    }

    private static let iso: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        return f
    }()

    private func clock(_ at: String?) -> String? {
        guard let at else { return nil }
        let whole = at.replacingOccurrences(of: #"\.\d+"#, with: "", options: .regularExpression)
        return Self.iso.date(from: whole)?.formatted(date: .omitted, time: .shortened)
    }
}

/// Floats where the owner puts it, at the size they give it, and stays until they
/// close it: open when the app quits, open when it comes back.
@MainActor
final class ReadAlongPanel: NSPanel {
    private static let openKey = "readAlongOpen"
    static var wasOpen: Bool { UserDefaults.standard.bool(forKey: openKey) }
    private let reader: ThoughtReader
    /// Out of sight while the owner shares their screen, without being closed.
    private var stepsAside = false
    private var wanted = false

    init(reader: ThoughtReader, onThought: @escaping (String) -> Void) {
        self.reader = reader
        super.init(contentRect: NSRect(x: 0, y: 0, width: 440, height: 440),
                   styleMask: [.borderless, .nonactivatingPanel, .resizable], backing: .buffered, defer: false)
        isOpaque = false
        backgroundColor = .clear
        hasShadow = true
        isMovableByWindowBackground = true
        level = .floating
        collectionBehavior = [.canJoinAllSpaces]
        isReleasedWhenClosed = false
        hidesOnDeactivate = false
        title = "Read along"
        contentMinSize = NSSize(width: 320, height: 220)
        let host = NSHostingView(rootView: ReadAlongView(reader: reader, onThought: onThought, onClose: { [weak self] in self?.dismiss() }))
        host.sizingOptions = []
        contentView = host
    }

    override var canBecomeKey: Bool { true }
    override func cancelOperation(_ sender: Any?) { dismiss() }

    /// `beside`: where he stands, for the first time; after that, where the owner left it.
    func present(beside anchor: NSRect?) {
        if !setFrameUsingName("ReadAlong") {
            let screen = (anchor.flatMap { a in NSScreen.screens.first { $0.frame.intersects(a) } } ?? NSScreen.main)?.visibleFrame ?? frame
            let x = min(max((anchor?.midX ?? screen.maxX) - frame.width / 2, screen.minX + 8), screen.maxX - frame.width - 8)
            let y = min(max((anchor?.maxY ?? screen.minY) + 4, screen.minY + 8), screen.maxY - frame.height - 8)
            setFrameOrigin(NSPoint(x: x, y: y))
        }
        setFrameAutosaveName("ReadAlong")
        wanted = true
        UserDefaults.standard.set(true, forKey: Self.openKey)
        reflect()
    }

    func dismiss() {
        wanted = false
        UserDefaults.standard.set(false, forKey: Self.openKey)
        reflect()
    }

    func stepAside(_ away: Bool) {
        guard away != stepsAside else { return }
        stepsAside = away
        reflect()
    }

    private func reflect() {
        let show = wanted && !stepsAside
        if show { orderFrontRegardless() } else { orderOut(nil) }
        reader.open = show
    }
}
