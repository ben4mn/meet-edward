import Foundation

// the pure halves of the main window's file picker and microphone, and
// of opening at login. The AppKit halves are MainWindow.swift and
// AppDelegate.swift.

/// What the main window's `NSOpenPanel` allows when the page asks for files
/// (the chat's paperclip: `<input type="file" multiple>`).
public enum OpenPanelPolicy {
    public struct Config: Equatable, Sendable {
        public var canChooseFiles: Bool
        public var canChooseDirectories: Bool
        public var allowsMultiple: Bool
    }

    /// Files only, never a folder (the chat takes files); several at once
    /// when the page's input takes several.
    public static func config(pageAllowsMultiple: Bool, pageAllowsDirectories: Bool) -> Config {
        Config(canChooseFiles: true, canChooseDirectories: false, allowsMultiple: pageAllowsMultiple)
    }
}

/// The main window's answer when a page asks for the microphone or camera.
public enum MediaCapturePolicy {
    public enum Kind: Sendable { case microphone, camera, cameraAndMicrophone }
    public enum Decision: Equatable, Sendable { case grant, deny }

    /// The microphone for Edward's own origin (voice memos and live voice in
    /// the PWA), nothing for any other site, never the camera: nothing in
    /// Edward uses it, so it is never granted silently.
    public static func decide(scheme: String, host: String, kind: Kind, base: URL) -> Decision {
        guard kind == .microphone else { return .deny }
        guard let ownHost = base.host?.lowercased(), let ownScheme = base.scheme?.lowercased() else { return .deny }
        return scheme.lowercased() == ownScheme && host.lowercased() == ownHost ? .grant : .deny
    }
}

/// Open at login through `SMAppService.mainApp` (macOS 13+).
public enum LoginItem {
    /// `SMAppService.Status`, mirrored so the decision is testable.
    public enum Status: Sendable { case notRegistered, enabled, requiresApproval, notFound }
    public enum Action: Sendable { case register, unregister, none }

    public struct Plan: Equatable, Sendable {
        public var action: Action
        /// The setting after reconciling with what macOS says.
        public var want: Bool
        public init(action: Action, want: Bool) { self.action = action; self.want = want }
    }

    /// At launch. The first time (this version's first run) the owner's setting is
    /// applied; after that a login item the owner removed in System Settings stays
    /// removed and the toggle follows, and one switched off there
    /// (`requiresApproval`) is never fought.
    public static func reconcile(want: Bool, status: Status, firstRun: Bool) -> Plan {
        if firstRun { return Plan(action: apply(want: want, status: status), want: want) }
        if want, status == .notRegistered || status == .notFound { return Plan(action: .none, want: false) }
        return Plan(action: want ? .none : apply(want: false, status: status), want: want)
    }

    /// When the owner flips the toggle.
    public static func apply(want: Bool, status: Status) -> Action {
        switch (want, status) {
        case (true, .notRegistered), (true, .notFound): return .register
        case (false, .enabled), (false, .requiresApproval): return .unregister
        default: return .none
        }
    }
}
