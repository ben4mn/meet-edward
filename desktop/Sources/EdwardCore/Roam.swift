import CoreGraphics
import Foundation

/// Where he may go on his own, so he never walks all over the screen. Home,
/// moods, wanders, window ledges and Dock walks stay in a band as wide as
/// `BodyPrefs.roam` of the display he lives on (30 % by default; the
/// Settings window widens it), around his home, wherever that is. The owner
/// dragging him and the backend's explicit `walk_to` / `point_at` go anywhere;
/// an errand ends with him walking home.
///
/// The band is measured on the display's frame (so it scales with the
/// resolution and follows a display with a negative origin), never under a
/// Dock on the left, and always leaves him `minRoom` to stand in.
public enum Roam {
    public static let defaultFraction = 0.3
    public static let fractionRange = 0.1...1.0
    /// Room he always has, however small the screen.
    public static let minRoom: CGFloat = 240
    /// His feet stay this far in from the band's edges.
    public static let margin: CGFloat = 30
    /// A surface narrower than this inside the band is no place to stand.
    public static let minWidth: CGFloat = 70
    /// Away on an errand (a command, a ledge that went, a walk cut short), or outside
    /// the band: he walks home once settled this long.
    public static let returnAfter: TimeInterval = 20

    /// How long Edward stays out when he goes somewhere of his own accord: as
    /// long as he said (up to half an hour), else a short stop, or a couple of
    /// minutes for a wander. Then he goes home.
    public static func stay(seconds: Double?, wandering: Bool, stayHome: Bool) -> TimeInterval {
        if let seconds, seconds.isFinite, seconds > 0 { return min(max(seconds, 3), 1800) }
        return wandering ? 120 : stayHome ? 6 : returnAfter
    }

    /// The pause between two legs of a wander.
    public static func pause(rand: Double) -> TimeInterval { 6 + 14 * min(max(rand, 0), 1) }

    /// The x-range he may stand in on his own, on the display with `frame`
    /// and `visible` (NSScreen.frame / visibleFrame, Cocoa coordinates).
    public static func band(frame: CGRect, visible: CGRect, fraction: Double) -> ClosedRange<CGFloat> {
        let f = min(max(fraction.isFinite ? fraction : defaultFraction, fractionRange.lowerBound), fractionRange.upperBound)
        let lo = visible.minX
        let right = visible.maxX
        guard f < 1 else { return lo...right }
        var hi = (frame.minX + CGFloat(f) * frame.width).rounded() // whole points
        hi = max(hi, lo + minRoom)
        hi = min(hi, right)
        return lo...max(lo, hi)
    }

    /// The same width of screen around his home at `x`: the left band for a home
    /// near the left, the right one for a home on the right.
    public static func band(around x: CGFloat, frame: CGRect, visible: CGRect, fraction: Double) -> ClosedRange<CGFloat> {
        let left = band(frame: frame, visible: visible, fraction: fraction)
        let w = left.upperBound - left.lowerBound
        let lo = min(max(x - w / 2, visible.minX), max(visible.minX, visible.maxX - w)).rounded()
        return lo...(lo + w)
    }

    public static func contains(x: CGFloat, band: ClosedRange<CGFloat>) -> Bool {
        x >= band.lowerBound - 0.5 && x <= band.upperBound + 0.5
    }

    /// The part of `s` inside the band, or nil when less than `minWidth` of it is.
    public static func clip(_ s: Surface, to band: ClosedRange<CGFloat>, minWidth: CGFloat = Roam.minWidth) -> Surface? {
        let a = max(s.minX, band.lowerBound), b = min(s.maxX, band.upperBound)
        guard b - a >= minWidth else { return nil }
        var out = s
        out.minX = a
        out.maxX = b
        return out
    }

    /// Every surface he may use on his own: cut to the band, and none where
    /// standing would put his head in the menu bar (`ceiling`: the display's
    /// visibleFrame.maxY; `headroom`: his height).
    public static func surfaces(_ all: [Surface], band: ClosedRange<CGFloat>, ceiling: CGFloat? = nil,
                                headroom: CGFloat = 0) -> [Surface] {
        all.compactMap { s in
            if let ceiling, s.kind != .floor, s.y + headroom > ceiling { return nil }
            return clip(s, to: band)
        }
    }

    /// A spot brought into the band: the part of its surface inside it, x
    /// clamped; when the surface doesn't reach the band, the floor at the
    /// nearest edge of it.
    public static func keep(_ spot: Spot, band: ClosedRange<CGFloat>, floor: Surface) -> Spot {
        if let s = clip(spot.surface, to: band) {
            return Spot(surface: s, x: s.clamp(spot.x, margin: min(margin, s.width / 2)))
        }
        let f = clip(floor, to: band, minWidth: 0) ?? floor
        return Spot(surface: f, x: f.clamp(spot.x, margin: min(margin, f.width / 2)))
    }

    /// Explore's stroll: one of the surfaces in the band (`pick` chooses
    /// which, `along` where on it; both 0…1).
    public static func wanderSpot(options: [Surface], band: ClosedRange<CGFloat>, pick: Double, along: Double) -> Spot? {
        let inside = options.compactMap { clip($0, to: band) }
        guard !inside.isEmpty else { return nil }
        let i = min(inside.count - 1, max(0, Int(pick * Double(inside.count))))
        let s = inside[i]
        let m = min(margin, s.width / 2)
        let x = s.minX + m + CGFloat(min(max(along, 0), 1)) * (s.width - 2 * m)
        return Spot(surface: s, x: x)
    }

    /// A walk that stays in the band when it starts there: the surface he
    /// leaves and the one he goes to are both cut to it. From outside (after
    /// an errand) only the target is, so the walk brings him back.
    public static func plan(from: Spot, to: Spot, band: ClosedRange<CGFloat>) -> [Step] {
        var a = from.surface
        if contains(x: from.x, band: band), let c = clip(a, to: band, minWidth: 0), c.contains(x: from.x) { a = c }
        var target = to
        if let b = clip(to.surface, to: band, minWidth: 0) {
            target = Spot(surface: b, x: b.clamp(to.x, margin: min(margin, b.width / 2)))
        }
        return Walker.plan(from: Spot(surface: a, x: from.x), to: target)
    }

    /// Outside the band and settled there for `returnAfter`: time to walk back.
    public static func shouldReturn(x: CGFloat, band: ClosedRange<CGFloat>, settledFor: TimeInterval) -> Bool {
        !contains(x: x, band: band) && settledFor >= returnAfter
    }
}

/// One choice in Settings → "He stays in".
public struct RoamChoice: Equatable, Sendable {
    public var value: Double
    public var title: String
}

extension BodyPrefs {
    public static let roamChoices = [
        RoamChoice(value: 0.3, title: "Close to home"),
        RoamChoice(value: 0.5, title: "Half the screen"),
        RoamChoice(value: 1.0, title: "Anywhere"),
    ]
}
