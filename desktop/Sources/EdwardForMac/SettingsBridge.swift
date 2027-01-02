import AppKit
import Combine
import EdwardCore
import WebKit

/// The settings page's way to this Mac's own settings (`MacSettings`): the
/// page posts `{}` to read them and `{id, value}` to change one, and gets the
/// rows back (frontend/lib/macSettings.ts). When something here moves without
/// the page (an update, the menu, the location), the page is told to ask again.
@MainActor
final class SettingsBridge: NSObject, WKScriptMessageHandlerWithReply {
    static let name = "edwardMacSettings"

    private let store: PrefsStore
    private let updater: Updater
    private let place: LocationSharer
    private let onSendHome: () -> Void
    private weak var webView: WKWebView?
    private var watching: Set<AnyCancellable> = []

    init(store: PrefsStore, updater: Updater, place: LocationSharer, onSendHome: @escaping () -> Void) {
        (self.store, self.updater, self.place, self.onSendHome) = (store, updater, place, onSendHome)
        super.init()
    }

    func attach(to webView: WKWebView) {
        self.webView = webView
        webView.configuration.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: Self.name)
        Publishers.Merge3(store.$prefs.map { _ in () }, updater.objectWillChange.map { _ in () }, place.objectWillChange.map { _ in () })
            .debounce(for: .milliseconds(150), scheduler: RunLoop.main)
            .sink { [weak self] in
                self?.webView?.evaluateJavaScript("window.dispatchEvent(new Event('edward:mac-settings'))", completionHandler: nil)
            }
            .store(in: &watching)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) async -> (Any?, String?) {
        let from = message.frameInfo.securityOrigin
        guard MacSettings.mayAsk(scheme: from.protocol, host: from.host, port: from.port, mainFrame: message.frameInfo.isMainFrame, base: Settings.baseURL)
        else { return (nil, "Only Edward's own page can ask.") }
        if let body = message.body as? [String: Any], let id = body["id"] as? String {
            let value = body["value"].flatMap { $0 is NSNull ? nil : $0 }
            var p = store.prefs
            switch MacSettings.change(id, to: value, in: &p) {
            case .changed: store.prefs = p
            case .sendHome: onSendHome()
            case .version: Task { await updater.updateAvailable ? updater.install() : updater.check() }
            case .refused: return (nil, "This Mac doesn't take that.")
            }
        }
        return (rows(), nil)
    }

    private func rows() -> Any? {
        let facts = MacSettings.Facts(
            displays: NSScreen.screens.map(\.localizedName), ownName: PresenceReporter.defaultName, place: place.status,
            version: updater.installed, versionLine: updater.line, versionButton: updater.button, versionBusy: updater.busy,
            loginBlocked: LoginItemSync.status == .requiresApproval)
        guard let data = try? JSONEncoder().encode(MacSettings.rows(store.prefs, facts)) else { return nil }
        return try? JSONSerialization.jsonObject(with: data)
    }
}

/// The updater in the settings' words.
extension Updater {
    var busy: Bool { [.checking, .downloading, .installing].contains(phase) }

    var button: String { updateAvailable ? "Update to \(release?.version ?? "")" : "Check again" }

    var line: String {
        switch phase {
        case .checking: return "Checking…"
        case .downloading: return "Downloading the new version…"
        case .installing: return "Installing. I'll reopen in a moment."
        case .failed(let why): return why
        case .idle:
            guard let r = release else { return "" }
            if updateAvailable { return "Version \(r.version ?? "") is ready to install." }
            return r.available ? "You're up to date." : "No build has been published yet."
        }
    }
}
