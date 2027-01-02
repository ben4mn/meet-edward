import AppKit
import EdwardCore
import SwiftUI

/// What one click on Edward opens: a line to type in, ready at once,
/// and three things to press, sprung out of his antenna in Liquid Glass (the
/// system's blur before macOS 26). Nothing listens until the owner presses Talk.
///
/// It takes the keyboard without bringing Edward's app forward, as Spotlight
/// does, and goes when the owner clicks elsewhere, presses Esc or clicks him again.
@MainActor
final class OfferPanel: NSPanel, NSWindowDelegate {
    enum Pick { case talk, chat(String), hide(untilCalled: Bool), settings }

    static let size = NSSize(width: 348, height: 118)
    private let model = OfferModel()
    var onPick: (Pick) -> Void = { _ in }
    /// It closed, whatever the reason.
    var onGone: () -> Void = {}
    /// Which side the pointer is on (-1, 1; 0 for none), so he can look there.
    var onLook: (Int) -> Void = { _ in }

    init() {
        super.init(contentRect: NSRect(origin: .zero, size: Self.size), styleMask: [.borderless, .nonactivatingPanel],
                   backing: .buffered, defer: false)
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        level = .floating
        collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle]
        isReleasedWhenClosed = false
        delegate = self
        model.pick = { [weak self] p in
            self?.dismiss()
            self?.onPick(p)
        }
        model.look = { [weak self] side in self?.onLook(side) }
        model.leave = { [weak self] in self?.dismiss() }
        contentView = NSHostingView(rootView: OfferView(model: model))
    }

    /// The lab says no, so a test never takes the owner's keyboard.
    var takesKeys = true
    override var canBecomeKey: Bool { takesKeys }
    override func cancelOperation(_ sender: Any?) { dismiss() }
    func windowDidResignKey(_ notification: Notification) { dismiss() }

    var isOpen: Bool { model.open }

    func present(above anchor: NSRect, asking placeholder: String, still: Bool) {
        model.draft = ""
        model.placeholder = placeholder
        model.still = still
        follow(anchor)
        alphaValue = 1
        if takesKeys { makeKeyAndOrderFront(nil) } else { orderFrontRegardless() }
        // One turn later, so it is drawn closed first and springs open.
        DispatchQueue.main.async { [model] in model.open = true }
    }

    /// He moved: it goes with him.
    func follow(_ anchor: NSRect) {
        let screen = NSScreen.screens.first { $0.frame.contains(NSPoint(x: anchor.midX, y: anchor.midY)) }?.visibleFrame ?? anchor
        let x = min(max(anchor.midX - frame.width / 2, screen.minX + 4), screen.maxX - frame.width - 4).rounded()
        let y = min(anchor.maxY - 5, screen.maxY - frame.height - 4).rounded()
        setFrameOrigin(NSPoint(x: x, y: y))
        model.stem = min(max(anchor.midX - x, 30), frame.width - 30)
    }

    func dismiss() {
        guard model.open else { return }
        model.open = false
        onGone()
        DispatchQueue.main.asyncAfter(deadline: .now() + (model.still ? 0 : 0.22)) { [weak self] in
            guard let self, !self.model.open else { return }
            self.orderOut(nil)
        }
    }
}

@MainActor
final class OfferModel: ObservableObject {
    @Published var open = false
    @Published var draft = ""
    @Published var placeholder = ""
    /// Where his antenna is, from the panel's left.
    @Published var stem: CGFloat = OfferPanel.size.width / 2
    /// The owner asked for less motion.
    var still = false
    var pick: (OfferPanel.Pick) -> Void = { _ in }
    var look: (Int) -> Void = { _ in }
    var leave: () -> Void = {}
}

private struct OfferView: View {
    @ObservedObject var model: OfferModel
    @FocusState private var typing: Bool

    static let emerald = Color(red: 0.06, green: 0.72, blue: 0.51)

    var body: some View {
        Merged {
            VStack(spacing: 8) {
                line.modifier(Sprung(model: model, order: 1))
                HStack(spacing: 8) {
                    Choice(title: "Talk to me", icon: "waveform", tint: Self.emerald, hover: { look($0, -1) }) { model.pick(.talk) }
                        .modifier(Sprung(model: model, order: 0))
                    HideChoice(hover: { look($0, 0) }) { model.pick(.hide(untilCalled: $0)) }
                        .modifier(Sprung(model: model, order: 1))
                    Choice(title: "Settings", icon: "slider.horizontal.3", hover: { look($0, 1) }) { model.pick(.settings) }
                        .modifier(Sprung(model: model, order: 2))
                }
            }
        }
        .padding(.horizontal, 12)
        .padding(.bottom, 12)
        .frame(width: OfferPanel.size.width, height: OfferPanel.size.height, alignment: .bottom)
        .onChange(of: model.open) { _, now in typing = now }
        .onExitCommand { model.leave() }
    }

    private var line: some View {
        HStack(spacing: 8) {
            TextField(model.placeholder, text: $model.draft)
                .textFieldStyle(.plain)
                .font(.system(size: 14))
                .focused($typing)
                .tint(Self.emerald)
                .onSubmit { model.pick(.chat(model.draft)) }
            Button { model.pick(.chat(model.draft)) } label: {
                Image(systemName: model.draft.isEmpty ? "bubble.left.fill" : "arrow.up")
                    .font(.system(size: 12, weight: .bold))
                    .contentTransition(.symbolEffect(.replace))
                    .foregroundStyle(model.draft.isEmpty ? AnyShapeStyle(.secondary) : AnyShapeStyle(.white))
                    .frame(width: 26, height: 26)
                    .background(Circle().fill(model.draft.isEmpty ? AnyShapeStyle(.primary.opacity(0.08)) : AnyShapeStyle(Self.emerald)))
            }
            .buttonStyle(.plain)
            .help(model.draft.isEmpty ? "Open the quick chat" : "Send")
            .accessibilityLabel(model.draft.isEmpty ? "Chat with me" : "Send")
        }
        .padding(.leading, 16)
        .padding(.trailing, 7)
        .frame(height: 40)
        .modifier(Glass(shape: Capsule()))
        .animation(.snappy(duration: 0.2), value: model.draft.isEmpty)
    }

    private func look(_ over: Bool, _ side: Int) { model.look(over ? side : 0) }
}

private struct Choice: View {
    let title: String
    let icon: String
    var tint: Color? = nil
    let hover: (Bool) -> Void
    let act: () -> Void
    @State private var over = false

    var body: some View {
        Button(action: act) {
            HStack(spacing: 6) {
                Image(systemName: icon).font(.system(size: 12, weight: .semibold))
                    .symbolEffect(.bounce, value: over)
                Text(title).font(.system(size: 12.5, weight: .medium)).fixedSize()
            }
            .foregroundStyle(tint == nil ? AnyShapeStyle(.primary) : AnyShapeStyle(.white))
            .frame(maxWidth: .infinity)
            .frame(height: 34)
            .contentShape(Capsule())
        }
        .buttonStyle(Press())
        .modifier(Glass(shape: Capsule(), tint: tint))
        .scaleEffect(over ? 1.05 : 1)
        .animation(.spring(response: 0.25, dampingFraction: 0.6), value: over)
        .onHover { over = $0; hover($0) }
    }

    private struct Press: ButtonStyle {
        func makeBody(configuration: Configuration) -> some View {
            configuration.label.scaleEffect(configuration.isPressed ? 0.94 : 1)
                .animation(.spring(response: 0.2, dampingFraction: 0.6), value: configuration.isPressed)
        }
    }
}

/// Click: gone for an hour. Hold, and it fills up: gone until the owner brings him back from the menu bar.
private struct HideChoice: View {
    let hover: (Bool) -> Void
    let act: (_ untilCalled: Bool) -> Void
    @State private var over = false
    @State private var held = false
    @State private var fills = false
    @State private var done: DispatchWorkItem?
    static let hold = 0.9

    var body: some View {
        HStack(spacing: 6) {
            Image(systemName: fills ? "moon.stars.fill" : "moon.zzz.fill").font(.system(size: 12, weight: .semibold))
                .contentTransition(.symbolEffect(.replace))
            Text(fills ? "Till you call" : "Hide 1 hour").font(.system(size: 12.5, weight: .medium)).fixedSize()
                .contentTransition(.opacity)
        }
        .frame(maxWidth: .infinity)
        .frame(height: 34)
        .background(alignment: .leading) {
            GeometryReader { g in
                Rectangle().fill(Color.indigo.opacity(0.75)).frame(width: fills ? g.size.width : 0)
            }
            .animation(fills ? .linear(duration: Self.hold - 0.15) : .easeOut(duration: 0.2), value: fills)
        }
        .clipShape(Capsule())
        .contentShape(Capsule())
        .modifier(Glass(shape: Capsule()))
        .scaleEffect(held ? 0.96 : over ? 1.05 : 1)
        .animation(.spring(response: 0.25, dampingFraction: 0.6), value: over)
        .animation(.spring(response: 0.25, dampingFraction: 0.6), value: held)
        .animation(.easeInOut(duration: 0.15), value: fills)
        .onHover { over = $0; hover($0) }
        .gesture(DragGesture(minimumDistance: 0)
            .onChanged { _ in if !held { press() } }
            .onEnded { release(inside: CGRect(x: -6, y: -6, width: 130, height: 46).contains($0.location)) })
        .help("Click to hide me for an hour. Hold to hide me until you bring me back from the menu bar.")
        .accessibilityElement()
        .accessibilityLabel("Hide for an hour")
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { act(false) }
        .accessibilityAction(named: "Hide until called") { act(true) }
    }

    private func press() {
        held = true
        // A plain click never starts to fill.
        let start = DispatchWorkItem {
            fills = true
            let full = DispatchWorkItem {
                NSHapticFeedbackManager.defaultPerformer.perform(.levelChange, performanceTime: .now)
                held = false
                act(true)
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { fills = false } // ready for next time
            }
            done = full
            DispatchQueue.main.asyncAfter(deadline: .now() + Self.hold - 0.15, execute: full)
        }
        done = start
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.2, execute: start)
    }

    private func release(inside: Bool) {
        guard held else { return } // it filled, and he has gone
        done?.cancel()
        let clicked = !fills && inside
        held = false
        fills = false
        if clicked { act(false) }
    }
}

/// Up out of his antenna one after another, with a little overshoot; back down quicker.
private struct Sprung: ViewModifier {
    @ObservedObject var model: OfferModel
    let order: Int

    func body(content: Content) -> some View {
        // Glass doesn't scale with what is on it, so they travel instead.
        let away = !model.open && !model.still
        content
            .offset(x: away ? (model.stem - OfferPanel.size.width / 2) * 0.4 : 0, y: away ? 16 : 0)
            .opacity(model.open ? 1 : 0)
            .animation(model.still ? nil : model.open
                       ? .spring(response: 0.38, dampingFraction: 0.68).delay(Double(order) * 0.045)
                       : .easeIn(duration: 0.16), value: model.open)
    }
}

/// Liquid Glass where there is any, else the system's popover blur.
private struct Glass<S: InsettableShape>: ViewModifier {
    let shape: S
    var tint: Color? = nil

    func body(content: Content) -> some View {
        // Xcode before 26 (Swift before 6.2) has no glass to compile against.
        #if compiler(>=6.2)
        if #available(macOS 26.0, *) {
            content.background(shape.fill(tint ?? .clear)).glassEffect(.regular.interactive(), in: shape)
        } else {
            blurred(content)
        }
        #else
        blurred(content)
        #endif
    }

    private func blurred(_ content: Content) -> some View {
        content
            .background(shape.fill(tint.map { AnyShapeStyle($0) } ?? AnyShapeStyle(.regularMaterial)))
            .overlay(shape.strokeBorder(.primary.opacity(0.12)))
            .shadow(color: .black.opacity(0.18), radius: 6, y: 2)
    }
}

/// Glass pieces near each other flow together.
private struct Merged<Content: View>: View {
    @ViewBuilder let content: Content
    var body: some View {
        #if compiler(>=6.2)
        if #available(macOS 26.0, *) { GlassEffectContainer(spacing: 6) { content } } else { content }
        #else
        content
        #endif
    }
}
