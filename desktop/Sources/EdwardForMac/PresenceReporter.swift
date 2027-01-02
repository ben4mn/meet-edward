import AppKit
import EdwardCore

/// Tells Edward which Mac this is and whether the owner is at it: a presence
/// beacon (POST /api/presence/beacon, kind "mac") every 30 s and the moment
/// they come back, so Edward knows where the owner is working.
/// Input idle time comes from the window server (no grant needed).
@MainActor
final class PresenceReporter {
    var token: () async -> String? = { nil }
    var name: () -> String? = { nil }
    var locked: () -> Bool = { false }
    /// The owner back after a while away (≥ 5 min).
    var onWelcomeBack: () -> Void = {}

    private var lastIdle: Int = 0
    private var lastSent = Date.distantPast

    static let deviceID: String = {
        let key = "EdwardDeviceID"
        if let id = UserDefaults.standard.string(forKey: key) { return id }
        let id = "mac-app-" + UUID().uuidString.lowercased()
        UserDefaults.standard.set(id, forKey: key)
        return id
    }()

    static var defaultName: String {
        var size = 0
        sysctlbyname("hw.model", nil, &size, nil, 0)
        var buf = [CChar](repeating: 0, count: max(size, 1))
        sysctlbyname("hw.model", &buf, &size, nil, 0)
        let model = String(cString: buf)
        let laptop = NSScreen.screens.contains { s in
            (s.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber).map { CGDisplayIsBuiltin($0.uint32Value) != 0 } ?? false
        }
        return SurfaceName.friendly(computerName: Host.current().localizedName ?? "", model: model, laptop: laptop)
    }

    func start() {
        Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.poll() }
        }
        poll()
    }

    private static var idleSeconds: Int {
        guard let any = CGEventType(rawValue: ~0) else { return 0 }
        return Int(CGEventSource.secondsSinceLastEventType(.combinedSessionState, eventType: any))
    }

    private func poll() {
        let idle = Self.idleSeconds
        let cameBack = idle < 5 && lastIdle >= 5
        if cameBack, Placement.welcomesBack(awayFor: TimeInterval(lastIdle)) { onWelcomeBack() }
        lastIdle = idle
        if cameBack || Date().timeIntervalSince(lastSent) >= 30 {
            lastSent = Date()
            Task { await send(idle: idle) }
        }
    }

    private func send(idle: Int) async {
        guard let t = await token() else { return }
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0"
        let body: [String: Any] = [
            "device_id": Self.deviceID,
            "device_name": (name()?.isEmpty == false ? name()! : Self.defaultName),
            "kind": "mac",
            "state": SurfaceName.beaconState(idleSeconds: idle, locked: locked()),
            "idle_seconds": idle,
            // Who is signed in here, not who is sitting here.
            "account": SharedPlace.account(full: NSFullUserName(), short: NSUserName()),
            "app": "Edward for Mac \(version)",
            "capabilities": ["desktop-body", "notifications"],
        ]
        var r = URLRequest(url: Settings.url("/api/presence/beacon"))
        r.httpMethod = "POST"
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        r.setValue("\(Settings.cookieName)=\(t)", forHTTPHeaderField: "Cookie")
        r.nameThisMac()
        r.httpBody = try? JSONSerialization.data(withJSONObject: body)
        _ = try? await URLSession.shared.data(for: r)
    }
}
