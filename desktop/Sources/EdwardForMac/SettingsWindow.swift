import AppKit
import EdwardCore
import SwiftUI

/// The menu bar's settings, kept small: the version and its
/// update, what a click on him does, this Mac's location, and the address his
/// backend answers at. They work with the backend away; the rest is the
/// settings page in the main window, where the app's own rows stand too (`MacSettings`).
struct SettingsView: View {
    @ObservedObject var store: PrefsStore
    @ObservedObject var updater: Updater
    @ObservedObject var place: LocationSharer
    @AppStorage(Settings.addressKey) var address = ""
    var onAllSettings: () -> Void = {}
    var onAddress: () -> Void = {}

    var body: some View {
        Form {
            VersionSection(updater: updater)
            Section {
                Picker("When you click him", selection: $store.prefs.click) {
                    Text("He asks what you'd like").tag(BodyPrefs.Click.choices)
                    Text("Voice opens").tag(BodyPrefs.Click.talk)
                    Text("The quick chat opens").tag(BodyPrefs.Click.chat)
                }
                Toggle("Share this Mac's location", isOn: $store.prefs.shareLocation)
                if !place.status.isEmpty {
                    Text(place.status).font(.caption).foregroundStyle(.secondary)
                }
            }
            Section {
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Edward's address")
                        Text(address.isEmpty ? ServerAddress.usual.absoluteString : address).font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    Button("Change…", action: onAddress)
                }
            }
            Section {
                Button(action: onAllSettings) {
                    HStack {
                        Text("All settings")
                        Spacer()
                        Image(systemName: "chevron.right").font(.caption.weight(.semibold)).foregroundStyle(.tertiary)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
        .formStyle(.grouped)
        .frame(width: 400)
        .fixedSize(horizontal: false, vertical: true)
        .task { await updater.check() }
    }
}

@MainActor
final class SettingsWindowController: NSWindowController {
    init(store: PrefsStore, updater: Updater, place: LocationSharer, onAllSettings: @escaping () -> Void, onAddress: @escaping () -> Void) {
        let host = NSHostingController(rootView: SettingsView(store: store, updater: updater, place: place, onAllSettings: onAllSettings, onAddress: onAddress))
        host.sizingOptions = [.preferredContentSize]
        let window = NSWindow(contentViewController: host)
        window.title = "Edward Settings"
        window.styleMask = [.titled, .closable]
        window.isReleasedWhenClosed = false
        super.init(window: window)
    }

    required init?(coder: NSCoder) { nil }

    func show() {
        if window?.isVisible != true { window?.center() }
        showWindow(nil)
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }
}

/// Settings → Version: the build you're on, the latest one, what changed, and Update.
struct VersionSection: View {
    @ObservedObject var updater: Updater

    var body: some View {
        Section("Version") {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text("You're on \(updater.installed)")
                    Text(updater.line).font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                switch updater.phase {
                case .checking, .downloading, .installing:
                    ProgressView().controlSize(.small)
                default:
                    if updater.updateAvailable {
                        Button(updater.button) { Task { await updater.install() } }
                            .keyboardShortcut(.defaultAction)
                    } else {
                        Button("Check again") { Task { await updater.check() } }
                    }
                }
            }
            if let log = updater.release?.changelog, !log.isEmpty {
                DisclosureGroup("What's new") {
                    ScrollView {
                    VStack(alignment: .leading, spacing: 10) {
                        ForEach(log) { entry in
                            VStack(alignment: .leading, spacing: 3) {
                                HStack(spacing: 6) {
                                    Text(entry.version).font(.headline)
                                    if entry.version == updater.installed {
                                        Text("installed").font(.caption2).foregroundStyle(.secondary)
                                    } else if AppVersion(entry.version) > AppVersion(updater.installed) {
                                        Text("new").font(.caption2).foregroundStyle(.green)
                                    }
                                }
                                ForEach(entry.notes, id: \.self) { note in
                                    Text("• " + note).font(.callout).fixedSize(horizontal: false, vertical: true)
                                }
                            }
                        }
                    }
                    .padding(.top, 4)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .frame(height: 220)
                }
            }
        }
    }
}
