import CoreGraphics

// Where Edward can stand on the owner's desktop: the Dock's top edge, the title
// bars of windows, and the floor of the screen. Pure geometry, in Cocoa's
// global coordinates (origin at the bottom-left of the main screen, y up).
//
// The Accessibility API and CGWindowList speak top-left coordinates (y down
// from the top of the main screen); `flip` converts. On macOS 15
// the Dock's AX tree is readable: one AXList of
// items with subrole, title, position and size, and an auto-hidden Dock
// reporting its items just below the screen, so an auto-hidden Dock is "no
// shelf" here and he walks the screen's floor instead.

public struct Surface: Equatable, Sendable {
    public enum Kind: Equatable, Sendable { case floor, dock, window(owner: String) }
    public var id: String
    public var kind: Kind
    /// The y he stands on (Cocoa, y up).
    public var y: CGFloat
    public var minX: CGFloat
    public var maxX: CGFloat

    public init(id: String, kind: Kind, y: CGFloat, minX: CGFloat, maxX: CGFloat) {
        self.id = id
        self.kind = kind
        self.y = y
        self.minX = minX
        self.maxX = maxX
    }

    public var width: CGFloat { maxX - minX }
    public func contains(x: CGFloat) -> Bool { x >= minX && x <= maxX }
    public func clamp(_ x: CGFloat, margin: CGFloat = 0) -> CGFloat {
        min(max(x, minX + margin), maxX - margin)
    }
}

/// One Dock item from the Accessibility tree (top-left coordinates).
public struct DockItem: Equatable, Sendable {
    public var title: String
    public var subrole: String
    public var frame: CGRect

    public init(title: String, subrole: String, frame: CGRect) {
        self.title = title
        self.subrole = subrole
        self.frame = frame
    }
}

/// One on-screen window from CGWindowListCopyWindowInfo (top-left coordinates), front to back.
public struct WindowInfo: Equatable, Sendable {
    public var owner: String
    public var pid: Int32
    public var layer: Int
    public var alpha: Double
    public var bounds: CGRect

    /// The window's number (0 = unknown): the same window wherever it is moved.
    public var number: Int

    public init(owner: String, pid: Int32, layer: Int, alpha: Double, bounds: CGRect, number: Int = 0) {
        self.number = number
        self.owner = owner
        self.pid = pid
        self.layer = layer
        self.alpha = alpha
        self.bounds = bounds
    }
}

public enum DockEdge: Equatable, Sendable { case bottom, left, right, hidden }

public enum Desktop {
    /// Top-left (AX, CGWindowList) → Cocoa, given the main screen's height.
    public static func flip(_ r: CGRect, mainHeight: CGFloat) -> CGRect {
        CGRect(x: r.minX, y: mainHeight - r.maxY, width: r.width, height: r.height)
    }

    /// Where the Dock is on this screen, from frame vs visibleFrame. The menu
    /// bar takes the top; anything else missing is the Dock. Under 4 pt is
    /// nothing (an auto-hidden Dock leaves a sliver).
    public static func dockEdge(frame: CGRect, visible: CGRect) -> DockEdge {
        if visible.minY - frame.minY > 4 { return .bottom }
        if visible.minX - frame.minX > 4 { return .left }
        if frame.maxX - visible.maxX > 4 { return .right }
        return .hidden
    }

    /// The Dock's top edge as a shelf, when it sits at the bottom of this screen.
    /// With the Accessibility grant, the shelf spans the icons (and knows where
    /// each one is); without it, the visible Dock band's whole width.
    public static func dockShelf(frame: CGRect, visible: CGRect, items: [DockItem], mainHeight: CGFloat) -> Surface? {
        let edge = dockEdge(frame: frame, visible: visible)
        if edge == .hidden {
            // An auto-hidden Dock: a shelf only while it is slid up, at the
            // top of its icons as they are right now, so he rides it up and
            // down. Hidden, its icons sit below the screen.
            var shown: [CGRect] = []
            for item in items where item.subrole != "AXSeparatorDockItem" {
                let r = flip(item.frame, mainHeight: mainHeight)
                let onScreen = r.maxY > frame.minY + 8 && r.height > 8
                let inside = r.minX >= frame.minX - 1 && r.maxX <= frame.maxX + 1
                // The Dock also lists what it holds up over the screen (Mission
                // Control, an open folder): only its row at the bottom is a shelf.
                let inTheRow = r.minY < frame.minY + 24
                if onScreen && inside && inTheRow { shown.append(r) }
            }
            guard !shown.isEmpty else { return nil }
            let minX = shown.map { (r: CGRect) -> CGFloat in r.minX }.min() ?? 0
            let maxX = shown.map { (r: CGRect) -> CGFloat in r.maxX }.max() ?? 0
            let top = shown.map { (r: CGRect) -> CGFloat in r.maxY }.max() ?? 0
            return Surface(id: "dock", kind: .dock, y: top + 4, minX: minX, maxX: maxX)
        }
        guard edge == .bottom else { return nil }
        let y = visible.minY
        let icons = items
            .filter { $0.subrole != "AXSeparatorDockItem" }
            .map { flip($0.frame, mainHeight: mainHeight) }
            .filter { $0.minY < y + 8 && $0.maxY > frame.minY && $0.minX >= frame.minX - 1 && $0.maxX <= frame.maxX + 1 }
        if let first = icons.min(by: { $0.minX < $1.minX }), let last = icons.max(by: { $0.maxX < $1.maxX }) {
            return Surface(id: "dock", kind: .dock, y: y, minX: first.minX, maxX: last.maxX)
        }
        // No grant (or no items reported): the middle of the Dock band, where icons always are.
        let w = min(frame.width * 0.5, 900)
        return Surface(id: "dock", kind: .dock, y: y, minX: frame.midX - w / 2, maxX: frame.midX + w / 2)
    }

    /// Where the Dock's icons are across the screen, shown or hidden: an
    /// auto-hidden Dock still reports its icons (just below the screen), so
    /// he can wait where it will come up. Nil without the Accessibility grant.
    public static func dockBand(frame: CGRect, items: [DockItem]) -> ClosedRange<CGFloat>? {
        var lo = CGFloat.infinity, hi = -CGFloat.infinity
        for item in items where item.subrole != "AXSeparatorDockItem" && item.frame.width > 8 {
            guard item.frame.minX >= frame.minX - 1 && item.frame.maxX <= frame.maxX + 1 else { continue }
            lo = min(lo, item.frame.minX)
            hi = max(hi, item.frame.maxX)
        }
        return lo < hi ? lo...hi : nil
    }

    /// The x of a Dock item by (case-insensitive) title, in Cocoa coordinates.
    public static func dockItemX(_ title: String, items: [DockItem]) -> CGFloat? {
        let t = title.lowercased()
        let hit = items.first { $0.title.lowercased() == t } ?? items.first { $0.title.lowercased().contains(t) }
        return hit.map { $0.frame.midX }
    }

    /// Title-bar ledges: the top edge of each ordinary window, minus whatever
    /// part of it a window in front covers. Never his own windows, never
    /// panels, menus or tiny windows.
    public static func windowLedges(_ windows: [WindowInfo], mainHeight: CGFloat, ownPID: Int32,
                                    minWidth: CGFloat = 200, minSegment: CGFloat = 70) -> [Surface] {
        let ordinary = windows.filter {
            $0.layer == 0 && $0.alpha > 0.05 && $0.pid != ownPID && $0.bounds.width >= minWidth && $0.bounds.height >= 100
        }
        var out: [Surface] = []
        for (i, w) in ordinary.enumerated() {
            let top = w.bounds.minY // top-left coords: the title bar's top
            var spans: [(CGFloat, CGFloat)] = [(w.bounds.minX, w.bounds.maxX)]
            for front in ordinary[..<i] where front.bounds.minY < top + 2 && front.bounds.maxY > top - 30 {
                // a window in front covers the ledge, or the room above it he would stand in
                spans = subtract(spans, front.bounds.minX, front.bounds.maxX)
            }
            for (a, b) in spans where b - a >= minSegment {
                out.append(Surface(id: ledgeID(w), kind: .window(owner: w.owner), y: mainHeight - top, minX: a, maxX: b))
            }
        }
        return out
    }

    static func ledgeID(_ w: WindowInfo) -> String {
        w.number > 0 ? "window:\(w.number)" : "window:\(w.pid):\(Int(w.bounds.minX)):\(Int(w.bounds.minY))"
    }

    /// The whole top edge of the window he stands on, covered or not: he stays
    /// on it when the owner brings another window in front, and rides it when it is moved.
    public static func wholeLedge(_ id: String, in windows: [WindowInfo], mainHeight: CGFloat) -> Surface? {
        windows.first { ledgeID($0) == id }.map {
            Surface(id: id, kind: .window(owner: $0.owner), y: mainHeight - $0.bounds.minY, minX: $0.bounds.minX, maxX: $0.bounds.maxX)
        }
    }

    /// A real full-screen app on this display: the window in front fills it, and
    /// the desktop is gone from behind it (`desktops`: the frames of the desktop's
    /// own windows on screen). A zoomed window still has the desktop behind it.
    /// Not the menu bar: on a notched display that window stays in full screen.
    public static func fullScreen(_ windows: [CGRect], display: CGRect, desktops: [CGRect]) -> Bool {
        if desktops.contains(where: { abs($0.minX - display.minX) < 2 && abs($0.minY - display.minY) < 2 && abs($0.width - display.width) < 2 }) {
            return false
        }
        // Under a notch, a full-screen window starts below the camera.
        // Only the window in front there (front to back).
        return windows.first { $0.intersects(display) }.map {
            abs($0.minX - display.minX) < 2 && abs($0.width - display.width) < 2
                && abs($0.maxY - display.maxY) < 2 && $0.height >= display.height - 40
        } ?? false
    }

    static func subtract(_ spans: [(CGFloat, CGFloat)], _ a: CGFloat, _ b: CGFloat) -> [(CGFloat, CGFloat)] {
        spans.flatMap { s -> [(CGFloat, CGFloat)] in
            if b <= s.0 || a >= s.1 { return [s] }
            var r: [(CGFloat, CGFloat)] = []
            if a > s.0 { r.append((s.0, a)) }
            if b < s.1 { r.append((b, s.1)) }
            return r
        }
    }

    /// The screen's floor: where he stands when there is no Dock shelf.
    public static func floor(visible: CGRect) -> Surface {
        Surface(id: "floor", kind: .floor, y: visible.minY, minX: visible.minX, maxX: visible.maxX)
    }

    /// The highest surface at or below `y` under `x`: where he lands when he falls or is dropped.
    public static func landing(x: CGFloat, below y: CGFloat, on surfaces: [Surface]) -> Surface? {
        surfaces.filter { $0.contains(x: x) && $0.y <= y + 0.5 }.max { $0.y < $1.y }
    }
}

/// An auto-hidden Dock without the Accessibility grant (no icons to read):
/// it comes up when the pointer touches the bottom edge and stays while the
/// pointer is on it, so that is when there is a shelf to ride. Its height is
/// guessed from the Dock's tile size, its width from the middle of the screen.
public struct AutoHideDock: Sendable {
    public private(set) var shown = false
    public init() {}

    public mutating func update(mouse: CGPoint, frame: CGRect, tileSize: CGFloat,
                                band: ClosedRange<CGFloat>? = nil) -> Surface? {
        let inX = mouse.x >= frame.minX && mouse.x <= frame.maxX
        if inX && mouse.y <= frame.minY + 1 {
            shown = true
        } else if !(inX && mouse.y < frame.minY + tileSize + 24) {
            shown = false
        }
        guard shown else { return nil }
        let w = min(frame.width * 0.5, 900)
        let span = band ?? (frame.midX - w / 2)...(frame.midX + w / 2)
        return Surface(id: "dock", kind: .dock, y: frame.minY + tileSize + 12, minX: span.lowerBound, maxX: span.upperBound)
    }
}

/// One move of a walk.
public enum Step: Equatable, Sendable {
    case walk(toX: CGFloat, on: String)
    case climb(toY: CGFloat, atX: CGFloat)
    case fall(toY: CGFloat, atX: CGFloat)
    case hop(to: String, x: CGFloat)
}

public struct Spot: Equatable, Sendable {
    public var surface: Surface
    public var x: CGFloat
    public init(surface: Surface, x: CGFloat) {
        self.surface = surface
        self.x = x
    }
}

public enum Walker {
    /// A hop covers a small rise or drop between neighbouring surfaces.
    public static let hopHeight: CGFloat = 70
    /// At size 1. The body is told these and steps to match (`ClayBody.load`), so his
    /// feet hold the floor. Much faster than this and his short legs blur.
    public static let walkSpeed: CGFloat = 24 // pt/s
    public static let runSpeed: CGFloat = 54
    public static let climbSpeed: CGFloat = 45
    public static let gravity: CGFloat = 1600 // pt/s²

    /// How to get from one spot to another: walk to the nearer end of where
    /// he is, then hop, climb or fall to the other surface, then walk.
    public static func plan(from: Spot, to: Spot, margin: CGFloat = 20) -> [Step] {
        let a = from.surface, b = to.surface
        let targetX = b.clamp(to.x, margin: margin)
        if a.id == b.id {
            return abs(targetX - from.x) < 1 ? [] : [.walk(toX: targetX, on: a.id)]
        }
        // Where he leaves `a`: over `b` if they overlap, else the end of `a` nearest the target.
        let lo = max(a.minX, b.minX) + margin, hi = min(a.maxX, b.maxX) - margin
        let exitX: CGFloat = lo <= hi ? min(max(from.x, lo), hi) : (targetX < from.x ? a.minX + margin : a.maxX - margin)
        var steps: [Step] = []
        if abs(exitX - from.x) >= 1 { steps.append(.walk(toX: exitX, on: a.id)) }
        let dy = b.y - a.y
        let landX = b.clamp(exitX, margin: margin)
        if abs(dy) <= hopHeight {
            steps.append(.hop(to: b.id, x: landX))
        } else if dy > 0 {
            steps.append(.climb(toY: b.y, atX: landX))
        } else {
            steps.append(.fall(toY: b.y, atX: landX))
        }
        if abs(targetX - landX) >= 1 { steps.append(.walk(toX: targetX, on: b.id)) }
        return steps
    }
}
