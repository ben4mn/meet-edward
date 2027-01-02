import AppKit
import CoreLocation
import EdwardCore

/// This Mac's place, when the owner switched it on here (one Mac at a time). While on, it reports where the Mac
/// is every 15 minutes it is awake and when it wakes; the place is named on
/// this Mac. Off tells the backend, which forgets the position at once.
/// The rules are the backend's: `services/device_service.py`.
@MainActor
final class LocationSharer: NSObject, ObservableObject, CLLocationManagerDelegate {
    var token: () async -> String? = { nil }
    var name: () -> String? = { nil }

    @Published private(set) var status = ""

    private let manager = CLLocationManager()
    private let geocoder = CLGeocoder()
    private var on = false
    /// The backend has heard the switch's present value.
    private var told = false
    private var timer: Timer?
    /// The backend may hold a position from here: kept across launches, so an off it never heard is still sent.
    private var mayBeHeld: Bool {
        get { UserDefaults.standard.bool(forKey: "EdwardLocationHeld") }
        set { UserDefaults.standard.set(newValue, forKey: "EdwardLocationHeld") }
    }

    override init() {
        super.init()
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyHundredMeters
        NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { [weak self] _ in
            // The network takes a moment to come back.
            DispatchQueue.main.asyncAfter(deadline: .now() + 20) { MainActor.assumeIsolated { self?.look() } }
        }
    }

    /// The switch, at launch and on every change. A Mac that never shared says nothing.
    func set(_ wanted: Bool, launch: Bool = false) {
        guard wanted != on || launch else { return }
        on = wanted
        told = !wanted && !mayBeHeld
        timer?.invalidate()
        timer = nil
        if wanted {
            status = "Finding this Mac…"
            timer = Timer.scheduledTimer(withTimeInterval: SharedPlace.every, repeats: true) { [weak self] _ in
                MainActor.assumeIsolated { self?.look() }
            }
            look()
        } else {
            status = ""
            if !told { Task { await tellOff() } }
        }
    }

    private func look() {
        guard on else { return }
        switch manager.authorizationStatus {
        case .notDetermined: manager.requestWhenInUseAuthorization()
        case .denied, .restricted: status = SharedPlace.denied
        default: manager.requestLocation()
        }
    }

    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        MainActor.assumeIsolated {
            if self.manager.authorizationStatus != .notDetermined { look() }
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard let fix = locations.last else { return }
        MainActor.assumeIsolated { _ = Task { await send(fix) } }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        MainActor.assumeIsolated {
            guard on else { return }
            status = (error as? CLError)?.code == .denied ? SharedPlace.denied : "I couldn't tell where this Mac is. I'll try again in 15 minutes."
        }
    }

    private func send(_ fix: CLLocation) async {
        guard on else { return }
        if !told {
            mayBeHeld = true
            guard await call("PATCH", "sharing", ["sharing": "on", "kind": "mac", "name": reportedName]) == 200 else {
                status = "I couldn't reach my Mac. I'll try again in 15 minutes."
                return
            }
            guard on else { return }
            told = true
        }
        let mark = try? await geocoder.reverseGeocodeLocation(fix).first
        guard on else { return }
        let place = SharedPlace.words(name: mark?.name, street: mark?.thoroughfare, city: mark?.locality)
        var body: [String: Any] = [
            "lat": fix.coordinate.latitude, "lon": fix.coordinate.longitude,
            // Asked for just now: a position the Mac already held is where it is now.
            "at": Date().ISO8601Format(.iso8601(timeZone: .gmt, includingFractionalSeconds: true)),
        ]
        if fix.horizontalAccuracy >= 0 { body["accuracy_m"] = fix.horizontalAccuracy }
        if let place { body["place"] = place }
        let code = await call("POST", "fix", body)
        guard on else { return }
        switch code {
        case 200:
            status = "Sharing: \(place ?? "this Mac's position"), \(Date().formatted(date: .omitted, time: .shortened))."
        case 409: // the backend doesn't have it as on: say so again next time
            told = false
            status = "My Mac has this one's sharing off. I'll turn it on again in 15 minutes."
        default:
            status = "I couldn't reach my Mac. I'll try again in 15 minutes."
        }
    }

    private func tellOff() async {
        // Off must arrive: keep trying until it does, or the switch goes on again.
        while !on, !told {
            let code = await call("PATCH", "sharing", ["sharing": "off", "kind": "mac", "name": reportedName])
            if code == 200 {
                if !on {
                    told = true
                    mayBeHeld = false
                    status = ""
                }
                return
            }
            if !on { status = "Off here. I haven't reached my Mac to say so yet." }
            try? await Task.sleep(for: .seconds(30))
        }
    }

    private var reportedName: String { name().flatMap { $0.isEmpty ? nil : $0 } ?? PresenceReporter.defaultName }

    private func call(_ method: String, _ what: String, _ body: [String: Any]) async -> Int {
        guard let t = await token() else { return 0 }
        var r = URLRequest(url: Settings.url("/api/devices/\(PresenceReporter.deviceID)/\(what)"))
        r.httpMethod = method
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        r.setValue("\(Settings.cookieName)=\(t)", forHTTPHeaderField: "Cookie")
        r.nameThisMac()
        r.httpBody = try? JSONSerialization.data(withJSONObject: body)
        let response = try? await URLSession.shared.data(for: r).1
        return (response as? HTTPURLResponse)?.statusCode ?? 0
    }
}

extension URLRequest {
    /// Which Mac this comes from, so Edward knows where a message was written.
    @MainActor mutating func nameThisMac() {
        setValue(PresenceReporter.deviceID, forHTTPHeaderField: "X-Edward-Device")
    }
}
