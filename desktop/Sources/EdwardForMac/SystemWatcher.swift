import AppKit
import EdwardCore
import Intents

/// What the system says about the owner, kept current: their Focus (INFocusStatusCenter,
/// polled — macOS has no change notification for it), a full-screen app in
/// front, screen sharing, sleep and lock, reduced motion, and the menu-bar
/// holds. Every change goes through FocusPolicy (EdwardCore).
@MainActor
final class SystemWatcher {
    private(set) var state = SystemState()
    var onChange: (SystemState) -> Void = { _ in }
    private var timer: Timer?

    func start() {
        let ws = NSWorkspace.shared.notificationCenter
        ws.addObserver(forName: NSWorkspace.willSleepNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.update { $0.asleep = true } }
        }
        ws.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.update { $0.asleep = false } }
        }
        ws.addObserver(forName: NSWorkspace.screensDidSleepNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.update { $0.asleep = true } }
        }
        ws.addObserver(forName: NSWorkspace.screensDidWakeNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.update { $0.asleep = false } }
        }
        ws.addObserver(forName: NSWorkspace.activeSpaceDidChangeNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.poll() }
        }
        ws.addObserver(forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.poll() }
        }
        ws.addObserver(forName: NSWorkspace.accessibilityDisplayOptionsDidChangeNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.poll() }
        }
        let dist = DistributedNotificationCenter.default()
        dist.addObserver(forName: .init("com.apple.screenIsLocked"), object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.update { $0.locked = true } }
        }
        dist.addObserver(forName: .init("com.apple.screenIsUnlocked"), object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.update { $0.locked = false } }
        }
        INFocusStatusCenter.default.requestAuthorization { [weak self] _ in
            Task { @MainActor in self?.poll() }
        }
        timer = Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.poll() }
        }
        poll()
    }

    func hide(for seconds: TimeInterval?) {
        update { $0.hiddenUntil = seconds.map { Date().addingTimeInterval($0) } }
    }

    func quiet(for seconds: TimeInterval?) {
        update { $0.quietUntil = seconds.map { Date().addingTimeInterval($0) } }
    }

    private func update(_ change: (inout SystemState) -> Void) {
        var s = state
        change(&s)
        guard s != state else { return }
        state = s
        onChange(s)
    }

    func poll() {
        update { s in
            let center = INFocusStatusCenter.default
            s.focus = center.authorizationStatus == .authorized ? center.focusStatus.isFocused : nil
            s.fullScreenApp = fullScreenAppInFront()
            s.screenSharing = Self.sharingScreen()
            s.reduceMotion = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
            // A hold that has lapsed is forgotten.
            if let h = s.hiddenUntil, h <= Date() { s.hiddenUntil = nil }
            if let q = s.quietUntil, q <= Date() { s.quietUntil = nil }
        }
    }

    /// The display his body is on (Cocoa): only a full-screen app there covers him.
    var bodyDisplay: () -> CGRect? = { nil }

    /// A full-screen app (or a presentation, which runs full screen) owns his
    /// display: a window covering it, with no desktop behind (Desktop.fullScreen).
    private func fullScreenAppInFront() -> Bool {
        guard let main = NSScreen.screens.first?.frame else { return false }
        let mine = Desktop.flip(bodyDisplay() ?? main, mainHeight: main.height)
        let info = CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as? [[String: Any]] ?? []
        var windows: [CGRect] = [], desktops: [CGRect] = []
        for w in info {
            guard let layer = w[kCGWindowLayer as String] as? Int, let pid = w[kCGWindowOwnerPID as String] as? Int32,
                  let b = w[kCGWindowBounds as String] as? [String: CGFloat],
                  let x = b["X"], let y = b["Y"], let width = b["Width"], let height = b["Height"] else { continue }
            let r = CGRect(x: x, y: y, width: width, height: height)
            let alpha = w[kCGWindowAlpha as String] as? Double ?? 1
            if layer == 0, alpha > 0.05, pid != ProcessInfo.processInfo.processIdentifier { windows.append(r) }
            // The desktop's icons, and the strip behind the menu bar one level above them.
            let icons = Int(CGWindowLevelForKey(.desktopIconWindow))
            if layer == icons || layer == icons + 1 { desktops.append(r) }
        }
        return Desktop.fullScreen(windows, display: mine, desktops: desktops)
    }

    /// Screen sharing, as far as another app can tell (EdwardCore.ScreenShare):
    /// Zoom's share host with windows on screen, or a sharing title where one
    /// is readable. A call with the camera on is not a share. Not exhaustive:
    /// a browser tab sharing the screen is invisible to other apps.
    static func sharingScreen() -> Bool {
        let running = NSWorkspace.shared.runningApplications.compactMap { $0.localizedName }
        let info = CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as? [[String: Any]] ?? []
        let windows = info.map { w -> ShareWindow in
            let b = w[kCGWindowBounds as String] as? [String: CGFloat] ?? [:]
            return ShareWindow(owner: w[kCGWindowOwnerName as String] as? String ?? "",
                               name: w[kCGWindowName as String] as? String,
                               onScreen: (w[kCGWindowIsOnscreen as String] as? Bool) ?? true,
                               width: Double(b["Width"] ?? 0), height: Double(b["Height"] ?? 0))
        }
        return ScreenShare.detect(running: running, windows: windows) != nil
    }
}
