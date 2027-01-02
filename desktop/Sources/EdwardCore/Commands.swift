import Foundation

/// One event on GET /api/presence/desktop (backend/routers/desktop.py).
public enum DesktopEvent: Equatable, Sendable {
    case hello(client: Int)
    case mind(MindNow?)
    case say(id: String, line: String)
    /// `seconds`: how long he stays before going home; nil = his usual.
    case walkTo(id: String, place: String, seconds: Double?)
    case pointAt(id: String, place: String)
    /// Moves he chose, in order ("wave, joyhop").
    case act(id: String, moves: String)
    case notify(id: String, title: String, body: String, timeSensitive: Bool)
    /// A push Edward sent the owner, also told to every Mac (no ack): a bubble while he
    /// is on screen, else a notification; `url` is where a click goes.
    case notice(title: String, body: String, url: String)
    case unknown(type: String, id: String?)

    /// The command id to acknowledge, if this is a command.
    public var commandID: String? {
        switch self {
        case .say(let id, _), .walkTo(let id, _, _), .pointAt(let id, _), .act(let id, _), .notify(let id, _, _, _): return id
        case .unknown(_, let id): return id
        default: return nil
        }
    }
}

public enum DesktopEvents {
    private struct Raw: Decodable {
        var type: String
        var id: String?
        var client: Int?
        var line: String?
        var to: String?
        var at: String?
        var title: String?
        var body: String?
        var time_sensitive: Bool?
        var now: MindNow?
        var url: String?
        var seconds: Double?
    }

    public static func decode(_ json: Data) -> DesktopEvent? {
        guard let raw = try? JSONDecoder().decode(Raw.self, from: json) else { return nil }
        switch raw.type {
        case "hello": return .hello(client: raw.client ?? 0)
        case "mind": return .mind(raw.now)
        case "say": return raw.id.map { .say(id: $0, line: raw.line ?? "") }
        case "walk_to": return raw.id.map { .walkTo(id: $0, place: raw.to ?? "home", seconds: raw.seconds) }
        case "point_at": return raw.id.map { .pointAt(id: $0, place: raw.at ?? "window") }
        case "act": return raw.id.map { .act(id: $0, moves: raw.line ?? "") }
        case "notify":
            return raw.id.map { .notify(id: $0, title: raw.title ?? "", body: raw.body ?? "", timeSensitive: raw.time_sensitive ?? false) }
        case "notice": return .notice(title: raw.title ?? "", body: raw.body ?? "", url: raw.url ?? "/today")
        default: return .unknown(type: raw.type, id: raw.id)
        }
    }
}

/// Server-sent events, fed line by line: yields each event's data.
/// Comments (": keep-alive") and other fields are skipped; an event ends at
/// a blank line; several data lines join with "\n".
public struct SSEParser: Sendable {
    private var data: [String] = []

    public init() {}

    public mutating func feed(line raw: String) -> String? {
        let line = raw.hasSuffix("\r") ? String(raw.dropLast()) : raw
        if line.isEmpty {
            defer { data.removeAll() }
            return data.isEmpty ? nil : data.joined(separator: "\n")
        }
        if line.hasPrefix(":") { return nil }
        if line.hasPrefix("data:") {
            var v = line.dropFirst(5)
            if v.hasPrefix(" ") { v = v.dropFirst() }
            data.append(String(v))
        }
        return nil
    }
}

/// A place in a command: dock:<app>, window, left, center, right, menubar, home,
/// or wander: nowhere in particular, all over his display.
public enum Place: Equatable, Sendable {
    case dockItem(String), window, left, center, right, menubar, home, wander

    public init?(_ s: String) {
        let low = s.lowercased()
        switch low {
        case "window": self = .window
        case "left": self = .left
        case "center", "centre": self = .center
        case "right": self = .right
        case "menubar": self = .menubar
        case "home": self = .home
        case "wander": self = .wander
        default:
            guard low.hasPrefix("dock:") else { return nil }
            let name = s.dropFirst(5).trimmingCharacters(in: .whitespaces)
            guard !name.isEmpty else { return nil }
            self = .dockItem(name)
        }
    }
}

/// Backoff for the stream: 1 s doubling to 60 s.
public func reconnectDelay(attempt: Int) -> TimeInterval {
    min(60, pow(2, Double(max(0, attempt))))
}
