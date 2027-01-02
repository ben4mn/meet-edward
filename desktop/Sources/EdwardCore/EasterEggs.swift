import Foundation

/// What a click on Edward does. What one click means is the host's
/// (the Mac's `BodyPrefs.Click`; the chat unless it says); the rest are easter eggs.
public enum Poke: Equatable, Sendable {
    case openChat
    /// one click: he offers what he can do, and nothing listens until the owner picks it
    case choices
    /// one click with "When you click him" on Talk: live voice
    case talk
    /// two quick clicks: a happy hop
    case giggle
    /// three or four: he asks whether you want something or a bit of delight
    case ask
    /// a line, in his voice
    case line(String)
    /// five within two seconds: he gets dizzy
    case dizzy
    /// a click on his antenna: the light blinks and it boings
    case boop
    /// ⌥-click: he waves
    case wave
    /// press and hold: a big stretch
    case stretch
}

/// The click reducer. `click` answers at once when it can (antenna, ⌥,
/// the fifth click); otherwise the app calls `settle` once clicks stop
/// (`settleAfter`), and the count decides.
public struct EasterEggs: Sendable {
    public static let settleAfter: TimeInterval = 0.32
    public static let dizzyWindow: TimeInterval = 2.0
    public static let holdFor: TimeInterval = 0.8

    public static let lines = [
        "That tickles.",
        "I'm working, I promise.",
        "Boop received.",
        "Careful. I bruise easily. I don't, actually.",
        "You rang?",
        "Still here.",
    ]

    private var clicks: [TimeInterval] = []

    public init() {}

    public var pending: Bool { !clicks.isEmpty }

    /// `one`: what a single click means here.
    public mutating func click(at t: TimeInterval, onAntenna: Bool = false, option: Bool = false, enabled: Bool = true,
                               one: Poke = .openChat) -> Poke? {
        guard enabled else {
            clicks.removeAll()
            return one
        }
        if option { clicks.removeAll(); return .wave }
        if onAntenna { clicks.removeAll(); return .boop }
        if let last = clicks.last, t - last > Self.settleAfter * 1.5 { clicks.removeAll() }
        clicks.append(t)
        clicks.removeAll { t - $0 > Self.dizzyWindow }
        if clicks.count >= 5 { clicks.removeAll(); return .dizzy }
        return nil
    }

    /// Clicks have stopped: what the count meant.
    public mutating func settle(at t: TimeInterval, one: Poke = .openChat) -> Poke? {
        guard let last = clicks.last, t - last >= Self.settleAfter else { return nil }
        let n = clicks.count
        clicks.removeAll()
        switch n {
        case 0: return nil
        case 1: return one
        case 2: return .giggle
        default: return .ask
        }
    }

    public func hold(duration: TimeInterval) -> Poke? {
        duration >= Self.holdFor ? .stretch : nil
    }
}
