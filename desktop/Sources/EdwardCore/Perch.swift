import CoreGraphics
import Foundation

// Where the owner puts him is home: dropping him somewhere makes it his home,
// on that display, until the owner moves him again or picks another one.

/// One display, as the body needs it (`NSScreen`, or a made-up one in a test).
public struct Display: Equatable, Sendable {
    /// The display's UUID: the same after a restart or a replug, and different
    /// for two monitors of one model.
    public var id: String
    public var name: String
    /// NSScreen.frame / visibleFrame (Cocoa coordinates).
    public var frame: CGRect
    public var visible: CGRect

    public init(id: String, name: String, frame: CGRect, visible: CGRect) {
        self.id = id
        self.name = name
        self.frame = frame
        self.visible = visible
    }

    /// The display he lives on: the exact one, else one of that name, else the
    /// main one (the first), where he waits until his own is back.
    public static func home(_ all: [Display], id: String?, name: String?) -> Display? {
        all.first { $0.id == id } ?? all.first { $0.name == name } ?? all.first
    }

    /// The display under a point, or the nearest one (a drop in the gap between two).
    public static func under(_ p: CGPoint, _ all: [Display]) -> Display? {
        func away(_ r: CGRect) -> CGFloat {
            let dx = max(r.minX - p.x, 0, p.x - r.maxX), dy = max(r.minY - p.y, 0, p.y - r.maxY)
            return dx * dx + dy * dy
        }
        return all.min { away($0.frame) < away($1.frame) }
    }
}

/// The spot the owner gave him along the bottom of a display, held to the nearest of
/// its left edge, middle and right edge, so "the right side" is still the right
/// side after a resolution change or on a smaller screen.
public struct Perch: Codable, Equatable, Sendable {
    public enum Anchor: String, Codable, Sendable { case left, center, right }
    public var anchor: Anchor
    /// Points from the anchor, to the right.
    public var offset: Double

    public init(anchor: Anchor, offset: Double) {
        self.anchor = anchor
        self.offset = offset
    }

    /// `inset`: how near an edge his feet may be (half his body, so none of him is cut off).
    public init(x: CGFloat, on visible: CGRect, inset: CGFloat = Roam.margin) {
        let at = Self.inside(x, visible, inset)
        let near: [(Anchor, CGFloat)] = [(.left, visible.minX), (.center, visible.midX), (.right, visible.maxX)]
        let best = near.min { abs($0.1 - at) < abs($1.1 - at) }!
        self.init(anchor: best.0, offset: Double(at - best.1))
    }

    public func x(on visible: CGRect, inset: CGFloat = Roam.margin) -> CGFloat {
        let base: CGFloat
        switch anchor {
        case .left: base = visible.minX
        case .center: base = visible.midX
        case .right: base = visible.maxX
        }
        return Self.inside(base + CGFloat(offset.isFinite ? offset : 0), visible, inset)
    }

    private static func inside(_ x: CGFloat, _ r: CGRect, _ inset: CGFloat) -> CGFloat {
        let m = min(max(inset, Roam.margin), r.width / 2)
        return min(max(x, r.minX + m), r.maxX - m)
    }

    /// Where that is, in a few words Edward can read ("the right side").
    public var words: String {
        switch anchor {
        case .left: return "the left side"
        case .center: return "the middle"
        case .right: return "the right side"
        }
    }
}
