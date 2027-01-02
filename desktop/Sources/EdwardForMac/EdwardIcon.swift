import AppKit

/// Edward's face for the menu bar: Pebble's head in one solid shape, a template
/// image (macOS tints it for light, dark and highlighted bars). Drawn from his
/// body by frontend/scripts/clay/icons.cjs.
enum EdwardIcon {
    static func menuBar(size: CGFloat = 18) -> NSImage {
        let image = bodyBundle.url(forResource: "menubar", withExtension: "png").flatMap(NSImage.init(contentsOf:))
            ?? NSImage(systemSymbolName: "circle.fill", accessibilityDescription: nil) ?? NSImage()
        image.size = NSSize(width: size, height: size)
        image.isTemplate = true
        image.accessibilityDescription = "Edward"
        return image
    }
}
