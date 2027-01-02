import Foundation

/// A bit of delight: a trick or a joke.
/// Tricks are timed beats of his body (plus "spin", which turns him right round, and
/// "lap", a quick walk out and back); jokes are a setup and a punchline.
public struct Delight: Sendable, Identifiable {
    public struct Move: Sendable {
        public let beat: String
        public let at: TimeInterval
        public init(_ beat: String, _ at: TimeInterval) {
            self.beat = beat
            self.at = at
        }
    }

    public enum Kind: Sendable {
        case trick([Move], line: String?)
        case joke(setup: String, punchline: String)
    }

    public let id: String
    public let kind: Kind
}

/// A shuffle bag: everything once before anything repeats.
public struct Delights: Sendable {
    public static let all: [Delight] = [
        Delight(id: "dance", kind: .trick([.init("wiggle", 0), .init("joyhop", 0.7), .init("tilt", 1.4), .init("wiggle", 2.0),
                                          .init("joyhop", 2.6), .init("wave", 3.4)], line: "Ta-da!")),
        Delight(id: "juggle", kind: .trick([.init("tap", 0), .init("flick", 0.4), .init("tap", 0.8), .init("flick", 1.2),
                                           .init("tap", 1.6), .init("acted", 2.2)], line: "Juggling. The balls are invisible. Very advanced.")),
        Delight(id: "magic", kind: .trick([.init("perk", 0), .init("flick", 0.6), .init("wiggle", 1.2), .init("acted", 2.0)],
                                          line: "Pick a card… was it the seven of hearts? I'll keep practising.")),
        Delight(id: "nap", kind: .trick([.init("yawn", 0), .init("nodoff", 1.2), .init("wince", 3.0), .init("perk", 3.6)],
                                        line: "I'm up! I'm up.")),
        Delight(id: "bow", kind: .trick([.init("stretch", 0), .init("nod", 1.0), .init("acted", 1.6)],
                                        line: "Thank you, thank you. I'm here all week.")),
        Delight(id: "spin", kind: .trick([.init("spin", 0), .init("spin", 0.25), .init("spin", 0.5), .init("spin", 0.75),
                                         .init("joyhop", 1.1)], line: "Whee.")),
        Delight(id: "lap", kind: .trick([.init("lap", 0), .init("wave", 2.6)], line: "A quick lap for the fans.")),
        Delight(id: "recharge", kind: .joke(setup: "Why did the robot go on holiday?", punchline: "It needed to recharge.")),
        Delight(id: "cloud", kind: .joke(setup: "I tried to write a joke about the cloud.", punchline: "It's still uploading.")),
        Delight(id: "calendar", kind: .joke(setup: "I told your calendar a joke.", punchline: "Its days are numbered.")),
        Delight(id: "steel", kind: .joke(setup: "Why are robots never scared?", punchline: "Nerves of steel.")),
        Delight(id: "udp", kind: .joke(setup: "I'd tell you a joke about UDP…", punchline: "…but you might not get it.")),
        Delight(id: "dock", kind: .joke(setup: "Why did the Mac cross the road?", punchline: "To get to the other Dock.")),
        Delight(id: "chips", kind: .joke(setup: "What's a robot's favourite snack?", punchline: "Microchips.")),
        Delight(id: "gravity", kind: .joke(setup: "I'm reading a book about anti-gravity.", punchline: "I can't put it down.")),
        Delight(id: "binary", kind: .joke(setup: "There are 10 kinds of people in the world.", punchline: "Those who understand binary, and those who don't.")),
        Delight(id: "antenna", kind: .joke(setup: "Why do I never get lost?", punchline: "I always follow my antenna.")),
    ]

    private var left: [Delight] = []
    private var last: String?

    public init() {}

    /// The next delight; `rand` in 0…1 picks among those not shown yet this round.
    public mutating func next(rand: Double) -> Delight {
        if left.isEmpty { left = Self.all.filter { $0.id != last } }
        let i = min(left.count - 1, max(0, Int(rand * Double(left.count))))
        let d = left.remove(at: i)
        if left.isEmpty, let l = last, let back = Self.all.first(where: { $0.id == l }), back.id != d.id { left = [back] }
        last = d.id
        return d
    }
}

/// The little chat beside him: pure rules for the app's MiniChat.
public enum QuickChat {
    /// The conversation a notification's link points at ("/chat?c=<id>").
    public static func conversationID(fromURL url: String) -> String? {
        guard let comps = URLComponents(string: url), comps.path.hasSuffix("/chat") else { return nil }
        return comps.queryItems?.first(where: { $0.name == "c" })?.value.flatMap { $0.isEmpty ? nil : $0 }
    }

    /// The owner's first reply to a note carries the note, so a fresh conversation knows what it answers.
    public static func firstMessage(_ text: String, replyingTo note: String?) -> String {
        guard let note, !note.isEmpty else { return text }
        return "(Replying to your note: \"\(note)\")\n\n\(text)"
    }

    /// What he's doing, from the tool he started.
    public static func status(forTool name: String) -> String {
        switch name {
        case "web_search": return "Searching the web…"
        case "web_fetch", "browser", "chrome": return "Reading a page…"
        case "messages": return "Reading messages…"
        case "send_message": return "Sending a message…"
        case "memory": return "Checking what I remember…"
        case "schedule": return "Checking the schedule…"
        case "look": return "Taking a look…"
        case "tell_owner": return "Leaving you a note…"
        case "screen": return "Updating the screens…"
        case "plan": return "Making a plan…"
        default: return "Working on it…"
        }
    }

    /// Reopening within half an hour carries on the same conversation.
    public static func continues(lastActivity: Date?, now: Date = Date()) -> Bool {
        guard let lastActivity else { return false }
        return now.timeIntervalSince(lastActivity) < 1800
    }
}
