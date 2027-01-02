import AppKit
import AVFoundation
import EdwardCore
import os
import ServiceManagement
import SwiftUI

/// Wires the app together: the main window (the PWA), his body, the link to
/// the backend, the system watcher, notifications and the menu-bar item.
@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private var mainWindow: MainWindowController!
    private let scanner = DesktopScanner()
    private var body: BodyController!
    private let link = MiniLink()
    private let system = SystemWatcher()
    private let notifier = Notifier()
    private var statusItem: NSStatusItem!
    private var presence = Presence.unknown
    private let prefs = PrefsStore()
    private var settingsWindow: SettingsWindowController?
    private var settingsBridge: SettingsBridge!
    private var chatPanel: MiniChatPanel?
    private let chat = MiniChatModel()
    private let updater = Updater()
    private let reader = ThoughtReader()
    private var readPanel: ReadAlongPanel?
    private let reporter = PresenceReporter()
    private let place = LocationSharer()
    private var watchPrefs: Any?
    private var updateTimer: Timer?
    private static let log = Logger(subsystem: "com.meet-edward.desktop", category: "app")

    func applicationDidFinishLaunching(_ notification: Notification) {
        // whether macOS kept the Accessibility grant across an update
        // (`log show --predicate 'subsystem == "com.meet-edward.desktop"'`).
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "?"
        let mic: String = {
            switch AVCaptureDevice.authorizationStatus(for: .audio) {
            case .authorized: return "authorized"
            case .denied: return "denied"
            case .restricted: return "restricted"
            default: return "notDetermined"
            }
        }()
        Self.log.notice("launch \(version, privacy: .public): AXIsProcessTrusted=\(DesktopScanner.hasDockAccess, privacy: .public) microphone=\(mic, privacy: .public)")
        LoginItemSync.atLaunch(prefs: prefs)

        // Where his backend answers; asked until it is answered once.
        if !Settings.hasAddress { ServerAddressPrompt.ask() }

        settingsBridge = SettingsBridge(store: prefs, updater: updater, place: place) { [weak self] in self?.body.goHome() }
        mainWindow = MainWindowController(settings: settingsBridge)
        // Opened at login, he comes up quietly: the body and the menu, no window.
        if !LoginItemSync.launchedAtLogin { mainWindow.bringForward() }

        installMainMenu()
        // Once per signing identity: ask to read the Dock, so he can stand on
        // its icons and ride an auto-hidden Dock exactly. An update signed with
        // the same identity (scripts/self-sign.sh) keeps the grant.
        if !DesktopScanner.hasDockAccess, !UserDefaults.standard.bool(forKey: "askedForDockAccess.selfSigned") {
            UserDefaults.standard.set(true, forKey: "askedForDockAccess.selfSigned")
            DesktopScanner.requestDockAccess()
        }

        body = BodyController(scanner: scanner)
        body.onOpenChat = { [weak self] in self?.openMiniChat() }
        body.onAsk = { [weak self] line in
            self?.openMiniChat()
            self?.chat.send(line)
        }
        body.onOpenSettings = { [weak self] in self?.openAllSettings() }
        body.onHide = { [weak self] untilCalled in
            if untilCalled { self?.prefs.prefs.showBody = false } else { self?.system.hide(for: 3600) }
        }
        body.onOpenNote = { [weak self] text, heading, url in self?.openMiniChat(note: text, heading: heading, url: url) }
        // Talking to him is the app's own live voice, in the window (`LiveVoice`).
        body.recentConversation = { [weak self] in self?.chat.recentConversationID }
        body.onTalk = { [weak self] c in self?.mainWindow.talk(in: c) }
        body.onStopTalking = { [weak self] in self?.mainWindow.stopTalking() }
        mainWindow.onTalking = { [weak self] on in
            self?.body.talking = on
            self?.refreshMenu()
        }
        body.thought = { [weak self] in self?.reader.along.latestLine }
        body.onReadAlong = { [weak self] in self?.openReadAlong() }
        body.onPlaced = { [weak self] p in
            // Only where he lives: a setting changed meanwhile stays changed.
            guard let self else { return }
            var now = self.prefs.prefs
            (now.home, now.perch, now.display, now.displayID) = (p.home, p.perch, p.display, p.displayID)
            self.prefs.prefs = now
        }
        body.onUnsaid = { [weak self] notes in
            guard let self else { return }
            let silent = self.prefs.prefs.muted
            Task { for n in notes { _ = await self.notifier.post(title: n.title, body: n.body, timeSensitive: false, url: n.url, silent: silent) } }
        }
        body.start(prefs: prefs.prefs)
        system.bodyDisplay = { [weak self] in self?.scanner.screen?.frame }
        watchPrefs = prefs.$prefs.dropFirst().sink { [weak self] p in
            DispatchQueue.main.async {
                guard let self else { return }
                LoginItemSync.apply(want: p.openAtLogin)
                self.body.update(prefs: p)
                self.place.set(p.shareLocation)
                self.apply(FocusPolicy.decide(self.system.state, prefs: p))
                self.refreshMenu()
            }
        }

        notifier.onOpen = { [weak self] url, text, heading in
            guard let self else { return }
            if let text, !text.isEmpty { self.openMiniChat(note: text, heading: heading, url: url ?? "/today") }
            else { self.mainWindow.bringForward(path: url) }
        }
        notifier.start()

        system.onChange = { [weak self] s in
            guard let self else { return }
            // Locked or asleep: nobody is talking to him, so the mic goes.
            if s.locked || s.asleep { self.mainWindow.stopTalking() }
            self.apply(FocusPolicy.decide(s, prefs: self.prefs.prefs))
            self.refreshMenu()
        }
        system.start()

        reporter.token = { [weak self] in
            return await self?.mainWindow.sessionToken()
        }
        reporter.name = { [weak self] in self?.prefs.prefs.deviceName }
        reporter.locked = { [weak self] in (self?.system.state.locked ?? false) || (self?.system.state.asleep ?? false) }
        reporter.onWelcomeBack = { [weak self] in self?.body.welcomeBack() }
        reporter.start()
        place.token = reporter.token
        place.name = reporter.name
        place.set(prefs.prefs.shareLocation, launch: true)
        updater.token = { [weak self] in
            return await self?.mainWindow.sessionToken()
        }
        reader.token = { [weak self] in
            return await self?.mainWindow.sessionToken()
        }
        reader.onChange = { [weak self] in self?.refreshMenu() }
        chat.token = { [weak self] in
            return await self?.mainWindow.sessionToken()
        }

        // The session: the cookie the main window's web view holds after the owner signs in there.
        link.tokenProvider = { [weak self] in
            return await self?.mainWindow.sessionToken()
        }
        link.onPresence = { [weak self] p in
            guard let self else { return }
            self.presence = p
            self.body.update(presence: p)
            self.reader.thinking = p.mood == "think"
            self.refreshMenu()
        }
        link.onState = { [weak self] _ in self?.refreshMenu() }
        link.onEvent = { [weak self] event in
            guard let self else { return (false, "the app is closing") }
            return await self.perform(event)
        }
        link.start()
        // the updater asks at launch, then every 6 hours and on wake.
        Task { @MainActor in
            await updater.checkIfDue()
            refreshMenu()
        }
        updateTimer = Timer.scheduledTimer(withTimeInterval: 30 * 60, repeats: true) { [weak self] _ in
            Task { @MainActor in
                guard let self else { return }
                await self.updater.checkIfDue()
                self.refreshMenu()
            }
        }
        NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in
                guard let self else { return }
                await self.updater.checkIfDue()
                self.refreshMenu()
            }
        }

        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem.button?.image = EdwardIcon.menuBar()
        statusItem.button?.image?.accessibilityDescription = "Edward"
        let menu = NSMenu()
        menu.delegate = self
        statusItem.menu = menu
        refreshMenu()
        // Left open last time: it is there again, without taking the keyboard.
        if ReadAlongPanel.wasOpen { openReadAlong() }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        mainWindow.bringForward()
        return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    // MARK: the backend's commands

    private func perform(_ event: DesktopEvent) async -> (ok: Bool, detail: String) {
        let decision = FocusPolicy.decide(system.state, prefs: prefs.prefs)
        switch event {
        case .say(_, let line):
            return body.say(line)
        case .walkTo(_, let place, let seconds):
            guard let p = Place(place) else { return (false, "I don't know where \(place) is") }
            return body.go(to: p, seconds: seconds)
        case .pointAt(_, let place):
            guard let p = Place(place) else { return (false, "I don't know where \(place) is") }
            return body.go(to: p, thenPoint: true)
        case .act(_, let moves):
            return body.act(moves)
        case .notify(_, let title, let text, let timeSensitive):
            guard decision.mayNotify else { return (false, "The owner is sharing their screen (or the Mac is asleep); not shown") }
            body.beat("acted")
            return await notifier.post(title: title, body: text, timeSensitive: timeSensitive, silent: prefs.prefs.muted)
        case .notice(let title, let text, let url):
            // A push Edward sent the owner: spoken beside him when he's on screen,
            // else a notification. Never acked.
            if body.speak(notice: title, body: text, url: url) { return (true, "") }
            guard decision.mayNotify else { return (true, "") }
            _ = await notifier.post(title: title, body: text, timeSensitive: false, url: url, silent: prefs.prefs.muted)
            return (true, "")
        case .unknown(let type, _):
            return (false, "this version of Edward for Mac can't \(type) yet")
        case .hello, .mind:
            return (true, "")
        }
    }

    // MARK: the menu-bar item

    func menuNeedsUpdate(_ menu: NSMenu) { refreshMenu() }

    private func refreshMenu() {
        guard let menu = statusItem?.menu else { return }
        menu.removeAllItems()
        let line: String
        switch link.state {
        case .signedOut: line = "Not signed in"
        case .connecting: line = presence.known ? presence.line : "Connecting…"
        case .live, .down: line = presence.line.isEmpty ? "Edward" : presence.line
        }
        let status = NSMenuItem(title: line, action: nil, keyEquivalent: "")
        status.isEnabled = false
        menu.addItem(status)
        // What he is thinking, in his words; a click reads along.
        if presence.mood == "think", let thought = reader.along.latestLine {
            let now = item(Self.short(thought), #selector(readAlong), "")
            now.toolTip = thought
            menu.addItem(now)
        }
        let p = prefs.prefs
        let s = system.state
        if let why = FocusPolicy.hiddenReason(s, prefs: p) {
            let note = NSMenuItem(title: "I'm hidden: \(why)", action: nil, keyEquivalent: "")
            note.isEnabled = false
            menu.addItem(note)
        }
        menu.addItem(.separator())

        // Talking: a sure way to make him stop listening.
        if body.talking {
            let now = NSMenuItem(title: "Listening…", action: nil, keyEquivalent: "")
            now.state = .on
            now.isEnabled = false
            menu.addItem(now)
            menu.addItem(item("Stop listening", #selector(stopListening), ""))
            menu.addItem(.separator())
        }

        // Quick settings
        let shown = FocusPolicy.hiddenReason(s, prefs: p) == nil
        menu.addItem(item(shown ? "Hide Edward" : "Show Edward", #selector(toggleShown), "", on: nil))
        menu.addItem(item("Mute", #selector(toggleMute), "", on: p.muted))
        let hidden = (s.hiddenUntil ?? .distantPast) > Date()
        let quiet = (s.quietUntil ?? .distantPast) > Date()
        if !hidden { menu.addItem(item("Hide for an hour", #selector(toggleHidden), "", on: nil)) }
        menu.addItem(item("Quiet for an hour", #selector(toggleQuiet), "", on: quiet))
        menu.addItem(item("Send Edward home", #selector(sendHome), "", on: nil))
        menu.addItem(item("Edward Settings…", #selector(openSettings), "", on: nil))
        if updater.updateAvailable, let v = updater.release?.version {
            menu.addItem(item("Update to \(v)…", #selector(openSettings), "", on: nil))
        }
        menu.addItem(.separator())
        menu.addItem(item("Read along", #selector(readAlong), "", on: readPanel?.isVisible ?? false))
        menu.addItem(item("Quick chat", #selector(quickChat), "", on: nil))
        menu.addItem(item("Delight me", #selector(delightMe), "", on: nil))
        menu.addItem(item("Open Edward", #selector(openMain), "o", on: nil))
        menu.addItem(.separator())
        if link.state == .signedOut {
            menu.addItem(item("Sign in…", #selector(signIn), "", on: nil))
        }
        menu.addItem(item("Edward's address…", #selector(changeAddress), "", on: nil))
        if !DesktopScanner.hasDockAccess {
            menu.addItem(item("Let Edward see the Dock…", #selector(askForDock), "", on: nil))
        }
        menu.addItem(item("Quit Edward for Mac", #selector(quit), "q", on: nil))
    }

    // MARK: the app's own menus (Settings, and Edit so copy and paste work in the page)

    private func installMainMenu() {
        let main = NSMenu()
        let appItem = NSMenuItem()
        let app = NSMenu()
        app.addItem(withTitle: "About Edward for Mac", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        app.addItem(.separator())
        app.addItem(item("Settings…", #selector(openAllSettings), ","))
        app.addItem(.separator())
        app.addItem(withTitle: "Hide Edward for Mac", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        app.addItem(withTitle: "Quit Edward for Mac", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = app
        main.addItem(appItem)
        let editItem = NSMenuItem()
        let edit = NSMenu(title: "Edit")
        edit.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        edit.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "Z")
        edit.addItem(.separator())
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit
        main.addItem(editItem)
        let windowItem = NSMenuItem()
        let window = NSMenu(title: "Window")
        window.addItem(withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        window.addItem(withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windowItem.submenu = window
        main.addItem(windowItem)
        NSApp.mainMenu = main
        NSApp.windowsMenu = window
    }

    @objc private func openSettings() {
        if settingsWindow == nil {
            settingsWindow = SettingsWindowController(store: prefs, updater: updater, place: place,
                                                      onAllSettings: { [weak self] in self?.openAllSettings() },
                                                      onAddress: { [weak self] in self?.changeAddress() })
        }
        settingsWindow?.show()
    }

    static let allSettings = "/settings?open=mac"

    /// The one real settings page, open at this Mac's own rows. While he and the owner
    /// are talking the window keeps the voice it holds, and the small one opens.
    @objc private func openAllSettings() {
        guard !body.talking else { return openSettings() }
        settingsWindow?.close()
        mainWindow.bringForward(path: Self.allSettings)
    }

    @objc private func sendHome() { body.goHome() }
    @objc private func stopListening() { mainWindow.stopTalking() }
    @objc private func quickChat() { openMiniChat() }
    @objc private func delightMe() { body.delight() }

    // MARK: reading along as he thinks

    @objc private func readAlong() {
        if readPanel?.isVisible == true { readPanel?.dismiss() } else { openReadAlong() }
        refreshMenu()
    }

    private func openReadAlong() {
        if readPanel == nil {
            readPanel = ReadAlongPanel(reader: reader) { [weak self] id in self?.mainWindow.bringForward(path: "/chat?c=\(id)") }
        }
        readPanel?.stepAside(!FocusPolicy.decide(system.state, prefs: prefs.prefs).mayNotify)
        readPanel?.present(beside: body.isShown ? body.anchorFrame : nil)
    }

    /// His body and his thoughts leave the screen together while the owner shares it.
    private func apply(_ d: BodyDecision) {
        body.apply(d)
        readPanel?.stepAside(!d.mayNotify)
    }

    private static func short(_ line: String) -> String {
        guard line.count > 60 else { return line }
        let cut = line.prefix(60)
        return (cut.lastIndex(of: " ").map { String(cut[..<$0]) } ?? String(cut)) + "…"
    }

    // MARK: the little chat beside him

    private func openMiniChat() {
        chat.openFresh()
        showMiniChat()
    }

    /// A note he sent (his bubble or a notification), opened as a chat: his words first.
    private func openMiniChat(note text: String, heading: String?, url: String) {
        chat.open(note: text, heading: heading, url: url)
        showMiniChat()
    }

    private func showMiniChat() {
        if chatPanel == nil {
            let view = MiniChatView(model: chat, onExpand: { [weak self] id in
                guard let self else { return }
                self.chatPanel?.orderOut(nil)
                self.mainWindow.bringForward(path: id.map { "/chat?c=\($0)" } ?? "/chat")
            }, onClose: { [weak self] in self?.chatPanel?.orderOut(nil) },
               onDelight: { [weak self] in self?.chatPanel?.orderOut(nil); self?.body.delight() })
            let host = NSHostingController(rootView: view)
            host.sizingOptions = [.preferredContentSize]
            chatPanel = MiniChatPanel(controller: host)
        }
        guard let panel = chatPanel, let host = panel.contentViewController else { return }
        let size = host.view.fittingSize
        let anchor = body.isShown ? body.anchorFrame : NSRect(x: (NSScreen.main?.visibleFrame.maxX ?? 800) - 200,
                                                              y: NSScreen.main?.visibleFrame.minY ?? 0, width: 100, height: 100)
        let screen = NSScreen.screens.first { $0.frame.intersects(anchor) }?.visibleFrame ?? NSScreen.main?.visibleFrame ?? anchor
        let x = min(max(anchor.midX - size.width / 2, screen.minX + 8), screen.maxX - size.width - 8)
        let y = min(anchor.maxY + 4, screen.maxY - size.height - 8)
        panel.setFrame(NSRect(x: x, y: y, width: size.width, height: max(size.height, 60)), display: true)
        panel.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func item(_ title: String, _ action: Selector, _ key: String, on: Bool?) -> NSMenuItem {
        let i = item(title, action, key)
        if let on { i.state = on ? .on : .off }
        return i
    }

    @objc private func toggleShown() {
        var p = prefs.prefs
        if FocusPolicy.hiddenReason(system.state, prefs: p) == nil {
            p.showBody = false
        } else {
            // Show him whatever the reason. The full-screen and sharing guesses
            // can be wrong (a work Mac's tools), so Show overrides them too.
            let s = system.state
            if s.fullScreenApp || s.screenSharing { p.showAnyway = true }
            p.showBody = true
            system.hide(for: nil)
        }
        prefs.prefs = p
    }

    @objc private func toggleMute() { prefs.prefs.muted.toggle() }

    private func item(_ title: String, _ action: Selector, _ key: String) -> NSMenuItem {
        let i = NSMenuItem(title: title, action: action, keyEquivalent: key)
        i.target = self
        return i
    }

    @objc private func openMain() { mainWindow.bringForward() }
    @objc private func openChat() { mainWindow.bringForward(path: "/chat") }
    @objc private func quit() { NSApp.terminate(nil) }

    @objc private func toggleHidden() {
        let hidden = (system.state.hiddenUntil ?? .distantPast) > Date()
        system.hide(for: hidden ? nil : 3600)
    }

    @objc private func toggleQuiet() {
        let quiet = (system.state.quietUntil ?? .distantPast) > Date()
        system.quiet(for: quiet ? nil : 3600)
    }

    @objc private func askForDock() { DesktopScanner.requestDockAccess() }

    /// Signing in happens in the main window: Edward's own page asks for the password.
    @objc private func signIn() { mainWindow.bringForward(path: "/today") }

    /// Another address: the window and his body's line both move to it.
    @objc private func changeAddress() {
        guard ServerAddressPrompt.ask() else { return }
        mainWindow.bringForward(path: "/today")
        link.start()
        refreshMenu()
    }
}

/// Open at login: `SMAppService.mainApp`, driven by `BodyPrefs.openAtLogin`
/// through `EdwardCore.LoginItem`. Registering shows macOS's own "Login Item
/// Added" notice once; the owner can turn it off there or in Settings.
@MainActor
enum LoginItemSync {
    private static let appliedKey = "openAtLoginApplied"

    /// macOS sets this Apple Event's `keyAELaunchedAsLogInItem` when it opens a login item.
    static var launchedAtLogin: Bool {
        guard let e = NSAppleEventManager.shared().currentAppleEvent else { return false }
        return e.eventID == kAEOpenApplication
            && e.paramDescriptor(forKeyword: keyAEPropData)?.enumCodeValue == keyAELaunchedAsLogInItem
    }

    static var status: LoginItem.Status {
        switch SMAppService.mainApp.status {
        case .enabled: return .enabled
        case .requiresApproval: return .requiresApproval
        case .notFound: return .notFound
        default: return .notRegistered
        }
    }

    static func atLaunch(prefs: PrefsStore) {
        let firstRun = !UserDefaults.standard.bool(forKey: appliedKey)
        let plan = LoginItem.reconcile(want: prefs.prefs.openAtLogin, status: status, firstRun: firstRun)
        perform(plan.action)
        UserDefaults.standard.set(true, forKey: appliedKey)
        if plan.want != prefs.prefs.openAtLogin { prefs.prefs.openAtLogin = plan.want }
    }

    static func apply(want: Bool) { perform(LoginItem.apply(want: want, status: status)) }

    private static func perform(_ action: LoginItem.Action) {
        let log = Logger(subsystem: "com.meet-edward.desktop", category: "login")
        do {
            switch action {
            case .register: try SMAppService.mainApp.register(); log.notice("registered to open at login")
            case .unregister: try SMAppService.mainApp.unregister(); log.notice("no longer opens at login")
            case .none: break
            }
        } catch {
            log.error("open at login: \(error.localizedDescription, privacy: .public)")
        }
    }
}
