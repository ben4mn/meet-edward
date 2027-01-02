import AppKit
import EdwardCore
import WebKit

/// Where the packed body and the menu-bar mark are: the Swift package's bundle
/// under `swift build`, the app's under Xcode.
let bodyBundle: Bundle = {
    #if SWIFT_PACKAGE
    return .module
    #else
    return .main
    #endif
}()

/// Edward's clay body, live: the same one the web draws, packed into one page
/// that fetches nothing (Resources/body.html; frontend/scripts/clay/body.cjs),
/// in a clear web view. This only passes on what it is told. It remembers it
/// too, so a page that is still loading, or one the system threw away, is told
/// everything again.
@MainActor
final class ClayBody: NSObject {
    let view: WKWebView
    /// How big he is now, in artboard units; nil: himself.
    var onOutline: (BodyContract.Outline?) -> Void = { _ in }

    private var inputs: [String: String] = [:]
    private var shape: String?
    private var feeling: String?
    private var playing = true
    private var ready = false

    override init() {
        let setup = WKWebViewConfiguration()
        setup.suppressesIncrementalRendering = true
        view = WKWebView(frame: .zero, configuration: setup)
        super.init()
        setup.userContentController.add(Listener(self), name: "edward")
        view.setValue(false, forKey: "drawsBackground")
        view.underPageBackgroundColor = .clear
        view.allowsMagnification = false
        view.unregisterDraggedTypes()
        view.setAccessibilityHidden(true)
        view.navigationDelegate = self
        load()
    }

    private func load() {
        ready = false
        guard let file = bodyBundle.url(forResource: "body", withExtension: "html"),
              // How fast he is moved, on his own artboard: his feet step to match, whatever his size.
              let page = URL(string: "#live&fps=60&calm=20&detail=56&walk=\(Walker.walkSpeed / BodyPanel.baseScale)&run=\(Walker.runSpeed / BodyPanel.baseScale)", relativeTo: file) else {
            NSLog("Edward's body.html is missing from the app")
            return
        }
        view.loadFileURL(page.absoluteURL, allowingReadAccessTo: file)
    }

    /// One input, by the contract's names. Telling him the same again costs nothing.
    func set(_ name: String, _ value: Double) { set(name, js: String(value)) }
    func set(_ name: String, _ value: Bool) { set(name, js: String(value)) }

    private func set(_ name: String, js: String) {
        guard inputs[name] != js else { return }
        inputs[name] = js
        run("edward.set('\(name)',\(js))")
    }

    /// A blink, a full turn on the spot, or one of the contract's beats.
    func fire(_ name: String) {
        guard name == "blink" || name == "spin" || BodyContract.beats.contains(name) else { return }
        run("edward.fire('\(name)')")
    }

    /// The shape he has on (`MindNow.wearing`, JSON); nil: himself.
    func wear(_ json: String?) {
        guard json != shape else { return }
        shape = json
        if json == nil { onOutline(nil) }
        run("edward.wear(\(json ?? "null"))")
    }

    /// The face he put on himself (`MindNow`'s `moving`, JSON); nil: it follows what he does.
    func face(_ json: String?) {
        guard json != feeling else { return }
        feeling = json
        run("edward.face(\(json ?? "null"))")
    }

    func play() {
        guard !playing else { return }
        playing = true
        run("edward.play()")
    }

    func pause() {
        guard playing else { return }
        playing = false
        run("edward.pause()")
    }

    private func run(_ js: String) {
        // `void 0`: nothing he answers has to cross back.
        if ready { view.evaluateJavaScript("\(js);void 0") }
    }

    fileprivate func told(_ message: [String: Any]) {
        if message["ready"] != nil {
            ready = true
            for (name, js) in inputs { run("edward.set('\(name)',\(js))") }
            if let shape { run("edward.wear(\(shape))") }
            if let feeling { run("edward.face(\(feeling))") }
            run(playing ? "edward.play()" : "edward.pause()")
        }
        if let box = message["outline"] as? [String: Double], let top = box["headTop"], let half = box["halfWidth"], shape != nil {
            onOutline(.init(headTop: top, halfWidth: half, below: box["below"] ?? 0))
        }
        if let error = message["error"] { NSLog("Edward's body: %@", "\(error)") }
    }

    /// The content controller keeps what it calls: this keeps it from keeping him.
    private final class Listener: NSObject, WKScriptMessageHandler {
        weak var body: ClayBody?
        init(_ body: ClayBody) { self.body = body }
        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            if let said = message.body as? [String: Any] { body?.told(said) }
        }
    }
}

extension ClayBody: WKNavigationDelegate {
    /// The system took the page's process back (memory, a GPU reset).
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { load() }
}
