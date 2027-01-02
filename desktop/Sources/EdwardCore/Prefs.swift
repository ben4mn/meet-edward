import CoreGraphics
import Foundation

/// How the owner wants Edward on their screen (the app's Settings window; stored in
/// UserDefaults). Every field has a default, so a fresh install behaves
/// calmly.
public struct BodyPrefs: Codable, Equatable, Sendable {
    /// Where he lives when nothing is going on.
    /// `nearLeft` (the default): the floor near the bottom-left
    /// corner, in from it rather than in it.
    /// `placed`: where the owner last dropped him (`perch`); a drag sets it.
    public enum Home: String, Codable, CaseIterable, Sendable { case nearLeft, dockRight, dockCenter, dockLeft, screenRight, screenLeft, placed }
    /// How much he moves on his own.
    ///  - stayHome: never walks on his own (commands still move him, then he goes back)
    ///  - moods: walks when his mood says so (a wake → the front window; waiting on the owner → the middle of the Dock)
    ///  - explore: also wanders to a window ledge or along the Dock every few minutes while idle
    public enum Movement: String, Codable, CaseIterable, Sendable { case stayHome, moods, explore }

    public var showBody = true
    public var home: Home = .nearLeft
    /// The display he lives on, by its localized name; nil = the one with the Dock / the main one.
    public var display: String? = nil
    /// The same display by its UUID, when the owner dropped him there (two monitors can share a name).
    public var displayID: String? = nil
    /// Where the owner put him (home = `placed`).
    public var perch: Perch? = nil
    /// His size, 0.6 … 1.6 (1 ≈ 90 pt tall; 1.4 by default).
    public var size: Double = 1.4
    public var movement: Movement = .moods
    /// How much of his display he uses on his own, around his home
    /// (0.3 by default; `Roam`, `roamChoices`).
    public var roam: Double = Roam.defaultFraction
    public var standOnWindows = true
    public var idleLife = true
    public var speechBubbles = true
    /// Pushes Edward sends the owner are spoken in a bubble while he is on screen (else a notification).
    public var noticesAsBubbles = true
    public var hideInFullScreen = true
    public var quietInFocus = true
    public var easterEggs = true
    /// What one click on him does: he offers (talk, chat, hide, settings), or goes straight to one.
    /// A click must not start listening by itself.
    public enum Click: String, Codable, CaseIterable, Sendable {
        case choices, talk, chat
        public var poke: Poke {
            switch self {
            case .choices: return .choices
            case .talk: return .talk
            case .chat: return .openChat
            }
        }
    }
    public var click: Click = .choices
    /// No bubbles, and notifications arrive without a sound (the menu's Mute).
    public var muted = false
    /// Stay on screen even when it looks like full screen or screen sharing
    /// (the guesses can be wrong: the menu's "Show Edward" when he is hidden).
    public var showAnyway = false
    /// Open Edward for Mac when the owner logs in (`SMAppService.mainApp`; on by default).
    public var openAtLogin = true

    /// What Edward calls this Mac ("Work MacBook Pro"); nil = its own name, or its kind.
    public var deviceName: String? = nil
    /// Edward may know where this Mac is (this Mac's own choice; off until the owner says).
    public var shareLocation = false
    /// The stored shape: 2 since the bigger default (a blob without it was saved
    /// at the old 1.0 default), 3 since home moved near the left corner.
    public var rev = 3

    private enum OldKeys: String, CodingKey { case clickToTalk }

    public init() {}

    public static let sizeRange = 0.6...1.6

    /// A stored blob with fields this version doesn't know (or lacks) still decodes.
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let d = BodyPrefs()
        showBody = (try? c.decode(Bool.self, forKey: .showBody)) ?? d.showBody
        home = (try? c.decode(Home.self, forKey: .home)) ?? d.home
        let storedRev = (try? c.decode(Int.self, forKey: .rev)) ?? 1
        if storedRev < 3 && home == .dockRight { home = d.home } // the old default moves with the new one
        display = (try? c.decodeIfPresent(String.self, forKey: .display)) ?? d.display
        displayID = (try? c.decodeIfPresent(String.self, forKey: .displayID)) ?? nil
        perch = (try? c.decodeIfPresent(Perch.self, forKey: .perch)) ?? nil
        if home == .placed && perch == nil { home = d.home }
        rev = (try? c.decode(Int.self, forKey: .rev)) ?? 1
        var stored = (try? c.decode(Double.self, forKey: .size)) ?? d.size
        if rev < 2 && stored == 1.0 { stored = d.size } // the old default grows with the new one
        size = min(max(stored, Self.sizeRange.lowerBound), Self.sizeRange.upperBound)
        rev = 3
        movement = (try? c.decode(Movement.self, forKey: .movement)) ?? d.movement
        let r = (try? c.decode(Double.self, forKey: .roam)) ?? d.roam
        roam = r.isFinite ? min(max(r, Roam.fractionRange.lowerBound), Roam.fractionRange.upperBound) : d.roam
        standOnWindows = (try? c.decode(Bool.self, forKey: .standOnWindows)) ?? d.standOnWindows
        idleLife = (try? c.decode(Bool.self, forKey: .idleLife)) ?? d.idleLife
        speechBubbles = (try? c.decode(Bool.self, forKey: .speechBubbles)) ?? d.speechBubbles
        noticesAsBubbles = (try? c.decode(Bool.self, forKey: .noticesAsBubbles)) ?? d.noticesAsBubbles
        hideInFullScreen = (try? c.decode(Bool.self, forKey: .hideInFullScreen)) ?? d.hideInFullScreen
        quietInFocus = (try? c.decode(Bool.self, forKey: .quietInFocus)) ?? d.quietInFocus
        easterEggs = (try? c.decode(Bool.self, forKey: .easterEggs)) ?? d.easterEggs
        // This was once a switch, "Click him to talk"; the owner turning it off meant the chat.
        let old = try? decoder.container(keyedBy: OldKeys.self).decode(Bool.self, forKey: .clickToTalk)
        click = (try? c.decode(Click.self, forKey: .click)) ?? (old == false ? .chat : d.click)
        muted = (try? c.decode(Bool.self, forKey: .muted)) ?? d.muted
        deviceName = (try? c.decodeIfPresent(String.self, forKey: .deviceName)) ?? nil
        shareLocation = (try? c.decode(Bool.self, forKey: .shareLocation)) ?? d.shareLocation
        showAnyway = (try? c.decode(Bool.self, forKey: .showAnyway)) ?? d.showAnyway
        openAtLogin = (try? c.decode(Bool.self, forKey: .openAtLogin)) ?? d.openAtLogin
    }

    /// Where home is, on the Dock shelf when there is one, else the screen's floor.
    /// `band` is where an auto-hidden Dock's icons are: a Dock home then waits
    /// on the floor beneath that end, so he rides it up when it shows.
    /// `visible` is his display's, for a home the owner dropped him at; `inset`, half his body.
    public func homeSpot(dock: Surface?, floor: Surface, band: ClosedRange<CGFloat>? = nil,
                         visible: CGRect? = nil, inset: CGFloat = Roam.margin) -> Spot {
        let margin: CGFloat = 30
        if home == .placed, let perch {
            let x = perch.x(on: visible ?? CGRect(x: floor.minX, y: floor.y, width: floor.width, height: 1), inset: inset)
            if let d = dock, x >= d.minX + margin, x <= d.maxX - margin { return Spot(surface: d, x: x) }
            return Spot(surface: floor, x: x)
        }
        switch home {
        case .nearLeft, .placed: return Spot(surface: floor, x: floor.minX + 200)
        case .dockRight: if let d = dock { return Spot(surface: d, x: d.maxX - margin) }
        case .dockLeft: if let d = dock { return Spot(surface: d, x: d.minX + margin) }
        case .dockCenter: if let d = dock { return Spot(surface: d, x: (d.minX + d.maxX) / 2) }
        case .screenLeft: return Spot(surface: floor, x: floor.minX + 80)
        case .screenRight: return Spot(surface: floor, x: floor.maxX - 80)
        }
        if let band {
            switch home {
            case .dockRight: return Spot(surface: floor, x: band.upperBound - margin)
            case .dockLeft: return Spot(surface: floor, x: band.lowerBound + margin)
            case .dockCenter: return Spot(surface: floor, x: (band.lowerBound + band.upperBound) / 2)
            default: break
            }
        }
        // No Dock shelf (auto-hidden, or on the side): the same side of the floor.
        switch home {
        case .dockLeft: return Spot(surface: floor, x: floor.minX + 80)
        case .dockCenter: return Spot(surface: floor, x: (floor.minX + floor.maxX) / 2)
        default: return Spot(surface: floor, x: floor.maxX - 80)
        }
    }
}

extension Placement {
    /// Where a mood takes him, as the owner's movement setting allows.
    public static func target(for mood: String, prefs: BodyPrefs) -> Target {
        guard prefs.movement != .stayHome else { return .home }
        var t = target(for: mood)
        // The owner put him there: what he feels shows in place, and going anywhere is
        // his own choice (the screen tool's walk_to), never a mood's.
        if prefs.home == .placed, t == .dockCenter { return .home }
        if prefs.movement == .explore, ["think", "work"].contains(mood) { t = .frontWindow }
        if t == .frontWindow && !prefs.standOnWindows { return .home }
        return t
    }

    /// Seconds until he wanders while idle (explore only), else nil.
    public static func wanderDelay(prefs: BodyPrefs, rand: Double) -> TimeInterval? {
        prefs.movement == .explore ? 120 + rand * 240 : nil
    }
}

extension FocusPolicy {
    /// The system's state as the owner's settings read it.
    public static func decide(_ s: SystemState, prefs: BodyPrefs, now: Date = Date()) -> BodyDecision {
        var state = s
        if !prefs.hideInFullScreen || prefs.showAnyway { state.fullScreenApp = false }
        if prefs.showAnyway { state.screenSharing = false }
        if !prefs.quietInFocus { state.focus = false }
        var d = decide(state, now: now)
        if !prefs.showBody { d.visible = false; d.mayMove = false; d.maySpeak = false }
        if !prefs.speechBubbles || prefs.muted { d.maySpeak = false }
        return d
    }

    /// Why he isn't on screen, in words for the menu; nil when he is.
    public static func hiddenReason(_ s: SystemState, prefs: BodyPrefs, now: Date = Date()) -> String? {
        if decide(s, prefs: prefs, now: now).visible { return nil }
        if !prefs.showBody { return "Show Edward is off" }
        if s.locked || s.asleep { return "the Mac is locked or asleep" }
        if s.hiddenUntil.map({ $0 > now }) ?? false { return "you hid me for an hour" }
        if s.screenSharing { return "your screen looks shared" }
        if s.fullScreenApp { return "a full-screen app is in front" }
        return "something on the Mac"
    }
}
