import Foundation

/// What Edward is doing, from GET /api/mind/now (the same answer the PWA's
/// live Edward reads). Every mood comes from a real signal: the Mac app
/// never guesses, and before the first answer it claims nothing.
public struct Presence: Equatable, Sendable {
    public var mood: String
    public var line: String
    public var handsDown: Bool
    public var known: Bool
    /// The shape he has on, as JSON; nil: himself.
    public var wearing: String?
    /// The face he put on himself, as JSON; nil: it follows what he does.
    public var face: String?

    public init(mood: String, line: String, handsDown: Bool, known: Bool, wearing: String? = nil, face: String? = nil) {
        self.mood = mood
        self.line = line
        self.handsDown = handsDown
        self.known = known
        self.wearing = wearing
        self.face = face
    }

    public static let unknown = Presence(mood: "idle", line: "", handsDown: false, known: false)
    public static let offline = Presence(mood: "offline", line: "Offline", handsDown: false, known: true)
}

/// The parts of /api/mind/now the body needs.
public struct MindNow: Decodable, Equatable, Sendable {
    public struct Waking: Decodable, Equatable, Sendable { public var reason: String? }
    public struct Quota: Decodable, Equatable, Sendable { public var exhausted: Bool? }
    public struct Hands: Decodable, Equatable, Sendable { public var connected: Bool? }
    public var waking: Waking?
    public var approvals_waiting: Int?
    public var unread_thoughts: Int?
    public var quota: Quota?
    public var hands: Hands?
    public var wearing: Wearing?
    public var moving: Moving?

    public init(waking: Waking? = nil, approvals_waiting: Int? = nil, unread_thoughts: Int? = nil,
                quota: Quota? = nil, hands: Hands? = nil, wearing: Wearing? = nil, moving: Moving? = nil) {
        self.waking = waking
        self.approvals_waiting = approvals_waiting
        self.unread_thoughts = unread_thoughts
        self.quota = quota
        self.hands = hands
        self.wearing = wearing
        self.moving = moving
    }
}

/// The presence reducer: mind/now (or its absence) plus the hour → his mood.
/// One priority, as lib/edwardMood.ts deriveMood for the signals the Mac
/// has: offline > think (a wake running) > attention (an approval or an
/// unread thought) > resting (the day's spend is out) > sleepy (23:00–06:00)
/// > idle. He reads offline only after two failed reads in a row.
public enum PresenceReducer {
    /// lib/edwardMood.ts REASON_PHRASES: raw wake reasons never show.
    public static let reasonPhrases: [String: String] = [
        "messages": "reading your messages", "mention": "answering a mention", "morning": "morning wake",
        "evening": "evening wake", "reflect": "reflecting on the week", "reflect_lite": "thinking over the day",
        "nightly": "thinking over the day", "speak": "looking into something I noticed",
        "self": "following up on something", "surfaces": "tidying my screens", "free": "free time",
        "research": "researching", "prep": "preparing for a meeting", "manual": "you woke me",
    ]

    /// "· Chrome link down" on a resting or waiting line, as the web says it.
    static func withHands(_ line: String, _ hands: Bool) -> String { hands ? "\(line) · Chrome link down" : line }

    public static func reduce(_ now: MindNow?, failures: Int, hour: Int) -> Presence {
        if failures >= 2 { return .offline }
        guard let now else { return .unknown }
        var p = mood(now, hour: hour)
        p.wearing = now.wearing?.shape
        p.face = now.moving?.face
        return p
    }

    private static func mood(_ now: MindNow, hour: Int) -> Presence {
        let hands = now.hands?.connected == false
        if let waking = now.waking {
            let why = waking.reason.flatMap { reasonPhrases[$0] }
            return Presence(mood: "think", line: why.map { "Thinking · \($0)" } ?? "Thinking", handsDown: hands, known: true)
        }
        let approvals = now.approvals_waiting ?? 0
        if approvals > 0 {
            let line = approvals == 1 ? "Waiting on your approval" : "Waiting on your approval · \(approvals)"
            return Presence(mood: "attention", line: withHands(line, hands), handsDown: hands, known: true)
        }
        let unread = now.unread_thoughts ?? 0
        if unread > 0 {
            let n = unread == 1 ? "1 new thought" : "\(unread) new thoughts"
            return Presence(mood: "attention", line: withHands("Wants you · \(n)", hands), handsDown: hands, known: true)
        }
        if now.quota?.exhausted == true {
            return Presence(mood: "resting", line: withHands("Resting", hands), handsDown: hands, known: true)
        }
        let mood = hour >= 23 || hour < 6 ? "sleepy" : "idle"
        return Presence(mood: mood, line: withHands("Resting", hands), handsDown: hands, known: true)
    }
}
