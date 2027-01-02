// swift-tools-version:5.10
//
// Edward for Mac: a surface only; Edward lives on the host Mac (docs/architecture/desktop.md).
//
//   EdwardCore     the pure parts, tested on any Mac with the Command Line Tools:
//                  what his body takes, the presence reducer, Dock and window
//                  geometry, the walk planner, the Focus policy, desktop commands.
//   EdwardForMac   the AppKit app: the main window (the PWA in a WKWebView), his
//                  body in a click-through panel, the menu-bar item, notifications.
//
// `swift build` / `swift test` work without Xcode. The signed .app comes from
// project.yml (XcodeGen) on a Mac with Xcode: scripts/build-app.sh.

import PackageDescription

let package = Package(
    name: "EdwardForMac",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "EdwardForMac", targets: ["EdwardForMac"]),
    ],
    targets: [
        .target(name: "EdwardCore"),
        .executableTarget(
            name: "EdwardForMac",
            dependencies: ["EdwardCore"],
            // His body and his menu-bar mark, drawn by frontend/scripts/clay.
            resources: [.copy("Resources/body.html"), .copy("Resources/menubar.png")]
        ),
        .testTarget(name: "EdwardCoreTests", dependencies: ["EdwardCore"]),
    ]
)
