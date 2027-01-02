import AppKit
import EdwardCore

/// His body: a transparent, borderless, non-activating panel above ordinary
/// windows on every Space (never over a full-screen app), just big enough
/// for him. Clicks pass through everywhere but his own body. Drag him and
/// let go: he falls to whatever is below.
final class BodyPanel: NSPanel {
    /// Points per artboard unit at 100%: he stands about 90 pt tall.
    static let baseScale: CGFloat = 0.95
    private(set) var scale: CGFloat = baseScale

    var size: NSSize { NSSize(width: BodyContract.artboardSize.width * scale, height: BodyContract.artboardSize.height * scale) }
    /// The foot point inside the panel, from its bottom-left (Cocoa, y up).
    /// A little under his feet's middle (`outline.below`): the toes of his boots come forward, and the screen's edge would cut them.
    var foot: NSPoint { NSPoint(x: BodyContract.footPoint.x * scale, y: (BodyContract.artboardSize.height - BodyContract.footPoint.y - outline.below) * scale) }

    init() {
        super.init(contentRect: NSRect(origin: .zero, size: NSSize(width: 137, height: 144)),
                   styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        level = .floating
        collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle]
        isMovable = false
        hidesOnDeactivate = false
        becomesKeyOnlyIfNeeded = true
        setScale(1)
    }

    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }

    func setScale(_ s: Double) {
        let footNow = footPoint
        scale = Self.baseScale * CGFloat(s)
        setContentSize(size)
        stand(at: footNow)
    }

    /// Put his feet at `foot` (screen coordinates).
    func stand(at point: NSPoint) {
        setFrameOrigin(NSPoint(x: (point.x - foot.x).rounded(), y: (point.y - foot.y).rounded()))
    }

    var footPoint: NSPoint { NSPoint(x: frame.minX + foot.x, y: frame.minY + foot.y) }

    /// His shape right now, in artboard units; set it whenever he takes another.
    var outline = BodyContract.outline

    /// Him, without the empty artboard around him: inside the panel, and on the screen.
    var bodyRect: NSRect {
        NSRect(x: foot.x - outline.halfWidth * scale, y: foot.y, width: 2 * outline.halfWidth * scale,
               height: (BodyContract.footPoint.y - outline.headTop) * scale)
    }
    var bodyFrame: NSRect { bodyRect.offsetBy(dx: frame.minX, dy: frame.minY) }
}

/// The view that hosts his clay body and takes his clicks, holds and drags.
final class BodyView: NSView {
    var onClick: (_ onAntenna: Bool, _ option: Bool) -> Void = { _, _ in }
    /// The pointer came onto him (the hover hint).
    var onHover: () -> Void = {}
    private var hoverArea: NSTrackingArea?

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let hoverArea { removeTrackingArea(hoverArea) }
        let a = NSTrackingArea(rect: bodyRect, options: [.mouseEnteredAndExited, .activeAlways], owner: self)
        addTrackingArea(a)
        hoverArea = a
    }

    override func mouseEntered(with event: NSEvent) { onHover() }
    var onHold: (TimeInterval) -> Void = { _ in }
    /// From where he was taken hold of, to where the pointer is.
    var onDrag: (NSPoint, NSPoint) -> Void = { _, _ in }
    var onDrop: () -> Void = {}
    private var downAt: NSPoint?
    private var downTime: TimeInterval = 0
    private var dragging = false

    /// Where he is in the panel (`BodyPanel.bodyRect`).
    var bodyRect = NSRect.zero { didSet { if oldValue != bodyRect { updateTrackingAreas() } } }

    override func hitTest(_ point: NSPoint) -> NSView? {
        let p = convert(point, from: superview)
        return bodyRect.contains(p) ? self : nil
    }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    override func mouseDown(with event: NSEvent) {
        downAt = NSEvent.mouseLocation
        downTime = event.timestamp
        dragging = false
    }

    override func mouseDragged(with event: NSEvent) {
        guard let downAt else { return }
        let p = NSEvent.mouseLocation
        if !dragging, hypot(p.x - downAt.x, p.y - downAt.y) < 4 { return }
        dragging = true
        onDrag(downAt, p)
    }

    override func mouseUp(with event: NSEvent) {
        defer { downAt = nil; dragging = false }
        if dragging {
            if let downAt { onDrag(downAt, NSEvent.mouseLocation) } // where he was let go, not the last move before
            onDrop()
            return
        }
        let held = event.timestamp - downTime
        if held >= EasterEggs.holdFor { onHold(held); return }
        let local = convert(event.locationInWindow, from: nil)
        let antenna = local.y > bodyRect.maxY - bodyRect.height * 0.2
        onClick(antenna, event.modifierFlags.contains(.option))
    }
}

/// A line beside him (`screen` say, or a notification spoken), as a small
/// bubble window; clickable when it leads somewhere.
final class SpeechBubble: NSPanel {
    private let headingField = NSTextField(labelWithString: "")
    private let label = NSTextField(wrappingLabelWithString: "")
    private let buttonRow = NSStackView()
    private var hideWork: DispatchWorkItem?
    private var action: (() -> Void)?
    private var buttonActions: [() -> Void] = []
    private let close = NSButton(title: "✕", target: nil, action: nil)
    private var anchor = NSRect.zero
    /// It went: its time was up, or the owner clicked or closed it.
    var onGone: () -> Void = {}
    /// Seconds since the owner last touched this Mac.
    var idle: () -> TimeInterval = { 0 }

    init() {
        super.init(contentRect: NSRect(x: 0, y: 0, width: 260, height: 60), styleMask: [.borderless, .nonactivatingPanel],
                   backing: .buffered, defer: false)
        isOpaque = false
        backgroundColor = .clear
        level = .floating
        collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle]
        let box = ClickView()
        box.material = .popover
        box.state = .active
        box.onClick = { [weak self] in self?.clicked() }
        headingField.font = .boldSystemFont(ofSize: 12)
        label.font = .systemFont(ofSize: 13)
        label.textColor = .labelColor
        label.maximumNumberOfLines = 5
        buttonRow.orientation = .horizontal
        buttonRow.spacing = 6
        close.isBordered = false
        close.font = .systemFont(ofSize: 11, weight: .medium)
        close.contentTintColor = .secondaryLabelColor
        close.target = self
        close.action = #selector(closed)
        close.toolTip = "Dismiss"
        close.setAccessibilityLabel("Dismiss")
        close.translatesAutoresizingMaskIntoConstraints = false
        let stack = NSStackView(views: [headingField, label, buttonRow])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 2
        stack.translatesAutoresizingMaskIntoConstraints = false
        stack.setCustomSpacing(8, after: label)
        box.addSubview(stack)
        box.addSubview(close)
        NSLayoutConstraint.activate([
            close.trailingAnchor.constraint(equalTo: box.trailingAnchor, constant: -7),
            close.topAnchor.constraint(equalTo: box.topAnchor, constant: 5),
            stack.leadingAnchor.constraint(equalTo: box.leadingAnchor, constant: 12),
            stack.trailingAnchor.constraint(equalTo: box.trailingAnchor, constant: -12),
            stack.topAnchor.constraint(equalTo: box.topAnchor, constant: 8),
            stack.bottomAnchor.constraint(equalTo: box.bottomAnchor, constant: -8 - Self.tail),
        ])
        contentView = box
    }

    private static let tail: CGFloat = 8

    private final class ClickView: NSVisualEffectView {
        var onClick: () -> Void = {}
        override func mouseUp(with event: NSEvent) { onClick() }
        override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    }

    private func clicked() {
        let a = action
        gone()
        a?()
    }

    @objc private func closed() { gone() }

    private func gone() {
        hideWork?.cancel()
        orderOut(nil)
        onGone()
    }

    /// Its time is up, unless the owner is reading it (the pointer is on it) or isn't
    /// at the Mac: then it waits for them, and a little longer.
    private func expire(waited: Bool = false) {
        let away = idle() > 20
        if away || frame.contains(NSEvent.mouseLocation) {
            arm(1.5) { [weak self] in self?.expire(waited: waited || away) }
        } else if waited {
            arm(8) { [weak self] in self?.expire() }
        } else {
            gone()
        }
    }

    private func arm(_ seconds: TimeInterval, _ then: @escaping () -> Void) {
        hideWork?.cancel()
        let work = DispatchWorkItem(block: then)
        hideWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: work)
    }

    /// Another note came while this one is up.
    func retitle(_ heading: String) {
        if !headingField.isHidden { headingField.stringValue = heading }
    }

    /// He moved: the bubble goes with him.
    func follow(_ a: NSRect) {
        anchor = a
        guard isVisible else { return }
        setFrameOrigin(spot(for: frame.size))
        shape()
    }

    /// A rounded box with a tail that points at him, also when the edge of the
    /// screen keeps the box from being centred over him.
    private var shaped: (NSSize, CGFloat)?
    private func shape() {
        let size = frame.size, t = Self.tail
        let at = min(max(anchor.midX - frame.minX, 24), size.width - 24).rounded()
        if let s = shaped, s.0 == size, s.1 == at { return }
        shaped = (size, at)
        (contentView as? NSVisualEffectView)?.maskImage = NSImage(size: size, flipped: false) { _ in
            let path = NSBezierPath(roundedRect: NSRect(x: 0, y: t, width: size.width, height: size.height - t), xRadius: 12, yRadius: 12)
            path.move(to: NSPoint(x: at - t, y: t + 1))
            path.line(to: NSPoint(x: at, y: 0))
            path.line(to: NSPoint(x: at + t, y: t + 1))
            path.close()
            NSColor.black.setFill()
            path.fill()
            return true
        }
        invalidateShadow()
    }

    private func spot(for size: NSSize) -> NSPoint {
        let screen = NSScreen.screens.first { $0.frame.contains(NSPoint(x: anchor.midX, y: anchor.midY)) }?.visibleFrame ?? anchor
        return NSPoint(x: min(max(anchor.midX - size.width / 2, screen.minX + 8), screen.maxX - size.width - 8).rounded(),
                       y: min(anchor.maxY + 3, screen.maxY - size.height - 4).rounded())
    }

    @objc private func pressed(_ sender: NSButton) {
        guard buttonActions.indices.contains(sender.tag) else { return }
        let a = buttonActions[sender.tag]
        gone()
        a()
    }

    /// A line beside him. `buttons` turn it into a little question (the
    /// first is the default); `onClick` makes the whole bubble a link.
    func say(_ line: String, heading: String? = nil, above anchor: NSRect, seconds: TimeInterval? = nil,
             buttons: [(String, () -> Void)] = [], onClick: (() -> Void)? = nil) {
        action = onClick
        self.anchor = anchor
        close.isHidden = onClick == nil
        ignoresMouseEvents = onClick == nil && buttons.isEmpty
        buttonRow.arrangedSubviews.forEach { $0.removeFromSuperview() }
        buttonActions = buttons.map(\.1)
        for (i, b) in buttons.enumerated() {
            let button = NSButton(title: b.0, target: self, action: #selector(pressed(_:)))
            button.bezelStyle = .rounded
            button.controlSize = .small
            button.tag = i
            if i == 0 { button.keyEquivalent = "\r" }
            buttonRow.addArrangedSubview(button)
        }
        buttonRow.isHidden = buttons.isEmpty
        headingField.stringValue = heading ?? ""
        headingField.isHidden = (heading ?? "").isEmpty
        label.stringValue = line
        label.preferredMaxLayoutWidth = 236
        let buttonsW = buttonRow.isHidden ? 0 : buttonRow.fittingSize.width
        let textH = label.intrinsicContentSize.height + (headingField.isHidden ? 0 : headingField.intrinsicContentSize.height + 2)
            + (buttonRow.isHidden ? 0 : buttonRow.fittingSize.height + 8)
        let room: CGFloat = onClick == nil ? 0 : 16 // the ✕
        let w = min(300, max(90, max(label.intrinsicContentSize.width, headingField.intrinsicContentSize.width + room, buttonsW) + 24
                                 + (headingField.isHidden ? room : 0)))
        let h = textH + 16 + Self.tail
        setFrame(NSRect(origin: spot(for: NSSize(width: w, height: h)), size: NSSize(width: w, height: h)), display: true)
        shape()
        orderFrontRegardless()
        let base = seconds ?? max(3, Double(line.count) * 0.07)
        let lingers = onClick != nil || !buttons.isEmpty
        arm(lingers ? max(base, 12) : base) { [weak self] in self?.expire() }
    }
}

/// Edward's body on the desktop: drives his clay from his
/// presence, the owner's settings and the system's state, and walks him between
/// surfaces.
@MainActor
final class BodyController {
    let panel = BodyPanel()
    private let bubble = SpeechBubble()
    private let clay = ClayBody()
    private let scanner: DesktopScanner
    private var prefs = BodyPrefs()
    private var timer: Timer?
    private var eggs = EasterEggs()
    private var settleWork: DispatchWorkItem?
    private weak var bodyView: BodyView?

    private var presence = Presence.unknown
    private var decision = FocusPolicy.decide(SystemState())
    private var surfaceID = "floor"
    private var x: CGFloat = 0
    private var y: CGFloat = 0
    private var steps: [Step] = []
    private var fallVelocity: CGFloat = 0
    private var facingLeft = false
    private var locomotion = "idle"
    private var lastTick = Date()
    private var arrived: (() -> Void)?
    private var nextWander: Date?
    /// The height his shelf moved to (the Dock sliding): he glides there.
    private var rideToY: CGFloat?
    /// The owner has hold of him; where his feet are from the pointer.
    private var held = false
    private var grab = NSPoint.zero
    /// Away from home for a reason that ends (a command, a ledge that went, a
    /// walk cut short), and since when: he goes home after `Roam.returnAfter`.
    private var errand = false
    private var awaySince: Date?
    /// How long he stays out this time, and until when he wanders.
    private var stay = Roam.returnAfter
    private var wanderUntil: Date?
    private var nextLeg = Date()
    /// The window the owner put him on, and how far along it.
    private var placedOn: (id: String, along: CGFloat)?
    /// Where the window he stands on was, so he goes along when it is moved.
    private var ledgeX: CGFloat?
    /// His display as he last knew it: another one, or another size, means a new spot.
    private var livedOn: Display?
    private var gaze = "none"
    private var pointing = false
    private var nextGlance = Date()
    /// Where the owner's pointer is (the lab pretends).
    var pointer: () -> NSPoint = { NSEvent.mouseLocation }
    private var pointerSince: Date?
    private(set) var hovering = false

    /// The owner put him somewhere: his settings, with the new home.
    var onPlaced: (BodyPrefs) -> Void = { _ in }
    /// Notes he couldn't say after all (he was hidden first): show them as notifications.
    var onUnsaid: ([Note]) -> Void = { _ in }

    var onOpenChat: () -> Void = {}
    /// Open the app's live voice, on the quick chat's conversation when it carries on (`LiveVoice`).
    var onTalk: (_ conversation: String?) -> Void = { _ in }
    var onStopTalking: () -> Void = {}
    /// The app's live voice is up with the microphone on: he listens, stays
    /// where he is, and a click ends it.
    var talking = false {
        didSet {
            guard talking != oldValue else { return }
            showMood()
            bodyView?.toolTip = LiveVoice.hoverHint(live: talking, click: prefs.click)
        }
    }
    /// The quick chat's conversation when it carries on: voice continues it.
    var recentConversation: () -> String? = { nil }
    /// A spoken note was clicked: open it as a chat (its text, heading, link).
    var onOpenNote: (String, String?, String) -> Void = { _, _, _ in }

    init(scanner: DesktopScanner) {
        self.scanner = scanner
        let host = BodyView(frame: NSRect(origin: .zero, size: panel.size))
        host.autoresizingMask = [.width, .height]
        let view = clay.view
        clay.onOutline = { [weak self] shape in
            guard let self else { return }
            self.panel.outline = shape ?? BodyContract.outline
            self.place()
        }
        view.frame = host.bounds
        view.autoresizingMask = [.width, .height]
        host.addSubview(view)
        host.onClick = { [weak self] antenna, option in self?.clicked(antenna: antenna, option: option) }
        host.onHover = { [weak self] in self?.hovered() }
        bodyView = host
        host.onHold = { [weak self] d in if let p = self?.eggs.hold(duration: d) { self?.react(p) } }
        host.onDrag = { [weak self] a, b in self?.drag(from: a, to: b) }
        host.onDrop = { [weak self] in self?.drop() }
        panel.contentView = host
        bubble.idle = {
            CGEventType(rawValue: ~0).map { CGEventSource.secondsSinceLastEventType(.combinedSessionState, eventType: $0) } ?? 0
        }
        bubble.onGone = { [weak self] in self?.saying = nil }
        offering.onPick = { [weak self] p in self?.picked(p) }
        offering.onGone = { [weak self] in
            self?.look("none")
            self?.sayNext()
        }
        offering.onLook = { [weak self] side in
            guard let self else { return }
            // He is mirrored when he faces left.
            self.look(side == 0 ? "up" : (side < 0) != self.facingLeft ? "left" : "right")
        }
    }

    /// His latest line while a wake runs, and the panel that shows them all.
    var thought: () -> String? = { nil }
    var onReadAlong: () -> Void = {}

    /// While he talks, the pointer on him says how to stop (a tooltip alone
    /// may not show over another app's window).
    private func hovered() {
        // Thinking: pointing at him shows the thought, and a click on it reads along.
        if !talking, presence.mood == "think", !bubble.isVisible, !offering.isOpen, decision.visible, let line = thought() {
            answer(line, heading: "Thinking") { [weak self] in self?.onReadAlong() }
            return
        }
        guard talking, !bubble.isVisible, decision.visible else { return }
        answer("Click to stop", seconds: 2)
    }

    func start(prefs: BodyPrefs) {
        self.prefs = prefs
        bodyView?.toolTip = LiveVoice.hoverHint(live: talking, click: prefs.click)
        live(on: prefs)
        panel.setScale(prefs.size)
        livedOn = scanner.screen
        let home = homeSpot()
        surfaceID = home.surface.id
        x = home.x
        y = home.surface.y
        clay.set("live", prefs.idleLife)
        place()
        apply(decision)
        timer = Timer.scheduledTimer(withTimeInterval: 1.0 / 60, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.tick() }
        }
        // The Dock can slide up and down at any moment: watch it twice a second.
        Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.rescan() }
        }
        // A resolution change, or a display plugged or unplugged: his band moves with it.
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil,
                                               queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.displaysChanged() }
        }
    }

    private func live(on p: BodyPrefs) {
        scanner.display = p.display
        scanner.displayID = p.displayID
        scanner.scan()
    }

    /// A display came, went or changed size (sleep and wake do it too): if his
    /// is another one now, or another size, he is at his spot there at once.
    /// Not a walk of his: it happens in a Focus and while hidden as well.
    func displaysChanged() {
        scanner.scan()
        guard !held, let now = scanner.screen, now.id != livedOn?.id || now.frame != livedOn?.frame else { return }
        appear()
    }

    /// Be at home now, with a small drop onto it.
    private func appear() {
        livedOn = scanner.screen
        let home = homeSpot()
        surfaceID = home.surface.id
        ledgeX = nil
        rideToY = nil
        errand = false
        x = home.x
        fallVelocity = 0
        arrived = { [weak self] in self?.settle() }
        let drop: CGFloat = decision.visible && !decision.reducedMotion ? 70 : 0
        y = home.surface.y + drop
        steps = [.fall(toY: home.surface.y, atX: home.x)]
        place()
    }

    // MARK: settings

    func update(prefs p: BodyPrefs) {
        let old = prefs
        prefs = p
        bodyView?.toolTip = LiveVoice.hoverHint(live: talking, click: p.click)
        if old.size != p.size { panel.setScale(p.size); place() }
        clay.set("live", p.idleLife) // off: no small moments of his own
        if p.home != .placed { placedOn = nil }
        if old.display != p.display || old.displayID != p.displayID {
            live(on: p)
            if scanner.screen?.id != livedOn?.id { appear() } else { goHome() }
        } else if old.home != p.home || old.perch != p.perch || old.roam != p.roam {
            goHome()
        }
        if p.movement == .explore, nextWander == nil { scheduleWander() }
        if p.movement != .explore { nextWander = nil }
        if p.movement == .stayHome, old.movement != .stayHome { goHome() }
    }

    func goHome() {
        scanner.scan()
        walk(to: homeSpot()) { [weak self] in self?.settle() }
    }

    // MARK: inputs

    /// His presence's mood. With the microphone on he listens, unless the backend says he thinks or speaks.
    private func showMood() {
        let mood = talking && !["think", "speak"].contains(presence.mood) ? "listen" : presence.mood
        clay.set("mood", BodyContract.index(mood, in: BodyContract.moods))
    }

    func update(presence p: Presence) {
        let old = presence.mood
        presence = p
        showMood()
        clay.set("handsDown", p.handsDown)
        clay.wear(p.wearing)
        clay.face(p.face)
        guard old != p.mood, !talking else { return }
        // His body shows the change by itself; he only walks when the place changes.
        if decision.mayMove, Placement.target(for: old, prefs: prefs) != Placement.target(for: p.mood, prefs: prefs) {
            goWhereTheMoodSays()
        }
    }

    func apply(_ d: BodyDecision) {
        decision = d
        if d.visible { panel.orderFrontRegardless() } else { panel.orderOut(nil); bubble.orderOut(nil); offering.dismiss() }
        if !d.running { clay.pause() } else if d.visible { clay.play() }
        if !d.mayMove { halt() }
        if !d.visible { unsaid() }
    }

    /// He may not move any more (a Focus, hidden, locked): stand where he is.
    /// In the air he still comes down; he finishes the errand later.
    private func halt() {
        guard !held, let step = steps.first else { return }
        errand = true
        arrived = { [weak self] in self?.settle() }
        switch step {
        case .fall:
            steps = [step]
        case .climb:
            let below = Desktop.landing(x: x, below: y, on: scanner.surfaces) ?? homeSpot().surface
            surfaceID = below.id
            steps = [.fall(toY: below.y, atX: x)]
        case .walk, .hop:
            steps = []
            arrived = nil
            settle()
        }
    }

    var isShown: Bool { decision.visible }

    func beat(_ name: String) {
        clay.fire(name)
    }

    func blink() { clay.fire("blink") }

    /// The owner is back at this Mac after a while away: a wave hello.
    func welcomeBack() {
        guard decision.visible, decision.mayMove, steps.isEmpty else { return }
        beat("wave")
    }

    var anchorFrame: NSRect { panel.bodyFrame }

    // MARK: clicks and easter eggs

    private func clicked(antenna: Bool, option: Bool) {
        let now = ProcessInfo.processInfo.systemUptime
        // Talking: a click is "stop", at once.
        if talking {
            settleWork?.cancel()
            onStopTalking()
            return
        }
        // His choices are up: another click puts them away.
        if offering.isOpen { offering.dismiss(); return }
        let one = prefs.click.poke
        if let p = eggs.click(at: now, onAntenna: antenna, option: option, enabled: prefs.easterEggs, one: one) {
            settleWork?.cancel()
            react(p)
            return
        }
        settleWork?.cancel()
        let work = DispatchWorkItem { [weak self] in
            guard let self, let p = self.eggs.settle(at: ProcessInfo.processInfo.systemUptime, one: one) else { return }
            self.react(p)
        }
        settleWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + EasterEggs.settleAfter + 0.02, execute: work)
    }

    /// How long the owner has been away, as the bubble sees it (the lab sets it).
    func pretendIdle(_ s: TimeInterval) { bubble.idle = { s } }
    var bubbleShown: Bool { bubble.isVisible }
    func poke(_ p: Poke) { react(p) }
    /// What the last click meant (the lab reads it).
    private(set) var lastPoke: Poke?

    private func react(_ p: Poke) {
        lastPoke = p
        switch p {
        case .openChat:
            beat("perk")
            onOpenChat()
        case .choices:
            beat("perk")
            offer()
        case .talk:
            beat("perk")
            onTalk(recentConversation())
        case .giggle:
            beat("joyhop")
        case .ask:
            beat("perk")
            answer("Need something, or just here for a bit of fun?",
                       buttons: [("Delight me", { [weak self] in self?.delight() }),
                                 ("I need something", { [weak self] in self?.onOpenChat() })])
        case .line(let text):
            beat("nod")
            if decision.maySpeak { answer(text) }
        case .dizzy:
            beat("wince")
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.7) { [weak self] in self?.beat("wiggle") }
            if decision.maySpeak { answer("Whoa. Everything's spinning.") }
        case .boop:
            beat("flick")
            clay.fire("blink")
        case .wave:
            beat("wave")
        case .stretch:
            beat("stretch")
        }
    }

    /// The settings window, and out of the way for a while (the menu bar brings him back).
    var onOpenSettings: () -> Void = {}
    var onHide: (_ untilCalled: Bool) -> Void = { _ in }
    /// A line the owner typed straight away.
    var onAsk: (String) -> Void = { _ in }
    private let offering = OfferPanel()
    var offerOpen: Bool { offering.isOpen }
    var offerTakesKeys: Bool { get { offering.takesKeys } set { offering.takesKeys = newValue } }

    /// What one click offers (`OfferPanel`). The microphone waits for "Talk to me".
    private func offer() {
        // Something he was saying waits until the owner has chosen.
        if let n = saying { waiting.insert(n, at: 0); saying = nil }
        bubble.orderOut(nil)
        look("up")
        offering.present(above: panel.bodyFrame, asking: recentConversation() == nil ? "Ask me anything" : "Carry on where we were",
                         still: decision.reducedMotion)
    }

    private func picked(_ p: OfferPanel.Pick) {
        switch p {
        case .talk: react(.talk)
        case .settings: onOpenSettings()
        case .chat(let line):
            let text = line.trimmingCharacters(in: .whitespacesAndNewlines)
            if text.isEmpty { onOpenChat() } else { beat("nod"); onAsk(text) }
        case .hide(let untilCalled):
            beat("wave")
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.4) { [weak self] in self?.onHide(untilCalled) }
        }
    }

    // MARK: delight

    private var delights = Delights()

    func delight() {
        let d = delights.next(rand: Double.random(in: 0...1))
        let more: [(String, () -> Void)] = [("Another!", { [weak self] in self?.delight() }),
                                            ("Ask me something", { [weak self] in self?.onOpenChat() })]
        switch d.kind {
        case .joke(let setup, let punchline):
            beat("perk")
            answer(setup, seconds: 3)
            DispatchQueue.main.asyncAfter(deadline: .now() + 2.4) { [weak self] in
                guard let self else { return }
                self.beat("joyhop")
                self.answer(punchline, buttons: more)
            }
        case .trick(let moves, let line):
            play(moves)
            let end = (moves.last?.at ?? 0) + 0.9
            DispatchQueue.main.asyncAfter(deadline: .now() + end) { [weak self] in
                guard let self else { return }
                self.answer(line ?? "Ta-da!", buttons: more)
            }
        }
    }

    private func perform(move: String) {
        switch move {
        case "spin":
            clay.fire("spin")
        case "lap":
            guard decision.mayMove, steps.isEmpty, let here = scanner.surface(id: surfaceID) else { beat("wiggle"); return }
            let start = x
            let out = here.clamp(x - 140, margin: 20)
            walk(to: Spot(surface: here, x: out)) { [weak self] in
                self?.walk(to: Spot(surface: here, x: start)) { [weak self] in self?.settle() }
            }
        default:
            beat(move)
        }
    }

    // MARK: commands from the backend

    /// A line or a notification of his, waiting for its turn in the bubble.
    struct Note {
        var title: String
        var body: String
        /// Where a click goes; nil for a line he just says.
        var url: String?
    }

    private var waiting: [Note] = []
    /// The one in the bubble now.
    private var saying: Note?

    func say(_ line: String) -> (ok: Bool, detail: String) {
        guard decision.visible else { return (false, "I am hidden right now (full screen, sharing, or the owner hid me)") }
        guard decision.maySpeak else { return (false, "The owner is in a Focus; I stay quiet") }
        waiting.append(Note(title: "", body: line, url: nil))
        sayNext()
        return (true, saying == nil ? "after what I'm saying now" : "")
    }

    /// A notification Edward sent the owner, spoken beside him; a click opens it.
    func speak(notice title: String, body: String, url: String) -> Bool {
        guard decision.visible, decision.maySpeak, prefs.noticesAsBubbles else { return false }
        waiting.append(Note(title: body.isEmpty ? "" : title, body: body.isEmpty ? title : body, url: url))
        if let n = saying { bubble.retitle(heading(n)) }
        sayNext()
        return true
    }

    private func heading(_ n: Note) -> String {
        [n.title, waiting.isEmpty ? "" : "\(waiting.count) more"].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// One at a time: a second note never wipes out the first, and none talks
    /// over a voice turn or while the owner has hold of him.
    private func sayNext() {
        guard saying == nil, !waiting.isEmpty, !bubble.isVisible, !offering.isOpen, !talking, !held, decision.visible, decision.maySpeak else { return }
        let n = waiting.removeFirst()
        saying = n
        guard let url = n.url else {
            beat("nod")
            bubble.say(n.body, above: panel.bodyFrame)
            return
        }
        beat("acted")
        bubble.say(n.body, heading: heading(n), above: panel.bodyFrame) { [weak self] in
            self?.onOpenNote(n.body, n.title.isEmpty ? nil : n.title, url)
        }
    }

    /// Something the owner asked for takes the bubble; a note it covers is said again after.
    private func answer(_ line: String, heading: String? = nil, seconds: TimeInterval? = nil,
                        buttons: [(String, () -> Void)] = [], onClick: (() -> Void)? = nil) {
        if let n = saying { waiting.insert(n, at: 0); saying = nil }
        offering.dismiss()
        bubble.say(line, heading: heading, above: panel.bodyFrame, seconds: seconds, buttons: buttons, onClick: onClick)
    }

    /// Hidden with notes unsaid: they go out as notifications.
    private func unsaid() {
        if let n = saying { waiting.insert(n, at: 0); saying = nil }
        guard decision.mayNotify, !waiting.isEmpty else { return }
        let notes = waiting
        waiting = []
        onUnsaid(notes)
    }

    /// A performance of his own choosing.
    func act(_ line: String) -> (ok: Bool, detail: String) {
        guard decision.visible else { return (false, "I am hidden right now") }
        guard decision.mayMove else { return (false, "The owner is in a Focus; I stay still") }
        guard !talking, !held else { return (false, "The owner has my attention right now") }
        let p = Moves.plan(line)
        guard !p.moves.isEmpty else { return (false, "my moves are \(Moves.known.joined(separator: ", "))") }
        play(p.moves)
        return (true, p.unknown.isEmpty ? "" : "I don't know the move \(p.unknown.joined(separator: ", "))")
    }

    private func play(_ moves: [Delight.Move]) {
        for m in moves {
            DispatchQueue.main.asyncAfter(deadline: .now() + m.at) { [weak self] in self?.perform(move: m.beat) }
        }
    }

    /// Where he is, for the answer to a command: so Edward knows it is the owner's choice.
    private var whereabouts: String {
        guard prefs.home == .placed, let perch = prefs.perch, let screen = scanner.screen else { return "" }
        return "The owner put me on \(perch.words) of \(screen.name); I go back there after"
    }

    func go(to place: Place, thenPoint: Bool = false, seconds: Double? = nil) -> (ok: Bool, detail: String) {
        guard decision.visible else { return (false, "I am hidden right now") }
        guard decision.mayMove else { return (false, "The owner is in a Focus; I stay put") }
        guard !held else { return (false, "The owner has hold of me") }
        scanner.scan()
        let long = Roam.stay(seconds: seconds, wandering: place == .wander, stayHome: prefs.movement == .stayHome)
        if place == .wander {
            guard strollOn() else { return (false, "there's nowhere to wander") }
            wanderUntil = Date().addingTimeInterval(long)
            return (true, whereabouts)
        }
        guard let spot = spot(for: place) else {
            if case .dockItem(let name) = place { return (false, "\(name) isn't in the Dock (or I can't see the Dock)") }
            return (false, "there's nowhere to stand there")
        }
        walk(to: spot, free: true) { [weak self] in
            guard let self else { return }
            if thenPoint {
                self.pointing = true
                self.look(spot.surface.kind == .dock ? "down" : "up")
                self.beat("wave")
                DispatchQueue.main.asyncAfter(deadline: .now() + 2) { self.pointing = false }
            }
        }
        stay = long
        return (true, whereabouts)
    }

    // MARK: where he goes

    private func homeSpot() -> Spot {
        let floor = scanner.floor ?? Surface(id: "floor", kind: .floor, y: 0, minX: 0, maxX: 1000)
        if let on = placedOn, let s = scanner.wholeLedge(id: on.id) {
            let at = s.clamp(s.minX + on.along, margin: Roam.margin)
            if floor.contains(x: at) { return Spot(surface: s, x: at) }
        }
        return prefs.homeSpot(dock: scanner.dock, floor: floor, band: scanner.dockBand, visible: scanner.screen?.visible, inset: bodyHalf)
    }

    /// Half his body's width.
    private var bodyHalf: CGFloat { panel.bodyRect.width / 2 }

    private func surface(_ id: String) -> Surface? { scanner.surface(id: id) ?? scanner.wholeLedge(id: id) }

    // MARK: his band (30 % of his display unless the owner widens it; around his home)

    /// The x-range he uses on his own, on the display he lives on.
    private var band: ClosedRange<CGFloat> {
        guard let screen = scanner.screen else { return -CGFloat.greatestFiniteMagnitude...CGFloat.greatestFiniteMagnitude }
        return Roam.band(around: homeSpot().x, frame: screen.frame, visible: screen.visible, fraction: prefs.roam)
    }

    /// The surfaces he may use on his own: cut to the band, none that would put his head in the menu bar.
    private var ownSurfaces: [Surface] {
        Roam.surfaces(scanner.surfaces, band: band, ceiling: scanner.screen?.visible.maxY,
                      headroom: panel.size.height - panel.foot.y)
    }

    /// The front window's ledge where it is in his band, if it is.
    private var ownFrontWindow: Surface? {
        ownSurfaces.first { if case .window = $0.kind { return true } else { return false } }
    }

    private func spot(for place: Place) -> Spot? {
        let screen = scanner.screen?.visible ?? .zero
        let ground = scanner.dock ?? scanner.floor
        switch place {
        case .home: return homeSpot()
        case .wander: return nil // legs of its own (strollOn)
        case .window: return scanner.frontWindow.map { Spot(surface: $0, x: $0.maxX - 60) }
        case .left: return ground.map { Spot(surface: $0, x: $0.minX + 40) }
        case .center: return ground.map { Spot(surface: $0, x: screen.midX) }
        case .right: return ground.map { Spot(surface: $0, x: $0.maxX - 40) }
        case .menubar: return ground.map { Spot(surface: $0, x: screen.maxX - 120) }
        case .dockItem(let name):
            guard let dock = scanner.dock, let x = scanner.dockX(app: name) else { return nil }
            return Spot(surface: dock, x: x)
        }
    }

    private func goWhereTheMoodSays() {
        scanner.scan()
        let target: Spot?
        let floor = scanner.floor ?? homeSpot().surface
        switch Placement.target(for: presence.mood, prefs: prefs) {
        case .home: target = homeSpot()
        // His own moves stay in his band: the Dock's part nearest its middle, the front window's ledge there.
        case .dockCenter: target = spot(for: .center).map { Roam.keep($0, band: band, floor: floor) }
        case .frontWindow: target = ownFrontWindow.map { Spot(surface: $0, x: $0.maxX - Roam.margin) } ?? homeSpot()
        }
        guard let target else { return }
        walk(to: target) { [weak self] in self?.settle() }
    }

    private func scheduleWander() {
        nextWander = Placement.wanderDelay(prefs: prefs, rand: Double.random(in: 0...1)).map { Date().addingTimeInterval($0) }
    }

    /// Explore: a stroll to a window ledge or along the Dock, then home again later.
    func wander() {
        scheduleWander()
        guard decision.mayMove, steps.isEmpty, !talking, ["idle", "sleepy"].contains(presence.mood) else { return }
        scanner.scan()
        let own = ownSurfaces
        var options = own.filter { $0.kind == .dock || $0.kind == .floor }
        if prefs.standOnWindows { options += own.filter { if case .window = $0.kind { return true } else { return false } } }
        guard let spot = Roam.wanderSpot(options: options, band: band, pick: Double.random(in: 0..<1),
                                         along: Double.random(in: 0...1)) else { return }
        walk(to: spot) { [weak self] in
            self?.settle()
            DispatchQueue.main.asyncAfter(deadline: .now() + 45) { [weak self] in
                guard let self, self.steps.isEmpty, self.prefs.movement == .explore else { return }
                self.goHome()
            }
        }
    }

    /// One leg of a wander Edward chose: somewhere on his whole display, not
    /// only near home. The owner's place for him doesn't change by it.
    private func strollOn() -> Bool {
        guard let screen = scanner.screen else { return false }
        let all = screen.visible.minX...screen.visible.maxX
        let options = Roam.surfaces(scanner.surfaces, band: all, ceiling: screen.visible.maxY, headroom: panel.size.height - panel.foot.y)
            .filter { if case .window = $0.kind { return prefs.standOnWindows } else { return true } }
        guard let spot = Roam.wanderSpot(options: options, band: all, pick: Double.random(in: 0..<1), along: Double.random(in: 0...1)) else { return false }
        let until = wanderUntil
        walk(to: spot, free: true) { [weak self] in
            self?.settle()
            self?.nextLeg = Date().addingTimeInterval(Roam.pause(rand: Double.random(in: 0...1)))
        }
        wanderUntil = until
        return true
    }

    private func settle() {
        let onWindow: Bool = { surfaceID.hasPrefix("window:") }()
        setLocomotion(Placement.restingLocomotion(for: presence.mood, onWindow: onWindow))
    }

    /// `free`: an explicit command from the backend may
    /// leave his band; everything else plans inside it.
    private func walk(to spot: Spot, free: Bool = false, then: (() -> Void)? = nil) {
        guard !held else { return }
        let here = surface(surfaceID) ?? homeSpot().surface
        let from = Spot(surface: here, x: x)
        steps = free ? Walker.plan(from: from, to: spot) : Roam.plan(from: from, to: spot, band: band)
        errand = free
        awaySince = nil
        stay = Roam.returnAfter
        wanderUntil = nil
        ledgeX = nil
        arrived = then
        if steps.isEmpty { then?() }
    }

    // MARK: motion

    private func setLocomotion(_ l: String) {
        guard l != locomotion else { return }
        if locomotion == "fall" && l != "fall" { beat("land") }
        locomotion = l
        clay.set("locomotion", BodyContract.index(l, in: BodyContract.locomotions))
    }

    private func place() {
        panel.stand(at: NSPoint(x: x, y: y))
        bubble.follow(panel.bodyFrame)
        if offering.isOpen { offering.follow(panel.bodyFrame) }
        bodyView?.bodyRect = panel.bodyRect
        if let host = panel.contentView {
            host.wantsLayer = true
            host.layer?.sublayerTransform = facingLeft
                ? CATransform3DConcat(CATransform3DMakeScale(-1, 1, 1), CATransform3DMakeTranslation(host.bounds.width, 0, 0))
                : CATransform3DIdentity
        }
    }

    private func rescan() {
        sayNext()
        guard decision.visible, !held, steps.isEmpty else { return }
        scanner.scan()
        if surfaceID == "dock" || surfaceID == "floor" {
            // The Dock coming up beneath him, or sliding away: he rides it.
            let ground = scanner.dock.flatMap { $0.contains(x: x) ? $0 : nil } ?? scanner.floor
            if let g = ground {
                surfaceID = g.id
                if abs(g.y - y) > 0.5 { rideToY = g.y }
            }
        } else {
            rideWindow(scanner.wholeLedge(id: surfaceID))
        }
    }

    /// The window he stands on: he goes where it goes, stays when another one
    /// covers it, and comes down when it closes or leaves the screen.
    private func rideWindow(_ s: Surface?) {
        if let s, let screen = scanner.screen {
            let at = x + s.minX - (ledgeX ?? s.minX)
            ledgeX = s.minX
            if s.contains(x: at), at >= screen.visible.minX, at <= screen.visible.maxX {
                if abs(s.y - y) > 0.5 || abs(at - x) > 0.5 { x = at; y = s.y; place() }
                return
            }
        }
        ledgeX = nil
        let below = Desktop.landing(x: x, below: y - 1, on: scanner.surfaces) ?? homeSpot().surface
        steps = [.fall(toY: below.y, atX: below.clamp(x))]
        surfaceID = below.id
        fallVelocity = 0
        errand = true
        arrived = { [weak self] in self?.settle() }
    }

    func drag(from start: NSPoint, to p: NSPoint) {
        if !held {
            held = true
            steps = []
            arrived = nil
            rideToY = nil
            grab = NSPoint(x: x - start.x, y: y - start.y)
            look("none")
        }
        setLocomotion("fall")
        x = p.x + grab.x
        y = p.y + grab.y
        place()
    }

    /// Where the owner puts him is home from now on: this display, this side, this
    /// window if he is on one.
    func drop() {
        held = false
        guard let on = Display.under(CGPoint(x: x, y: y + panel.size.height * 0.3), scanner.displays()) else { return }
        prefs.display = on.name
        prefs.displayID = on.id
        live(on: prefs)
        livedOn = scanner.screen
        let perch = Perch(x: x, on: on.visible, inset: bodyHalf)
        x = perch.x(on: on.visible, inset: bodyHalf)
        y = max(y, on.visible.minY)
        prefs.home = .placed
        prefs.perch = perch
        placedOn = nil
        let below = Desktop.landing(x: x, below: y, on: scanner.surfaces) ?? homeSpot().surface
        if case .window = below.kind, let s = scanner.wholeLedge(id: below.id) { placedOn = (s.id, x - s.minX) }
        surfaceID = below.id
        ledgeX = nil
        steps = [.fall(toY: below.y, atX: x)]
        fallVelocity = 0
        errand = false
        awaySince = nil
        wanderUntil = nil
        // "Here? Right." Once he has landed.
        arrived = { [weak self] in
            self?.settle()
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { self?.beat("nod") }
        }
        onPlaced(prefs)
    }

    // MARK: looking

    private func look(_ g: String) {
        guard g != gaze else { return }
        gaze = g
        clay.set("gaze", BodyContract.index(g, in: BodyContract.gazes))
    }

    /// The owner's pointer on him is what wakes him up: his body livens while
    /// `hover` is on and settles by itself after. A pointer
    /// only passing over is not a visit.
    private func feel(pointer m: NSPoint, now: Date) {
        guard offering.isOpen || panel.bodyFrame.contains(m), decision.visible else {
            pointerSince = nil
            if hovering { hovering = false; clay.set("hover", false) }
            return
        }
        let since = pointerSince ?? now
        pointerSince = since
        if !hovering, now.timeIntervalSince(since) >= 0.12 { hovering = true; clay.set("hover", true) }
    }

    /// His eyes follow the pointer while it is on him.
    private func glance(now: Date) {
        guard now >= nextGlance, !pointing, !held, !offering.isOpen else { return }
        nextGlance = now.addingTimeInterval(0.12)
        guard hovering, decision.mayMove, steps.isEmpty, !["sleepy", "resting", "offline"].contains(presence.mood) else { look("none"); return }
        let m = pointer(), f = panel.frame
        let g = Glance.toward(dx: m.x - f.midX, dy: m.y - (panel.bodyFrame.minY + panel.bodyFrame.height * 0.65))
        look(facingLeft ? ["left": "right", "right": "left"][g] ?? g : g)
    }

    private func tick() {
        let now = Date()
        // Nothing of his is moving: twenty looks a second are enough.
        if steps.isEmpty, rideToY == nil, !held, now.timeIntervalSince(lastTick) < 0.045, NSEvent.pressedMouseButtons == 0 { return }
        let dt = min(0.05, now.timeIntervalSince(lastTick))
        lastTick = now
        guard decision.running else { return }
        // Only he takes clicks: the empty air around him belongs to what is under it.
        let through = !held && !panel.bodyFrame.contains(NSEvent.mouseLocation)
        if panel.ignoresMouseEvents != through, NSEvent.pressedMouseButtons == 0 { panel.ignoresMouseEvents = through }
        feel(pointer: pointer(), now: now)
        if let w = nextWander, now >= w { wander() }
        goBackHome(now: now)
        glance(now: now)
        // The owner is moving something: if it is the window he stands on, keep up with it.
        if steps.isEmpty, !held, surfaceID.hasPrefix("window:"), NSEvent.pressedMouseButtons & 1 == 1 {
            rideWindow(scanner.follow(ledge: surfaceID))
        }
        if steps.isEmpty, let to = rideToY {
            let v: CGFloat = decision.reducedMotion ? .infinity : 420 * CGFloat(dt)
            if abs(to - y) <= v { y = to; rideToY = nil } else { y += to > y ? v : -v }
            place()
        }
        guard let step = steps.first else { return }
        rideToY = nil
        let reduced = decision.reducedMotion
        switch step {
        case .walk(let toX, let on):
            surfaceID = on
            let dx = toX - x
            facingLeft = dx < 0
            let gait = Placement.gait(distance: dx)
            setLocomotion(gait)
            let v = (gait == "run" ? Walker.runSpeed : Walker.walkSpeed) * CGFloat(dt) * CGFloat(prefs.size)
            if reduced || abs(dx) <= v { x = toX; next() } else { x += dx > 0 ? v : -v }
            if let s = surface(on) { y = s.y }
        case .climb(let toY, let atX):
            setLocomotion("climb")
            x = atX
            let v = Walker.climbSpeed * CGFloat(dt)
            if reduced || toY - y <= v { y = toY; land(at: atX, y: toY); next() } else { y += v }
        case .fall(let toY, let atX):
            setLocomotion("fall")
            x = atX
            fallVelocity += Walker.gravity * CGFloat(dt)
            let v = fallVelocity * CGFloat(dt)
            if reduced || y - toY <= v { y = toY; fallVelocity = 0; land(at: atX, y: toY); next() } else { y -= v }
        case .hop(let to, let hx):
            setLocomotion("hop")
            x = hx
            if let s = surface(to) { y = s.y }
            surfaceID = to
            DispatchQueue.main.asyncAfter(deadline: .now() + (reduced ? 0 : 0.6)) { [weak self] in self?.setLocomotion("idle") }
            next()
        }
        place()
    }

    /// Away from home and still, the errand done: back once settled.
    private func goBackHome(now: Date) {
        guard steps.isEmpty, !held, errand || !Roam.contains(x: x, band: band) else { awaySince = nil; return }
        guard decision.mayMove, !talking else { return }
        if let until = wanderUntil {
            if now >= until { wanderUntil = nil; goHome() } else if now >= nextLeg { scanner.scan(); _ = strollOn() }
            return
        }
        let since = awaySince ?? now
        awaySince = since
        guard now.timeIntervalSince(since) >= stay else { return }
        errand = false
        awaySince = nil
        goHome()
    }

    private func land(at x: CGFloat, y: CGFloat) {
        if let s = scanner.surfaces.first(where: { abs($0.y - y) < 0.5 && $0.contains(x: x) }) { surfaceID = s.id }
    }

    private func next() {
        steps.removeFirst()
        if steps.isEmpty {
            setLocomotion("idle")
            let done = arrived
            arrived = nil
            done?()
        }
    }
}
