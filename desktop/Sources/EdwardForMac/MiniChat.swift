import AppKit
import EdwardCore
import SwiftUI

/// The little chat beside Edward: click him, or click a note he sent you
/// (a bubble or a notification). Streams POST /api/chat; "Open in Edward"
/// expands it into the full app at that conversation.
///
/// It remembers the conversation
/// for half an hour (New chat starts over), a note you click opens with
/// his words in it and your reply goes to that conversation, the answer
/// renders its formatting, and the status says what he's doing.
@MainActor
final class MiniChatModel: ObservableObject {
    struct Line: Identifiable { let id = UUID(); let fromOwner: Bool; var text: String; var heading: String? = nil }
    @Published var lines: [Line] = []
    @Published var draft = ""
    @Published var busy = false
    @Published var status = ""
    private(set) var conversationID: String?
    private var lastActivity: Date?
    /// A note the owner is answering that isn't in a conversation yet: the first message carries it.
    private var replyingTo: String?
    var token: () async -> String? = { nil }

    func reset() {
        lines = []
        draft = ""
        busy = false
        status = ""
        conversationID = nil
        replyingTo = nil
        lastActivity = nil
    }

    /// The conversation live voice carries on when the owner talks to him, while the quick chat would.
    var recentConversationID: String? {
        QuickChat.continues(lastActivity: lastActivity) ? conversationID : nil
    }

    /// Open on a click on him: carry on if it's recent, else start fresh.
    func openFresh() {
        guard !busy, !QuickChat.continues(lastActivity: lastActivity) else { return }
        reset()
    }

    /// Open on a note he sent: his words first, the reply goes to its conversation.
    func open(note text: String, heading: String?, url: String) {
        reset()
        lines = [Line(fromOwner: false, text: text, heading: heading)]
        conversationID = QuickChat.conversationID(fromURL: url)
        if conversationID == nil { replyingTo = [heading, text].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: ": ") }
        lastActivity = Date()
    }

    func send(_ preset: String? = nil) {
        let text = (preset ?? draft).trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !busy else { return }
        if preset == nil { draft = "" }
        lines.append(Line(fromOwner: true, text: text))
        lines.append(Line(fromOwner: false, text: ""))
        busy = true
        status = "Thinking…"
        lastActivity = Date()
        let message = QuickChat.firstMessage(text, replyingTo: replyingTo)
        replyingTo = nil
        Task { await stream(message) }
    }

    private func stream(_ text: String) async {
        defer { busy = false; lastActivity = Date() }
        guard let token = await token() else {
            status = "Sign in to Edward first."
            if lines.last?.text.isEmpty == true { lines.removeLast() }
            return
        }
        var r = URLRequest(url: Settings.url("/api/chat"))
        r.httpMethod = "POST"
        r.timeoutInterval = 600
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        r.setValue("text/event-stream", forHTTPHeaderField: "Accept")
        r.setValue("\(Settings.cookieName)=\(token)", forHTTPHeaderField: "Cookie")
        r.nameThisMac()
        var body: [String: Any] = ["message": text]
        if let c = conversationID { body["conversation_id"] = c }
        r.httpBody = try? JSONSerialization.data(withJSONObject: body)
        // His emoji on the message; drawn here only when it is all he said.
        var reacted = ""
        do {
            let (bytes, response) = try await URLSession.shared.bytes(for: r)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else {
                status = "I didn't get an answer (\((response as? HTTPURLResponse)?.statusCode ?? 0))."
                if lines.last?.text.isEmpty == true { lines.removeLast() }
                return
            }
            for try await line in bytes.lines {
                guard line.hasPrefix("data:"),
                      let data = line.dropFirst(5).trimmingCharacters(in: .whitespaces).data(using: .utf8),
                      let ev = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { continue }
                if let c = ev["conversation_id"] as? String, !c.isEmpty { conversationID = c }
                switch ev["type"] as? String {
                case "content":
                    if let t = ev["content"] as? String, !lines.isEmpty { lines[lines.count - 1].text += t }
                    status = ""
                case "reaction":
                    reacted = ev["on"] as? Bool == false ? "" : ev["emoji"] as? String ?? ""
                case "tool_start":
                    status = QuickChat.status(forTool: ev["tool_name"] as? String ?? "")
                case "thinking", "reasoning":
                    if lines.last?.text.isEmpty ?? true, status.isEmpty || status == "Thinking…" { status = "Thinking…" }
                case "done":
                    status = ""
                default:
                    break
                }
            }
        } catch {
            status = "I lost the line to my Mac. Open it in Edward to see the answer."
        }
        if !reacted.isEmpty, lines.last?.text.isEmpty == true { lines[lines.count - 1].text = reacted }
        if lines.last?.text.isEmpty == true { lines.removeLast() }
    }
}

struct MiniChatView: View {
    @ObservedObject var model: MiniChatModel
    var onExpand: (String?) -> Void
    var onClose: () -> Void
    var onDelight: () -> Void = {}
    @FocusState private var focused: Bool

    private let emerald = Color(red: 0.24, green: 0.81, blue: 0.62)

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Image(nsImage: EdwardIcon.menuBar(size: 16)).renderingMode(.template).foregroundStyle(emerald)
                Text("Edward").font(.headline)
                if model.busy {
                    Circle().fill(emerald).frame(width: 6, height: 6).opacity(0.8)
                }
                Spacer()
                Button { model.reset(); focused = true } label: { Image(systemName: "square.and.pencil") }
                    .buttonStyle(.borderless).help("New chat").disabled(model.busy)
                Button { onExpand(model.conversationID) } label: { Image(systemName: "arrow.up.left.and.arrow.down.right") }
                    .buttonStyle(.borderless).help("Open in Edward (⌘↩)").keyboardShortcut(.return, modifiers: .command)
                Button(action: onClose) { Image(systemName: "xmark") }
                    .buttonStyle(.borderless).help("Close (Esc)").keyboardShortcut(.cancelAction)
            }
            if model.lines.isEmpty {
                VStack(alignment: .leading, spacing: 6) {
                    Text("What can I do for you?").foregroundStyle(.secondary)
                    HStack(spacing: 6) {
                        chip("What's on today?") { model.send("What's on today?") }
                        chip("What did I miss?") { model.send("What did I miss?") }
                        chip("Delight me ✨") { onDelight() }
                    }
                }
            } else {
                ScrollViewReader { proxy in
                    ScrollView {
                        VStack(alignment: .leading, spacing: 6) {
                            ForEach(model.lines) { l in bubble(l).id(l.id) }
                        }
                        .padding(.vertical, 2)
                    }
                    .frame(maxHeight: 320)
                    .onChange(of: model.lines.last?.text) { _, _ in if let id = model.lines.last?.id { proxy.scrollTo(id, anchor: .bottom) } }
                    .onAppear { if let id = model.lines.last?.id { proxy.scrollTo(id, anchor: .bottom) } }
                }
            }
            if !model.status.isEmpty { Text(model.status).font(.caption).foregroundStyle(.secondary) }
            HStack {
                TextField(model.lines.first?.fromOwner == false && model.lines.count == 1 ? "Reply to Edward…" : "Ask Edward…",
                          text: $model.draft, axis: .vertical)
                    .lineLimit(1...4)
                    .textFieldStyle(.roundedBorder)
                    .focused($focused)
                    .onSubmit { model.send() }
                    .disabled(model.busy)
                Button("Send") { model.send() }.disabled(model.busy || model.draft.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .padding(12)
        .frame(width: 340)
        // Translucent: the desktop shows through, frosted.
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(Color.primary.opacity(0.08)))
        .onAppear { focused = true }
    }

    @ViewBuilder private func bubble(_ l: MiniChatModel.Line) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            if let h = l.heading, !h.isEmpty { Text(h).font(.caption.bold()) }
            Text(l.text.isEmpty ? "…" : rendered(l.text)).textSelection(.enabled)
        }
        .padding(.horizontal, 10).padding(.vertical, 6)
        .background(l.fromOwner ? Color.primary.opacity(0.08) : emerald.opacity(0.14))
        .clipShape(RoundedRectangle(cornerRadius: 10))
        .frame(maxWidth: .infinity, alignment: l.fromOwner ? .trailing : .leading)
    }

    private func rendered(_ text: String) -> AttributedString {
        (try? AttributedString(markdown: text, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace))) ?? AttributedString(text)
    }

    private func chip(_ title: String, action: @escaping () -> Void) -> some View {
        Button(title, action: action).buttonStyle(.bordered).controlSize(.small)
    }
}

/// A floating panel that can take typing without stealing the app's windows;
/// it grows with the conversation (upward, from beside him).
final class MiniChatPanel: NSPanel {
    init(controller: NSViewController) {
        super.init(contentRect: NSRect(x: 0, y: 0, width: 340, height: 120),
                   styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        // Clear, so the SwiftUI material's frosted glass is the window.
        isOpaque = false
        backgroundColor = .clear
        hasShadow = true
        isMovableByWindowBackground = true
        level = .floating
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        isReleasedWhenClosed = false
        contentViewController = controller
    }

    override var canBecomeKey: Bool { true }
    override func cancelOperation(_ sender: Any?) { orderOut(nil) }
}
