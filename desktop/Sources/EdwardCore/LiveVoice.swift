import Foundation

/// Talking to Edward from his body. There is one live voice on the Mac, the app's own
/// (`/chat?voice=1` in the main window). His body opens it, shows that the
/// microphone is on, and can end it; it hears nothing itself.
public enum LiveVoice {
    /// Where the app opens live voice, on the quick chat's conversation while that one carries on.
    public static func path(conversation: String?) -> String {
        var c = URLComponents()
        c.path = "/chat"
        c.queryItems = (conversation.flatMap { $0.isEmpty ? nil : [URLQueryItem(name: "c", value: $0)] } ?? []) + [URLQueryItem(name: "voice", value: "1")]
        return c.string ?? "/chat?voice=1"
    }

    /// The page's End button (components/chat/ContinuousVoiceView.tsx), which
    /// is there exactly while live voice is up: a voice memo has none.
    static let end = #"document.querySelector('button[aria-label="End voice"]')"#
    public static let isUp = "!!\(end)"
    public static let stop = "(() => { const b = \(end); if (b) b.click(); return !!b })()"

    /// The hover hint on his body.
    public static func hoverHint(live: Bool, click: BodyPrefs.Click) -> String? {
        live ? "Click to stop" : (click == .talk ? "Click to talk" : nil)
    }
}
