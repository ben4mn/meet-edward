import AppKit
import EdwardCore
import WebKit

/// The app itself: the PWA (`/today`) in a WKWebView — "the same as the web
/// app". Its persistent website data store holds the same `edward_token`
/// session cookie the browser would; the body's link reads it from there,
/// so signing in once signs in both.
final class MainWindowController: NSWindowController, WKNavigationDelegate, WKUIDelegate {
    let webView: WKWebView

    init(settings: SettingsBridge? = nil) {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()
        // The page knows it is inside Edward for Mac (frontend lib/presenceBeacon.ts):
        // the app reports this Mac's presence itself, so the page doesn't. And the
        // backend reads which Mac a message was written on.
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0"
        config.applicationNameForUserAgent = "EdwardForMac/\(version) EdwardDevice/\(PresenceReporter.deviceID)"
        // Live voice opens from his body, with no tap in the page: his voice plays all the same.
        config.mediaTypesRequiringUserActionForPlayback = []
        webView = WKWebView(frame: .zero, configuration: config)
        webView.allowsBackForwardNavigationGestures = true
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1100, height: 760),
            // A plain title bar above the page: drawing the page under a
            // transparent bar left nothing to drag and covered the app's own
            // header.
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered, defer: false)
        window.title = "Edward"
        window.isMovable = true
        window.contentView = webView
        window.setFrameAutosaveName("EdwardMainWindow")
        window.isReleasedWhenClosed = false
        window.center()
        super.init(window: window)
        webView.navigationDelegate = self
        webView.uiDelegate = self
        watchMic = webView.observe(\.microphoneCaptureState) { [weak self] _, _ in
            Task { @MainActor in await self?.micChanged() }
        }
        settings?.attach(to: webView)
        open(path: "/today")
    }

    required init?(coder: NSCoder) { nil }

    func open(path: String) {
        webView.load(URLRequest(url: Settings.url(path)))
    }

    func bringForward(path: String? = nil) {
        if let path { open(path: path) }
        showWindow(nil)
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    // MARK: talking to him (`LiveVoice`)

    /// Live voice came up with the microphone on, or went.
    var onTalking: (Bool) -> Void = { _ in }
    private var watchMic: NSKeyValueObservation?

    /// Edward's live voice, as everywhere else in the app; one already up is only brought forward.
    func talk(in conversation: String?) {
        Task { @MainActor in
            let up = await self.liveVoiceIsUp()
            self.bringForward(path: up ? nil : LiveVoice.path(conversation: conversation))
        }
    }

    /// The page's own End, so it never shows listening with the microphone off.
    /// A page that doesn't answer loses the microphone anyway.
    func stopTalking() {
        Task { @MainActor in
            guard self.webView.microphoneCaptureState != .none else { return }
            let live = await self.liveVoiceIsUp()
            _ = try? await self.webView.evaluateJavaScript(LiveVoice.stop)
            try? await Task.sleep(for: .seconds(1))
            if live, self.webView.microphoneCaptureState != .none { await self.webView.setMicrophoneCaptureState(.none) }
        }
    }

    private func liveVoiceIsUp() async -> Bool {
        (try? await webView.evaluateJavaScript(LiveVoice.isUp)) as? Bool ?? false
    }

    private func micChanged() async {
        let live = await liveVoiceIsUp()
        onTalking(webView.microphoneCaptureState == .active && live)
    }

    /// The session cookie the PWA holds, if the owner is signed in.
    func sessionToken() async -> String? {
        let cookies = await webView.configuration.websiteDataStore.httpCookieStore.allCookies()
        let host = Settings.baseURL.host ?? ""
        return cookies.first { $0.name == Settings.cookieName && host.hasSuffix($0.domain.trimmingCharacters(in: CharacterSet(charactersIn: "."))) }?.value
    }

    // Links that leave Edward open in the browser.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        guard let url = action.request.url else { return .allow }
        let ours = url.host == Settings.baseURL.host || url.scheme == "about" || url.scheme == "blob" || url.scheme == "data"
        if !ours, action.navigationType == .linkActivated {
            NSWorkspace.shared.open(url)
            return .cancel
        }
        return .allow
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url { NSWorkspace.shared.open(url) }
        return nil
    }

    // the page's file inputs (the chat's paperclip) open a picker.
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let c = OpenPanelPolicy.config(pageAllowsMultiple: parameters.allowsMultipleSelection,
                                       pageAllowsDirectories: parameters.allowsDirectories)
        let panel = NSOpenPanel()
        panel.canChooseFiles = c.canChooseFiles
        panel.canChooseDirectories = c.canChooseDirectories
        panel.allowsMultipleSelection = c.allowsMultiple
        panel.message = c.allowsMultiple ? "Choose files for Edward" : "Choose a file for Edward"
        guard let window else {
            completionHandler(panel.runModal() == .OK ? panel.urls : nil)
            return
        }
        panel.beginSheetModal(for: window) { response in
            completionHandler(response == .OK ? panel.urls : nil)
        }
    }

    // voice memos and live voice in the page. macOS still asks the owner once
    // for the app's microphone (NSMicrophoneUsageDescription); this only
    // stops WebKit asking again per page, and only for Edward's own origin.
    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                 decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        let kind: MediaCapturePolicy.Kind
        switch type {
        case .microphone: kind = .microphone
        case .camera: kind = .camera
        default: kind = .cameraAndMicrophone
        }
        let d = MediaCapturePolicy.decide(scheme: origin.protocol, host: origin.host, kind: kind, base: Settings.baseURL)
        decisionHandler(d == .grant ? .grant : .deny)
    }
}
