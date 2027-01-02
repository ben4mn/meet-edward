import AppKit
import ApplicationServices
import EdwardCore

/// Reads the desktop he walks on: the Dock (its frame from NSScreen, the
/// icons from its Accessibility tree when the owner has granted it) and the
/// windows' title bars (CGWindowListCopyWindowInfo — bounds need no grant).
@MainActor
final class DesktopScanner {
    private(set) var surfaces: [Surface] = []
    private(set) var dockItems: [DockItem] = []
    /// The display he lives on, as of the last scan.
    private(set) var screen: Display?
    /// The owner's setting for it, by name and by UUID; nil or a display that is gone =
    /// the main one (the menu bar's, where the Dock usually is).
    var display: String?
    var displayID: String?
    /// The displays there are (the lab makes some up).
    var displays: () -> [Display] = { NSScreen.screens.map(\.asDisplay) }
    private var windows: [WindowInfo] = []
    /// Where an auto-hidden Dock's icons are across the screen (nil when the
    /// Dock is not auto-hidden at the bottom, or the icons can't be read).
    private(set) var dockBand: ClosedRange<CGFloat>?
    private var autoHide = AutoHideDock()

    /// Ask once for the Accessibility grant (System Settings shows the prompt).
    static func requestDockAccess() {
        let key = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
        _ = AXIsProcessTrustedWithOptions([key: true] as CFDictionary)
    }

    static var hasDockAccess: Bool { AXIsProcessTrusted() }

    func scan() {
        let all = displays()
        guard let main = all.first, let target = Display.home(all, id: displayID, name: display) else { return }
        screen = target
        let mainHeight = main.frame.height
        dockItems = Self.hasDockAccess ? Self.readDockItems() : []
        var out: [Surface] = []
        let hiddenAtBottom = Desktop.dockEdge(frame: target.frame, visible: target.visible) == .hidden
            && Self.dockPref("autohide") as? Bool == true
            && (Self.dockPref("orientation") as? String ?? "bottom") == "bottom"
        dockBand = hiddenAtBottom ? Desktop.dockBand(frame: target.frame, items: dockItems) : nil
        if let dock = Desktop.dockShelf(frame: target.frame, visible: target.visible, items: dockItems, mainHeight: mainHeight) {
            out.append(dock)
        } else if hiddenAtBottom && dockItems.isEmpty {
            // No grant: the pointer at the bottom edge is what brings it up.
            let tile = CGFloat(Self.dockPref("tilesize") as? Double ?? 48)
            if let dock = autoHide.update(mouse: NSEvent.mouseLocation, frame: target.frame, tileSize: tile) { out.append(dock) }
        }
        out.append(Desktop.floor(visible: target.visible))
        let info = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        windows = info.compactMap { w in
            guard let b = w[kCGWindowBounds as String] as? [String: CGFloat],
                  let x = b["X"], let y = b["Y"], let width = b["Width"], let height = b["Height"] else { return nil }
            return WindowInfo(
                owner: w[kCGWindowOwnerName as String] as? String ?? "",
                pid: w[kCGWindowOwnerPID as String] as? Int32 ?? 0,
                layer: w[kCGWindowLayer as String] as? Int ?? 0,
                alpha: w[kCGWindowAlpha as String] as? Double ?? 1,
                bounds: CGRect(x: x, y: y, width: width, height: height),
                number: w[kCGWindowNumber as String] as? Int ?? 0)
        }
        let visible = target.visible
        out += Desktop.windowLedges(windows, mainHeight: mainHeight, ownPID: ProcessInfo.processInfo.processIdentifier)
            .filter { $0.y < visible.maxY - 20 && $0.y > visible.minY } // on this screen, under the menu bar
        surfaces = out
    }

    /// Where a window is this instant (one window asked for, not a whole scan).
    func follow(ledge id: String) -> Surface? {
        guard let i = windows.firstIndex(where: { "window:\($0.number)" == id }),
              let info = CGWindowListCopyWindowInfo([.optionIncludingWindow], CGWindowID(windows[i].number)) as? [[String: Any]],
              let w = info.first, w[kCGWindowIsOnscreen as String] as? Bool == true,
              let b = w[kCGWindowBounds as String] as? [String: CGFloat],
              let x = b["X"], let y = b["Y"], let width = b["Width"], let height = b["Height"] else { return wholeLedge(id: id) }
        windows[i].bounds = CGRect(x: x, y: y, width: width, height: height)
        return wholeLedge(id: id)
    }

    private static func dockPref(_ key: String) -> Any? {
        CFPreferencesCopyAppValue(key as CFString, "com.apple.dock" as CFString)
    }

    func surface(id: String) -> Surface? { surfaces.first { $0.id == id } }
    /// The whole top edge of a window, even where another covers it; nil once
    /// the window is gone or off his display.
    func wholeLedge(id: String) -> Surface? {
        guard id.hasPrefix("window:"), let main = displays().first, let v = screen?.visible,
              let s = Desktop.wholeLedge(id, in: windows, mainHeight: main.frame.height),
              s.y < v.maxY - 20, s.y > v.minY, s.maxX > v.minX, s.minX < v.maxX else { return nil }
        return s
    }
    var dock: Surface? { surfaces.first { $0.kind == .dock } }
    var floor: Surface? { surfaces.first { $0.kind == .floor } }
    /// The ledge of the frontmost ordinary window, if any is visible.
    var frontWindow: Surface? { surfaces.first { if case .window = $0.kind { return true } else { return false } } }

    func dockX(app name: String) -> CGFloat? { Desktop.dockItemX(name, items: dockItems) }

    private static func readDockItems() -> [DockItem] {
        guard let dock = NSRunningApplication.runningApplications(withBundleIdentifier: "com.apple.dock").first else { return [] }
        let app = AXUIElementCreateApplication(dock.processIdentifier)
        var children: CFTypeRef?
        guard AXUIElementCopyAttributeValue(app, kAXChildrenAttribute as CFString, &children) == .success,
              let lists = children as? [AXUIElement] else { return [] }
        var out: [DockItem] = []
        for list in lists {
            var items: CFTypeRef?
            guard AXUIElementCopyAttributeValue(list, kAXChildrenAttribute as CFString, &items) == .success,
                  let elements = items as? [AXUIElement] else { continue }
            for e in elements {
                var title: CFTypeRef?, sub: CFTypeRef?, pos: CFTypeRef?, size: CFTypeRef?
                AXUIElementCopyAttributeValue(e, kAXTitleAttribute as CFString, &title)
                AXUIElementCopyAttributeValue(e, kAXSubroleAttribute as CFString, &sub)
                // Not the windows of Mission Control, which the Dock lists too.
                guard (sub as? String)?.hasSuffix("DockItem") == true else { continue }
                AXUIElementCopyAttributeValue(e, kAXPositionAttribute as CFString, &pos)
                AXUIElementCopyAttributeValue(e, kAXSizeAttribute as CFString, &size)
                var p = CGPoint.zero, s = CGSize.zero
                if let pos, CFGetTypeID(pos) == AXValueGetTypeID() { AXValueGetValue(pos as! AXValue, .cgPoint, &p) }
                if let size, CFGetTypeID(size) == AXValueGetTypeID() { AXValueGetValue(size as! AXValue, .cgSize, &s) }
                out.append(DockItem(title: title as? String ?? "", subrole: sub as? String ?? "", frame: CGRect(origin: p, size: s)))
            }
        }
        return out
    }
}

extension NSScreen {
    var asDisplay: Display {
        let n = (deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value ?? 0
        let id = CGDisplayCreateUUIDFromDisplayID(n).flatMap { CFUUIDCreateString(nil, $0.takeRetainedValue()) as String? } ?? localizedName
        return Display(id: id, name: localizedName, frame: frame, visible: visibleFrame)
    }
}
