#if DEBUG
import AppKit
import Combine
import EdwardCore
import WebKit

/// Try his body out without the app around it: no sign-in, no notifications,
/// no login item, and its own settings (never the installed app's).
///
///   swift build && .build/debug/EdwardForMac --lab script.txt [--out dir] [--show]
///
/// The script is one command a line (see `run`). Pictures and frames hold only
/// his own windows on a plain backdrop, never what is on the screen; without
/// `--show` his windows sit behind the wallpaper, so nobody is disturbed.
@MainActor
final class Lab: NSObject, NSApplicationDelegate {
    private let scanner = DesktopScanner()
    private var body: BodyController!
    private var prefs = BodyPrefs()
    private let system = SystemWatcher()
    private var lines: [String]
    private let out: URL
    private let show: Bool
    private var frames: (name: String, until: Date, n: Int, rect: CGRect)?
    private let began = Date()
    private var app: MainWindowController?
    // The app's own settings, in the lab's own store (never the installed app's).
    private lazy var store = PrefsStore()
    private lazy var updater = Updater()
    private lazy var place = LocationSharer()
    private var settingsBridge: SettingsBridge?
    private var settingsWindow: SettingsWindowController?
    private var watchPrefs: AnyCancellable?

    init?(arguments a: [String]) {
        guard let i = a.firstIndex(of: "--lab") else { return nil }
        // Never on to the whole app from a mistyped script.
        guard a.indices.contains(i + 1), let text = try? String(contentsOfFile: a[i + 1], encoding: .utf8) else {
            print("--lab needs a script file it can read")
            exit(64)
        }
        lines = text.split(separator: "\n").map(String.init).filter { !$0.hasPrefix("#") }
        let o = a.firstIndex(of: "--out").flatMap { a.indices.contains($0 + 1) ? a[$0 + 1] : nil }
        out = URL(fileURLWithPath: o ?? NSTemporaryDirectory())
        show = a.contains("--show")
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        body = BodyController(scanner: scanner)
        body.onPlaced = { [weak self] p in self?.prefs = p }
        body.onUnsaid = { print("  as notifications:", $0.map(\.body)) }
        body.start(prefs: prefs)
        settle()
        body.apply(FocusPolicy.decide(SystemState(), prefs: prefs))
        Timer.scheduledTimer(withTimeInterval: 1.0 / 15, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.frame() }
        }
        Task { @MainActor in
            for l in lines { await run(l) }
            NSApp.terminate(nil)
        }
    }

    /// Behind the wallpaper unless asked to be seen.
    private func settle() {
        guard !show else { return }
        for w in NSApp.windows { w.level = NSWindow.Level(rawValue: Int(CGWindowLevelForKey(.desktopWindow)) - 50) }
    }

    private func run(_ line: String) async {
        let p = line.split(separator: " ", maxSplits: 1).map(String.init)
        let arg = p.count > 1 ? p[1] : ""
        let nums = arg.split(separator: " ").compactMap { Double($0) }
        switch p.first ?? "" {
        case "prefs":
            if let d = try? JSONDecoder().decode(BodyPrefs.self, from: Data(arg.utf8)) { prefs = d; body.update(prefs: d) }
        case "wait": try? await Task.sleep(for: .seconds(nums.first ?? 1))
        case "drag":
            // "drag x y": his feet end up there.
            let f = body.panel.footPoint
            body.drag(from: f, to: NSPoint(x: nums[0], y: nums[1]))
        case "act": print("  ", body.act(arg))
        case "displays":
            // "displays" = the real ones; "displays main" = only the built-in; "displays 1920 1200" = the main one at another size.
            let real = NSScreen.screens.map(\.asDisplay)
            if arg == "main" { scanner.displays = { [real[0]] } }
            else if nums.count == 2 {
                var d = real[0]
                d.frame.size = CGSize(width: nums[0], height: nums[1])
                d.visible.size = CGSize(width: nums[0], height: nums[1] - 33)
                scanner.displays = { [d] + real.dropFirst() }
            } else { scanner.displays = { NSScreen.screens.map(\.asDisplay) } }
            body.displaysChanged()
        case "restart":
            // The settings as they were saved, read by a new body.
            if let d = try? JSONEncoder().encode(prefs), let p = try? JSONDecoder().decode(BodyPrefs.self, from: d) {
                body.panel.orderOut(nil)
                body = BodyController(scanner: scanner)
                body.onPlaced = { [weak self] p in self?.prefs = p }
                prefs = p
                body.start(prefs: p)
                body.apply(FocusPolicy.decide(SystemState(), prefs: p))
            }
        case "drop": body.drop()
        case "home": body.goHome()
        case "mood": body.update(presence: Presence(mood: arg, line: "", handsDown: false, known: true))
        case "focus": body.apply(FocusPolicy.decide(SystemState(focus: arg == "on"), prefs: prefs))
        case "lock": body.apply(FocusPolicy.decide(SystemState(locked: arg == "on"), prefs: prefs))
        case "go":
            // "go right", "go wander 40"
            let w = arg.split(separator: " ")
            if let place = Place(String(w[0])) { print("  ", body.go(to: place, seconds: w.count > 1 ? Double(w[1]) : nil)) }
        case "say": _ = body.say(arg)
        case "idle": body.pretendIdle(nums.first ?? 0)
        case "shape": body.panel.outline = .init(headTop: nums[0], halfWidth: nums[1])
        case "bubble": print("   bubble up:", body.bubbleShown)
        case "system":
            // The real full-screen and Focus readings from here on, once a second.
            system.bodyDisplay = { [weak self] in self?.scanner.screen?.frame }
            system.onChange = { [weak self] st in
                guard let self else { return }
                self.body.apply(FocusPolicy.decide(st, prefs: self.prefs))
                print("   full screen here:", st.fullScreenApp, "shown:", self.body.isShown)
            }
            Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in MainActor.assumeIsolated { self?.system.poll() } }
        case "wander": body.wander()
        case "wear":
            // "wear {shape}", or "wear" for himself.
            body.update(presence: Presence(mood: "idle", line: "", handsDown: false, known: true, wearing: arg.isEmpty ? nil : arg))
        case "hide": body.apply(FocusPolicy.decide(SystemState(fullScreenApp: arg == "on"), prefs: prefs))
        case "ask": body.poke(.ask)
        case "choices":
            body.offerTakesKeys = arg == "keys"
            body.poke(.choices)
        case "offer":
            // What the owner picks from here on is printed, not done.
            body.onAsk = { print("   asked:", $0) }
            body.onHide = { print("   hide, until called:", $0) }
            body.onOpenChat = { print("   chat") }
            body.onOpenSettings = { print("   settings") }
            print("   offer open:", body.offerOpen, "talking:", body.talking)
        case "app":
            // The app's window beside him, as in the real app: Talk to me opens its live voice.
            // Point it at a harness with `-EdwardBaseURL http://localhost:3100`, never at the live Edward.
            guard Settings.baseURL.host == "localhost" else { print("   app: only with a localhost EdwardBaseURL"); break }
            let bridge = SettingsBridge(store: store, updater: updater, place: place) { [weak self] in print("   send home"); self?.body.goHome() }
            let w = MainWindowController(settings: bridge)
            (app, settingsBridge) = (w, bridge)
            store.prefs = prefs
            watchPrefs = store.$prefs.dropFirst().sink { [weak self] p in
                self?.prefs = p
                self?.body.update(prefs: p)
            }
            body.onTalk = { [weak w] c in print("   talk in:", c ?? "a new chat"); w?.talk(in: c) }
            body.onStopTalking = { [weak w] in print("   stop talking"); w?.stopTalking() }
            w.onTalking = { [weak self] on in print("   microphone on:", on); self?.body.talking = on }
        case "press":
            // "press dx dy": a click there, in points from his feet, given to his own windows. The real pointer stays put.
            let at = NSPoint(x: body.panel.footPoint.x + nums[0], y: body.panel.footPoint.y + nums[1])
            let hit = NSApp.windows.filter { $0.isVisible && ($0 === body.panel || !$0.ignoresMouseEvents) && $0.frame.contains(at) && $0 !== app?.window }
            guard let w = hit.max(by: { $0.level.rawValue < $1.level.rawValue }) else { print("   nothing there"); break }
            await click(w, at: w.convertPoint(fromScreen: at))
        case "toolbar":
            // The menu bar's small settings; its "All settings" goes where the app's does.
            let w = SettingsWindowController(store: store, updater: updater, place: place, onAllSettings: { [weak self] in
                print("   all settings")
                self?.settingsWindow?.close()
                self?.app?.bringForward(path: AppDelegate.allSettings)
            }, onAddress: { print("   address") })
            settingsWindow = w
            w.show()
        case "updater": print("   updater:", updater.installed, "|", updater.line, "|", updater.button)
        case "stored": print("   stored:", (try? JSONEncoder().encode(store.prefs)).map { String(decoding: $0, as: UTF8.self) } ?? "")
        case "tap":
            // "tap x y": a click in the small settings, in points from its content's top left. The real pointer stays put.
            guard let w = settingsWindow?.window, let h = w.contentView?.frame.height else { print("   no window"); break }
            await click(w, at: NSPoint(x: nums[0], y: h - nums[1]))
        case "window":
            // "window name": a picture of the small settings, or of the app's window, alone.
            guard let w = settingsWindow?.window?.isVisible == true ? settingsWindow?.window : app?.window else { break }
            print("   window:", w.title, w.frame)
            // Drawn by the views themselves, so it works on any Space and shows nothing else.
            let to = out.appendingPathComponent(arg + ".png")
            if let web = w.contentView as? WKWebView {
                if let tiff = try? await web.takeSnapshot(configuration: nil).tiffRepresentation { try? NSBitmapImageRep(data: tiff)?.representation(using: .png, properties: [:])?.write(to: to) }
            } else if let v = w.contentView, let rep = v.bitmapImageRepForCachingDisplay(in: v.bounds) {
                v.cacheDisplay(in: v.bounds, to: rep)
                try? rep.representation(using: .png, properties: [:])?.write(to: to)
            }
        case "recent": body.recentConversation = { arg.isEmpty ? nil : arg }
        case "lockmic": app?.stopTalking()
        case "page":
            if let v = app?.webView { print("   page:", v.url?.absoluteString ?? "", "|", (try? await v.evaluateJavaScript(arg)).map { "\($0)" } ?? "nil", "| mic", v.microphoneCaptureState.rawValue) }
        case "backdrop":
            // Something of ours behind him, so a picture shows nothing of the owner's screen.
            let w = NSWindow(contentRect: NSRect(x: body.panel.footPoint.x - 230, y: body.panel.footPoint.y, width: 460, height: 270), styleMask: .borderless, backing: .buffered, defer: false)
            let g = CAGradientLayer()
            g.colors = [NSColor.systemIndigo.cgColor, NSColor.systemTeal.cgColor, NSColor.systemOrange.cgColor]
            g.endPoint = CGPoint(x: 1, y: 1)
            w.contentView?.wantsLayer = true
            w.contentView?.layer = g
            w.level = .floating
            w.isReleasedWhenClosed = false
            w.orderFrontRegardless()
            body.panel.orderFrontRegardless()
        case "pointer":
            // "pointer on" rests a pretend pointer on him; "pointer off" takes it away. The owner's own is left alone.
            body.pointer = { [weak body] in
                guard arg == "on", let f = body?.anchorFrame else { return NSPoint(x: -5000, y: -5000) }
                return NSPoint(x: f.midX, y: f.midY)
            }
        case "hovering": print("   hovering:", body.hovering)
        case "beat": body.beat(arg)
        case "delight": body.delight()
        case "notice":
            let t = arg.components(separatedBy: "|")
            _ = body.speak(notice: t[0], body: t.count > 1 ? t[1] : "", url: "/today")
        case "shot": settle(); save(arg, rect: view())
        case "rec":
            let w = arg.split(separator: " ")
            frames = (String(w[0]), Date().addingTimeInterval(Double(w[1]) ?? 3), 0, view())
        default: break
        }
        settle()
        let f = body.panel.footPoint
        if let p = body.lastPoke { print("   last click:", p) }
        print(String(format: "%6.2f  %@  → x %.0f y %.0f", Date().timeIntervalSince(began), line, f.x, f.y))
        fflush(stdout)
    }

    private func click(_ w: NSWindow, at p: NSPoint) async {
        for t in [NSEvent.EventType.leftMouseDown, .leftMouseUp] {
            if let e = NSEvent.mouseEvent(with: t, location: p, modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
                                          windowNumber: w.windowNumber, context: nil, eventNumber: 0, clickCount: 1, pressure: t == .leftMouseDown ? 1 : 0) { w.sendEvent(e) }
            try? await Task.sleep(for: .milliseconds(60))
        }
    }

    private func view() -> CGRect {
        let s = NSScreen.screens.first { $0.frame.contains(CGPoint(x: body.panel.footPoint.x, y: body.panel.footPoint.y + 20)) } ?? NSScreen.screens[0]
        return CGRect(x: s.frame.minX, y: s.frame.minY, width: s.frame.width, height: min(s.frame.height, 420))
    }

    private func frame() {
        guard var f = frames else { return }
        settle()
        if Date() > f.until { frames = nil; return }
        save(String(format: "%@-%04d", f.name, f.n), rect: f.rect)
        f.n += 1
        frames = f
    }

    /// CGWindowListCreateImageFromArray, looked up at run time (the SDK hides
    /// it): an app may always picture its own windows.
    private typealias Capture = @convention(c) (CGRect, CFArray, UInt32, UInt32) -> Unmanaged<CGImage>?
    private static let capture: Capture? = dlsym(UnsafeMutableRawPointer(bitPattern: -2), "CGWindowListCreateImageFromArray")
        .map { unsafeBitCast($0, to: Capture.self) }

    private func save(_ name: String, rect: CGRect) {
        let main = NSScreen.screens[0].frame.height
        var ids = NSApp.windows.filter { $0.isVisible && $0.windowNumber > 0 }.map { UnsafeRawPointer(bitPattern: UInt($0.windowNumber)) }
        guard let list = CFArrayCreate(nil, &ids, ids.count, nil),
              let img = Self.capture?(Desktop.flip(rect, mainHeight: main), list, 0, 0)?.takeRetainedValue(),
              let ctx = CGContext(data: nil, width: img.width, height: img.height, bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else { return }
        let all = CGRect(x: 0, y: 0, width: img.width, height: img.height)
        ctx.setFillColor(CGColor(red: 0.42, green: 0.53, blue: 0.62, alpha: 1))
        ctx.fill(all)
        ctx.draw(img, in: all)
        guard let done = ctx.makeImage() else { return }
        try? NSBitmapImageRep(cgImage: done).representation(using: .png, properties: [:])?.write(to: out.appendingPathComponent(name + ".png"))
    }
}
#endif
