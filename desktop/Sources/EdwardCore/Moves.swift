import Foundation

/// What Edward can ask his body to do (`screen(action="act")`): any of his
/// rig's beats, a spin, a lap, or one of his tricks by name, in the order he
/// likes. He puts the performance together; nothing here says when.
public enum Moves {
    public static let extra = ["spin", "lap"]

    static let tricks: [String: [Delight.Move]] = {
        var out: [String: [Delight.Move]] = [:]
        for d in Delights.all { if case .trick(let m, _) = d.kind { out[d.id] = m } }
        // "spin" and "lap" are single moves too; the trick's own name wins only where there is no move.
        for name in extra { out[name] = nil }
        return out
    }()

    /// Every name he may use, for the answer to one he may not.
    public static var known: [String] { Array(BodyContract.beats.dropFirst()) + extra + tricks.keys.sorted() }

    static func seconds(_ move: String) -> TimeInterval {
        switch move {
        case "spin": return 0.3
        case "lap": return 8
        default: return Double(BodyContract.beatMs[move] ?? 900) / 1000
        }
    }

    /// "wave, joyhop, spin" → timed moves (at most eight names), and the names that aren't moves.
    public static func plan(_ line: String) -> (moves: [Delight.Move], unknown: [String]) {
        let names = line.lowercased().split { !$0.isLetter }.map(String.init)
        var moves: [Delight.Move] = [], unknown: [String] = [], at: TimeInterval = 0
        for n in names.prefix(8) {
            if let trick = tricks[n] {
                moves += trick.map { .init($0.beat, at + $0.at) }
                at += (trick.last?.at ?? 0) + seconds(trick.last?.beat ?? "")
            } else if BodyContract.beats.dropFirst().contains(n) || extra.contains(n) {
                moves.append(.init(n, at))
                at += seconds(n)
            } else {
                unknown.append(n)
            }
        }
        return (moves, unknown)
    }
}

/// Where he looks when the pointer is near him.
public enum Glance {
    public static let reach: Double = 340

    /// `dx`, `dy`: from his face to the pointer (y up).
    public static func toward(dx: Double, dy: Double) -> String {
        let d = (dx * dx + dy * dy).squareRoot()
        guard d < reach, d > 36 else { return "none" }
        if abs(dx) >= abs(dy) * 0.8 { return dx < 0 ? "left" : "right" }
        return dy > 0 ? "up" : "down"
    }
}
