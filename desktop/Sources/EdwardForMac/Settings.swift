import AppKit
import EdwardCore
import Foundation

/// Where the owner's Edward answers: the address the web app uses. The app asks
/// for it once and keeps it in defaults (`EdwardBaseURL`); change it from the
/// menu bar. Until then it is this Mac (`ServerAddress.usual`).
enum Settings {
    static let addressKey = "EdwardBaseURL"

    static var hasAddress: Bool { UserDefaults.standard.string(forKey: addressKey).flatMap(ServerAddress.parse) != nil }

    static var baseURL: URL {
        UserDefaults.standard.string(forKey: addressKey).flatMap(ServerAddress.parse) ?? ServerAddress.usual
    }

    static func url(_ path: String) -> URL {
        URL(string: path, relativeTo: baseURL)!.absoluteURL
    }

    static let cookieName = "edward_token"
}

/// The one question the app needs answered: where Edward is.
@MainActor
enum ServerAddressPrompt {
    /// True when an address was given and kept.
    @discardableResult
    static func ask() -> Bool {
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 320, height: 24))
        field.stringValue = Settings.baseURL.absoluteString
        field.placeholderString = "https://edward.example.com"
        var note = "The address you open Edward at in a browser."
        NSApp.activate(ignoringOtherApps: true)
        while true {
            let alert = NSAlert()
            alert.messageText = "Where does your Edward live?"
            alert.informativeText = note
            alert.accessoryView = field
            alert.addButton(withTitle: "Connect")
            alert.addButton(withTitle: "Not now")
            alert.window.initialFirstResponder = field
            guard alert.runModal() == .alertFirstButtonReturn else { return false }
            if let url = ServerAddress.parse(field.stringValue) {
                UserDefaults.standard.set(url.absoluteString, forKey: Settings.addressKey)
                return true
            }
            note = "That isn't an address I can use. Try https://edward.example.com or http://my-mac.local:3000."
        }
    }
}
