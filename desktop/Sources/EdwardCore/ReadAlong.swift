import Foundation

/// Reading along as he thinks, on the Mac. The pure part: what
/// `GET /api/screen/live` (the `/screen` lane) and
/// `GET /api/mind/wake/{turn}` say, folded into what the panel draws.
///
/// The panel can stay open all day, so a wake that ends keeps its words, a
/// new one starts under them, and only the oldest wake drops off the top.

/// `GET /api/screen/live`, the parts read here.
public struct ThinkingNow: Decodable, Equatable, Sendable {
    public struct Line: Decodable, Equatable, Sendable {
        public var text: String
        public var at: String?
        public init(text: String, at: String?) { self.text = text; self.at = at }
    }
    public struct Receipt: Decodable, Equatable, Sendable {
        public var tool: String
        public var state: String?
        public var at: String?
        public init(tool: String, state: String?, at: String?) { self.tool = tool; self.state = state; self.at = at }
    }
    public struct Live: Decodable, Equatable, Sendable {
        public var turn: String
        public var about: String?
        public var since: String?
        public var lines: [Line]?
        public var receipts: [Receipt]?
        public init(turn: String, about: String? = nil, since: String? = nil, lines: [Line]? = nil, receipts: [Receipt]? = nil) {
            self.turn = turn; self.about = about; self.since = since; self.lines = lines; self.receipts = receipts
        }
    }
    /// A turn that just ended; only the newest still carries its lines.
    public struct Fold: Decodable, Equatable, Sendable {
        public var turn: String?
        public var about: String?
        public var at: String?
        public var lines: [Line]?
        public init(turn: String?, about: String? = nil, at: String? = nil, lines: [Line]? = nil) {
            self.turn = turn; self.about = about; self.at = at; self.lines = lines
        }
    }
    public var thinking: Live?
    public var folded: [Fold]?
    public init(thinking: Live? = nil, folded: [Fold]? = nil) { self.thinking = thinking; self.folded = folded }
}

/// `GET /api/mind/wake/{turn}`: everything one wake has said so far, then how it ended.
public struct WakeAnswer: Decodable, Equatable, Sendable {
    public struct Row: Decodable, Equatable, Sendable {
        public var line: String?
        public var thought_id: String?
        public init(line: String?, thought_id: String? = nil) { self.line = line; self.thought_id = thought_id }
    }
    public var state: String
    public var thinking: ThinkingNow.Live?
    public var wake: Row?
    public init(state: String, thinking: ThinkingNow.Live? = nil, wake: Row? = nil) {
        self.state = state; self.thinking = thinking; self.wake = wake
    }
    /// It has said how it ended. "gone" can be a wake whose row has not landed yet.
    public var settled: Bool { state == "done" }
}

public struct ReadAlong: Equatable, Sendable {
    public enum Kind: Equatable, Sendable { case line(String), tool(name: String, state: String) }
    public struct Item: Equatable, Sendable, Identifiable {
        public let id: String
        public var kind: Kind
        var at: String
        var shown: Bool

        public var isLine: Bool { if case .line = kind { return true }; return false }
        /// The words, or what the tool did, by name only.
        public var text: String {
            switch kind {
            case .line(let t): return t
            case .tool(let name, let state): return ReadAlong.label(name, state)
            }
        }
    }
    public struct Turn: Equatable, Sendable, Identifiable {
        public let id: String
        public var about: String?
        public var since: String?
        public var running: Bool
        var kept: [Item] = []
        /// What he concluded, once the wake's row has landed.
        public var conclusion: String?
        public var thoughtID: String?
        public var closed = false

        public var items: [Item] { kept.filter(\.shown) }
        public var waiting: Int { kept.count - items.count }

        /// "Thinking · following up on something"
        public var headline: String {
            let why = about.flatMap { PresenceReducer.reasonPhrases[$0] }
            let verb = running ? "Thinking" : "Thought"
            return why.map { "\(verb) · \($0)" } ?? verb
        }
        /// A wake about somebody's message says nothing of it on any screen.
        public var emptyLine: String {
            if about == "speak" { return "Looking into something I noticed." }
            return running ? "Just started. My thoughts show here as they come." : "Nothing to read from this one."
        }
    }

    /// As often as the `/screen` page asks.
    public static let pollSeconds: TimeInterval = 2
    public static let maxTurns = 4
    public private(set) var turns: [Turn] = []

    public init() {}

    public var current: Turn? { turns.last }
    public var running: Turn? { turns.last.flatMap { $0.running ? $0 : nil } }
    /// His latest line, for the menu and the bubble when the owner points at him.
    public var latestLine: String? { running?.kept.last(where: \.isLine)?.text }
    /// A wake that ended here and has not said how yet.
    public var unsettled: String? { turns.last.flatMap { !$0.running && !$0.closed ? $0.id : nil } }

    /// One poll. Returns the turn whose whole text is worth asking for: one
    /// first seen when it was already under way (the lane keeps only its last lines).
    @discardableResult
    public mutating func take(_ now: ThinkingNow) -> String? {
        let fold = now.folded?.last
        // The end can carry lines no poll saw.
        if let fold, let id = fold.turn, let i = turns.firstIndex(where: { $0.id == id }), turns[i].running {
            merge(fold.lines ?? [], [], into: i, atOnce: false)
        }
        for i in turns.indices where turns[i].running && turns[i].id != now.thinking?.turn { finish(i) }
        guard let live = now.thinking else {
            // Opened between wakes: his last one, whole.
            if turns.isEmpty, let fold, let id = fold.turn, let lines = fold.lines, !lines.isEmpty {
                turns = [Turn(id: id, about: fold.about, since: lines.first?.at, running: false)]
                merge(lines, [], into: 0, atOnce: true)
            }
            return nil
        }
        if let i = turns.firstIndex(where: { $0.id == live.turn }) {
            guard i == turns.count - 1 else { return nil }
            turns[i].running = true
            merge(live.lines ?? [], live.receipts ?? [], into: i, atOnce: false)
            return nil
        }
        turns.append(Turn(id: live.turn, about: live.about, since: live.since, running: true))
        if turns.count > Self.maxTurns { turns.removeFirst(turns.count - Self.maxTurns) }
        merge(live.lines ?? [], live.receipts ?? [], into: turns.count - 1, atOnce: true)
        return turns[turns.count - 1].kept.isEmpty ? nil : live.turn
    }

    /// One wake's own answer: all it has said so far, or how it ended.
    public mutating func take(_ answer: WakeAnswer, for id: String) {
        guard let i = turns.firstIndex(where: { $0.id == id }) else { return }
        if let t = answer.thinking { merge(t.lines ?? [], t.receipts ?? [], into: i, atOnce: true) }
        guard answer.settled else { return }
        finish(i)
        turns[i].closed = true
        turns[i].thoughtID = answer.wake?.thought_id
        let line = answer.wake?.line?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        turns[i].conclusion = line.isEmpty ? nil : line
    }

    /// Asked long enough: the wake left no word on how it ended.
    public mutating func giveUp(on id: String) {
        if let i = turns.firstIndex(where: { $0.id == id }) { turns[i].closed = true }
    }

    /// Bring in the next waiting thought, and say how long to leave it before
    /// the one after: one at a time, so each can be read, and quicker when he
    /// is well ahead. Nil when nothing waits.
    public mutating func revealNext() -> TimeInterval? {
        guard let i = turns.indices.last, let k = turns[i].kept.firstIndex(where: { !$0.shown }) else { return nil }
        turns[i].kept[k].shown = true
        let item = turns[i].kept[k]
        guard item.isLine else { return 0.15 }
        let reading = min(3.5, max(0.7, Double(item.text.count) * 0.02))
        return turns[i].waiting > 6 ? reading / 3 : reading
    }

    /// Everything at once: the panel was shut, so nobody was following.
    public mutating func revealAll() {
        for i in turns.indices { for k in turns[i].kept.indices { turns[i].kept[k].shown = true } }
    }

    /// How strong an earlier item of the running wake is: never too faint to read.
    public static func opacity(index: Int, count: Int) -> Double {
        guard count > 1, index < count - 1 else { return 1 }
        return 1 - 0.4 * Double(min(count - 1 - index, 6)) / 6
    }

    // MARK: -

    private mutating func finish(_ i: Int) {
        turns[i].running = false
        for k in turns[i].kept.indices {
            if case .tool(let name, "running") = turns[i].kept[k].kind { turns[i].kept[k].kind = .tool(name: name, state: "ok") }
        }
    }

    private mutating func merge(_ lines: [ThinkingNow.Line], _ receipts: [ThinkingNow.Receipt], into i: Int, atOnce: Bool) {
        var seen: [String: Int] = [:]
        func key(_ base: String) -> String {
            seen[base, default: 0] += 1
            return seen[base] == 1 ? base : "\(base)|\(seen[base]!)"
        }
        var fresh: [Item] = []
        for l in lines where !l.text.trimmingCharacters(in: .whitespaces).isEmpty {
            fresh.append(Item(id: key("l|\(l.at ?? "")|\(l.text)"), kind: .line(l.text), at: l.at ?? "", shown: atOnce))
        }
        for r in receipts {
            fresh.append(Item(id: key("t|\(r.at ?? "")|\(r.tool)"), kind: .tool(name: r.tool, state: r.state ?? "ok"),
                              at: r.at ?? "", shown: atOnce))
        }
        for item in fresh {
            if let k = turns[i].kept.firstIndex(where: { $0.id == item.id }) {
                turns[i].kept[k].kind = item.kind
                if atOnce { turns[i].kept[k].shown = true }
            } else {
                turns[i].kept.append(item)
            }
        }
        // By when each came (one clock and one format, so the text sorts), ties as they arrived.
        turns[i].kept = turns[i].kept.enumerated()
            .sorted { ($0.element.at, $0.offset) < ($1.element.at, $1.offset) }.map(\.element)
    }

    static let labels: [String: (doing: String, did: String)] = [
        "bash": ("Running a command…", "Ran a command"),
        "str_replace_based_edit_tool": ("Working on a file…", "Worked on a file"),
        "web_search": ("Searching the web…", "Searched the web"),
        "web_fetch": ("Reading a page…", "Read a page"),
        "browser": ("Using my browser…", "Used my browser"),
        "chrome": ("Using your Chrome…", "Used your Chrome"),
        "look": ("Looking…", "Looked at something"),
        "messages": ("Checking your messages…", "Checked your messages"),
        "send_message": ("Sending a message…", "Sent a message"),
        "tell_owner": ("Leaving you a note…", "Left you a note"),
        "memory": ("Using memory…", "Used memory"),
        "schedule": ("Checking the schedule…", "Checked the schedule"),
        "screen": ("Using the screen…", "Used the screen"),
        "plan": ("Updating the plan…", "Updated the plan"),
        "pursue": ("Working on something long-running…", "Worked on something long-running"),
        "call": ("Making a call…", "Made a call"),
    ]

    /// A tool by name only, never what it was asked or what it found.
    static func label(_ tool: String, _ state: String) -> String {
        let l = labels[tool] ?? ("Working…", "Did a step")
        switch state {
        case "running": return l.doing
        case "error": return "\(l.did), but it failed"
        default: return l.did
        }
    }
}
