import Foundation

/// This Mac's own settings, as rows of the settings page , so
/// there is one settings view. The page in the main window draws them beside
/// Edward's own switches and hands changes back
/// (`SettingsBridge`); the shape is the page's `BoardRow`
/// (frontend/components/settings/settingsBoard.ts, lib/macSettings.ts).
public struct MacRow: Encodable, Equatable, Sendable {
    public struct Option: Encodable, Equatable, Sendable {
        public var value: String
        public var label: String
        public var detail = ""
    }

    public enum Kind: String, Encodable, Sendable { case toggle, choice, action }

    /// Which section of the page it stands in: "mac", "location" or "device".
    public var section: String
    public var id: String
    public var title: String
    public var detail: String
    public var kind: Kind
    public var value: String?
    /// A toggle's state; an action that can't be pressed now is false.
    public var on: Bool?
    public var shown: String
    public var options: [Option] = []
    public var customHint: String?
    public var `default`: String?
    public var defaultShown: String?
    public var changed = false
    /// Behind "more" in its section.
    public var more = false
    public var words = ""
    /// A slider, its options in order: what each end means.
    public var ends: [String]?
    /// Done by holding a button: the words on it, off and on.
    public var hold: [String]?

    enum CodingKeys: String, CodingKey {
        case section, id, title, detail, kind, value, on, shown, options, `default`, changed, more, words, ends, hold
        case customHint = "custom_hint", defaultShown = "default_shown"
    }
}

public enum MacSettings {
    /// What the rows say beyond the owner's choices.
    public struct Facts: Sendable {
        public var displays: [String]
        /// What this Mac is called when the owner hasn't named it.
        public var ownName: String
        /// The location's last word; empty when there is none.
        public var place: String
        public var version: String
        public var versionLine: String
        /// The version button: "Update to 2.1.0", "Check again"; pressable or not.
        public var versionButton: String
        public var versionBusy: Bool
        public var loginBlocked: Bool

        public init(displays: [String] = [], ownName: String = "", place: String = "", version: String = "", versionLine: String = "",
                    versionButton: String = "Check again", versionBusy: Bool = false, loginBlocked: Bool = false) {
            (self.displays, self.ownName, self.place, self.version) = (displays, ownName, place, version)
            (self.versionLine, self.versionButton, self.versionBusy, self.loginBlocked) = (versionLine, versionButton, versionBusy, loginBlocked)
        }
    }

    /// What a change asks of the app beyond the stored choice.
    public enum Outcome: Equatable, Sendable { case changed, sendHome, version, refused }

    // MARK: the rows

    private struct Flag {
        let id, title, detail: String
        let key: WritableKeyPath<BodyPrefs, Bool> & Sendable
        var section = "mac"
        var more = false
        var words = ""
    }

    private static let flags: [Flag] = [
        Flag(id: "mac_show", title: "Show me on the desktop", detail: "I always hide while you share your screen.", key: \.showBody, words: "hide body avatar"),
        Flag(id: "mac_muted", title: "Mute", detail: "No bubbles, and notifications arrive without a sound.", key: \.muted, words: "silent sound quiet"),
        Flag(id: "mac_bubbles", title: "Speech bubbles", detail: "What I say appears beside me.", key: \.speechBubbles, more: true),
        Flag(id: "mac_notices", title: "Notifications in a bubble", detail: "While I'm on screen I tell you myself.", key: \.noticesAsBubbles, more: true),
        Flag(id: "mac_ledges", title: "Stand on windows", detail: "I may climb a window's title bar.", key: \.standOnWindows, more: true),
        Flag(id: "mac_idle", title: "Little idle moments", detail: "A look around now and then.", key: \.idleLife, more: true, words: "animation"),
        Flag(id: "mac_eggs", title: "Easter eggs", detail: "Surprises when you click me.", key: \.easterEggs, more: true),
        Flag(id: "mac_fullscreen", title: "Hide in full screen", detail: "During full-screen apps and presentations.", key: \.hideInFullScreen, more: true),
        Flag(id: "mac_focus", title: "Quiet in a Focus", detail: "I stay still and say nothing while a Focus is on.", key: \.quietInFocus, more: true, words: "do not disturb"),
        Flag(id: "mac_anyway", title: "Stay on screen anyway", detail: "Even when it looks like sharing or full screen.", key: \.showAnyway, more: true),
        Flag(id: "mac_location", title: "Share this Mac's location", detail: "Only where it is now. Off makes me forget it.", key: \.shareLocation, section: "location", words: "where place gps"),
        Flag(id: "mac_login", title: "Open at login", detail: "I come up quietly when you log in.", key: \.openAtLogin, section: "device", words: "start startup launch"),
    ]

    private static func label(_ c: BodyPrefs.Click) -> (String, String) {
        switch c {
        case .choices: return ("I ask what you'd like", "Talk, chat, hide or settings")
        case .talk: return ("Voice opens", "We talk at once")
        case .chat: return ("Quick chat opens", "The little chat beside me")
        }
    }

    private static func label(_ m: BodyPrefs.Movement) -> (String, String) {
        switch m {
        case .stayHome: return ("I stay home", "I only go where you send me")
        case .moods: return ("When something happens", "I walk when I have a reason")
        case .explore: return ("I explore", "A wander now and then")
        }
    }

    private static func label(_ h: BodyPrefs.Home) -> String {
        switch h {
        case .placed: return "Where you put me"
        case .nearLeft: return "Near the bottom left"
        case .dockRight: return "Dock, right end"
        case .dockCenter: return "Dock, middle"
        case .dockLeft: return "Dock, left end"
        case .screenRight: return "Bottom right corner"
        case .screenLeft: return "Bottom left corner"
        }
    }

    private static func size(_ v: Double) -> String { String(format: "%.1f", locale: Locale(identifier: "en_US_POSIX"), v) }
    private static func percent(_ v: Double) -> String { "\(Int((v * 100).rounded()))%" }
    private static let sizes = stride(from: 6, through: 16, by: 1).map { Double($0) / 10 }
    private static func roam(_ v: Double) -> Int {
        BodyPrefs.roamChoices.indices.min { abs(BodyPrefs.roamChoices[$0].value - v) < abs(BodyPrefs.roamChoices[$1].value - v) } ?? 0
    }
    private static let anyDisplay = "The one with the Dock"

    public static func rows(_ p: BodyPrefs, _ facts: Facts) -> [MacRow] {
        let usual = BodyPrefs()
        func choice(_ id: String, _ title: String, _ detail: String, _ options: [MacRow.Option], now: String, usual: String,
                    ends: [String]? = nil, more: Bool = false, words: String = "") -> MacRow {
            let name = { (v: String) in options.first { $0.value == v }?.label ?? v }
            return MacRow(section: "mac", id: id, title: title, detail: detail, kind: .choice, value: now, shown: name(now), options: options,
                          default: usual, defaultShown: name(usual), changed: now != usual, more: more, words: words, ends: ends)
        }
        func flag(_ f: Flag) -> MacRow {
            let on = p[keyPath: f.key], was = usual[keyPath: f.key]
            var detail = f.detail
            if f.id == "mac_location", !facts.place.isEmpty { detail = facts.place }
            if f.id == "mac_login", on, facts.loginBlocked { detail = "It's off in System Settings → General → Login Items. Switch Edward on there." }
            return MacRow(section: f.section, id: f.id, title: f.title, detail: detail, kind: .toggle, value: on ? "on" : "off", on: on,
                          shown: on ? "On" : "Off", default: was ? "on" : "off", defaultShown: was ? "On" : "Off", changed: on != was, more: f.more, words: f.words)
        }
        let own = Dictionary(uniqueKeysWithValues: flags.map { ($0.id, flag($0)) })
        let homes = BodyPrefs.Home.allCases.filter { $0 != .placed || p.perch != nil }
        let shownAt = p.display ?? ""
        let screens = facts.displays + (shownAt.isEmpty || facts.displays.contains(shownAt) ? [] : [shownAt])

        var rows: [MacRow] = [own["mac_show"]!]
        rows.append(choice("mac_click", "When you click me", "What one click does.",
                           BodyPrefs.Click.allCases.map { .init(value: $0.rawValue, label: label($0).0, detail: label($0).1) },
                           now: p.click.rawValue, usual: usual.click.rawValue, words: "tap talk chat bubble"))
        rows.append(choice("mac_size", "Size", "How big I am on your screen.",
                           sizes.map { .init(value: size($0), label: percent($0)) },
                           now: size(p.size), usual: size(usual.size), ends: ["Small", "Big"], words: "bigger smaller"))
        rows.append(choice("mac_moves", "Movement", "How much I move on my own.",
                           BodyPrefs.Movement.allCases.map { .init(value: $0.rawValue, label: label($0).0, detail: label($0).1) },
                           now: p.movement.rawValue, usual: usual.movement.rawValue, words: "walk wander animation still"))
        rows.append(choice("mac_roam", "Range", "How far from home I go.",
                           BodyPrefs.roamChoices.enumerated().map { .init(value: String($0.offset), label: $0.element.title) },
                           now: String(roam(p.roam)), usual: String(roam(usual.roam)), more: true, words: "roam area wander"))
        rows.append(choice("mac_home", "Home spot", "Drag me anywhere and that becomes my home.",
                           homes.map { .init(value: $0.rawValue, label: label($0)) },
                           now: p.home.rawValue, usual: usual.home.rawValue, words: "position place corner dock"))
        if screens.count > 1 {
            rows.append(choice("mac_display", "Display", "Which screen I live on.",
                               [.init(value: "", label: anyDisplay)] + screens.map { .init(value: $0, label: $0) },
                               now: shownAt, usual: "", words: "monitor screen"))
        }
        rows.append(MacRow(section: "mac", id: "mac_send_home", title: "Send me home", detail: "If I've wandered off.", kind: .action, shown: "Go home"))
        rows.append(own["mac_muted"]!)
        rows += flags.filter { $0.section == "mac" && $0.more }.map { own[$0.id]! }
        rows.append(MacRow(section: "mac", id: "mac_restore", title: "Restore the defaults", detail: "How I look, move and speak on this Mac.", kind: .action,
                           shown: "", more: true, words: "reset", hold: ["Hold to restore", "Hold to restore"]))
        rows.append(own["mac_location"]!)
        rows.append(MacRow(section: "device", id: "mac_version", title: "Version \(facts.version)", detail: facts.versionLine, kind: .action,
                           on: !facts.versionBusy, shown: facts.versionButton, words: "update upgrade new"))
        var name = MacRow(section: "device", id: "mac_name", title: "This Mac's name", detail: "So I know where you're working.", kind: .choice,
                          value: p.deviceName ?? "", shown: p.deviceName ?? facts.ownName, customHint: "Work MacBook Pro", words: "device computer rename")
        (name.default, name.defaultShown, name.changed) = ("", facts.ownName, p.deviceName != nil)
        rows.append(name)
        rows.append(own["mac_login"]!)
        return rows
    }

    // MARK: a change

    /// `value`: a switch's true or false, a choice's value, nil for the usual.
    public static func change(_ id: String, to value: Any?, in p: inout BodyPrefs) -> Outcome {
        let usual = BodyPrefs()
        if let f = flags.first(where: { $0.id == id }) {
            switch value {
            case let on as Bool: p[keyPath: f.key] = on
            case let s as String where ["on", "off"].contains(s): p[keyPath: f.key] = s == "on"
            case nil: p[keyPath: f.key] = usual[keyPath: f.key]
            default: return .refused
            }
            return .changed
        }
        let word = value as? String
        guard value == nil || word != nil || ["mac_send_home", "mac_restore", "mac_version"].contains(id) else { return .refused }
        switch id {
        case "mac_send_home": return .sendHome
        case "mac_version": return .version
        case "mac_restore":
            // This Mac's name, its place and its login item are not how he looks.
            var fresh = usual
            (fresh.deviceName, fresh.shareLocation, fresh.openAtLogin) = (p.deviceName, p.shareLocation, p.openAtLogin)
            p = fresh
        case "mac_click":
            guard let c = word.map(BodyPrefs.Click.init(rawValue:)) ?? usual.click else { return .refused }
            p.click = c
        case "mac_moves":
            guard let m = word.map(BodyPrefs.Movement.init(rawValue:)) ?? usual.movement else { return .refused }
            p.movement = m
        case "mac_home":
            guard let h = word.map(BodyPrefs.Home.init(rawValue:)) ?? usual.home, h != .placed || p.perch != nil else { return .refused }
            p.home = h
        case "mac_size":
            guard let v = word.map({ Double($0) }) ?? usual.size, BodyPrefs.sizeRange.contains(v) else { return .refused }
            p.size = v
        case "mac_roam":
            guard let i = word.map({ Int($0) }) ?? roam(usual.roam), BodyPrefs.roamChoices.indices.contains(i) else { return .refused }
            p.roam = BodyPrefs.roamChoices[i].value
        case "mac_display":
            p.displayID = nil
            p.display = (word ?? "").isEmpty ? nil : word
        case "mac_name":
            let name = (word ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            p.deviceName = name.isEmpty ? nil : String(name.prefix(60))
        default: return .refused
        }
        return .changed
    }

    /// The message handler answers only the main frame of Edward's own page.
    public static func mayAsk(scheme: String, host: String, port: Int, mainFrame: Bool, base: URL) -> Bool {
        let usual = ["https": 443, "http": 80]
        let theirs = port == 0 ? usual[scheme] : port
        return mainFrame && scheme == base.scheme && host == base.host && theirs == (base.port ?? usual[base.scheme ?? ""])
    }
}
