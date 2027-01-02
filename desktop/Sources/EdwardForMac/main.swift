// Edward for Mac — a surface: his body on the owner's desktop and the app in a
// window. He still lives on the host Mac (docs/architecture/desktop.md).

import AppKit

MainActor.assumeIsolated {
    let app = NSApplication.shared
    var delegate: NSObject & NSApplicationDelegate
    #if DEBUG
    // His body alone, for trying a change out (Lab.swift).
    if let lab = Lab(arguments: CommandLine.arguments) {
        app.setActivationPolicy(.accessory)
        delegate = lab
    } else {
        app.setActivationPolicy(.regular)
        delegate = AppDelegate()
    }
    #else
    app.setActivationPolicy(.regular)
    delegate = AppDelegate()
    #endif
    app.delegate = delegate
    withExtendedLifetime(delegate) { app.run() }
}
