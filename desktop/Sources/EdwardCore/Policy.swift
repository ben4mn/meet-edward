import Foundation

/// What the system says about the owner right now.
public struct SystemState: Equatable, Sendable {
    /// INFocusStatusCenter: true in a Focus, false out of one, nil when unknown (no grant).
    public var focus: Bool?
    public var fullScreenApp: Bool
    public var screenSharing: Bool
    public var locked: Bool
    public var asleep: Bool
    /// The menu-bar item's "Hide Edward for an hour".
    public var hiddenUntil: Date?
    /// The menu-bar item's "Quiet for an hour".
    public var quietUntil: Date?
    public var reduceMotion: Bool

    public init(focus: Bool? = nil, fullScreenApp: Bool = false, screenSharing: Bool = false, locked: Bool = false,
                asleep: Bool = false, hiddenUntil: Date? = nil, quietUntil: Date? = nil, reduceMotion: Bool = false) {
        self.focus = focus
        self.fullScreenApp = fullScreenApp
        self.screenSharing = screenSharing
        self.locked = locked
        self.asleep = asleep
        self.hiddenUntil = hiddenUntil
        self.quietUntil = quietUntil
        self.reduceMotion = reduceMotion
    }
}

public struct BodyDecision: Equatable, Sendable {
    /// His panel is on screen.
    public var visible: Bool
    /// He may walk around on his own (moods move him) and take commands to walk.
    public var mayMove: Bool
    /// He may show a speech bubble.
    public var maySpeak: Bool
    /// The app may post a notification (the system still applies Focus to it).
    public var mayNotify: Bool
    /// Only poses and ≤ 120 ms fades: no walking animation, no loops.
    public var reducedMotion: Bool
    /// Anything runs at all (sleep and lock pause everything).
    public var running: Bool
}

/// Respect the system: hide during full-screen apps, screen
/// sharing and presentations; go quiet in a Focus; pause on sleep and lock;
/// reduced motion gets the reduced pose set. Notifications go through
/// UNUserNotificationCenter, so Focus filters them there — except while the owner
/// shares their screen, when the app posts nothing.
public enum FocusPolicy {
    public static func decide(_ s: SystemState, now: Date = Date()) -> BodyDecision {
        let paused = s.locked || s.asleep
        let hidden = s.hiddenUntil.map { $0 > now } ?? false
        let quiet = (s.focus == true) || (s.quietUntil.map { $0 > now } ?? false)
        let covered = s.fullScreenApp || s.screenSharing
        let visible = !paused && !hidden && !covered
        return BodyDecision(
            visible: visible,
            mayMove: visible && !quiet,
            maySpeak: visible && !quiet,
            mayNotify: !paused && !s.screenSharing,
            reducedMotion: s.reduceMotion,
            running: !paused
        )
    }
}

/// Where he goes on his own. He moves because something is true, never on a
/// scripted stroll, and only when there's a need: waiting on the owner brings him to the middle of the Dock; thinking and working happen at home
/// (Explore also takes him to the window the owner is in). Sitting is for long
/// states (resting, sleepy, offline).
public enum Placement {
    public enum Target: Equatable, Sendable { case home, dockCenter, frontWindow }

    public static func target(for mood: String) -> Target {
        switch mood {
        case "attention": return .dockCenter
        default: return .home
        }
    }

    /// The owner back at this Mac after a while away gets a wave.
    public static func welcomesBack(awayFor seconds: TimeInterval) -> Bool { seconds >= 300 }

    /// He walks; he only runs when it's really far.
    public static func gait(distance: CGFloat) -> String { abs(distance) > 900 ? "run" : "walk" }

    /// The locomotion he holds once he has arrived.
    public static func restingLocomotion(for mood: String, onWindow: Bool) -> String {
        switch mood {
        case "sleepy", "resting", "offline": return "sit"
        case "think", "work": return onWindow ? "sit" : "idle"
        default: return "idle"
        }
    }
}

/// One on-screen window as the sharing check sees it. `name` is nil for other
/// apps' windows unless the app has Screen Recording (it doesn't ask for it).
public struct ShareWindow: Equatable, Sendable {
    public var owner: String
    public var name: String?
    public var onScreen: Bool
    public var width: Double
    public var height: Double
    public init(owner: String, name: String?, onScreen: Bool, width: Double, height: Double) {
        self.owner = owner
        self.name = name
        self.onScreen = onScreen
        self.width = width
        self.height = height
    }
}

/// Is the owner sharing their screen, and through which app? A call is not a
/// share: Zoom's CptHost process runs during ordinary calls, so
/// only its windows on screen (the share toolbar, the green border) count.
public enum ScreenShare {
    static let titleMarkers = ["is sharing your screen", "You are screen sharing", "zoom share toolbar window",
                               "You're presenting", "is presenting"]

    public static func detect(running: [String], windows: [ShareWindow]) -> String? {
        let shown = windows.filter { $0.onScreen && $0.width > 0 && $0.height > 0 }
        if running.contains("CptHost"), shown.contains(where: { $0.owner == "CptHost" }) { return "Zoom" }
        for w in shown {
            guard let name = w.name else { continue }
            if titleMarkers.contains(where: { name.localizedCaseInsensitiveContains($0) }) { return w.owner }
        }
        return nil
    }
}
