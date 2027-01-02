import AppKit
import EdwardCore

/// Settings → Version: which build is running, what Edward's backend offers
/// (GET /api/desktop/release, with the changelog), and a one-click update.
///
/// The update downloads the DMG (GET /api/desktop/download, the owner's session),
/// copies Edward.app out of it, and hands the swap to a small shell script
/// that waits for this app to quit, replaces the bundle in place (keeping
/// the old one until the copy succeeds) and opens the new one. No Sparkle:
/// your own Edward is the only update server (desktop/scripts/publish-release.sh), and only the owner's session can reach it.
@MainActor
final class Updater: ObservableObject {
    enum Phase: Equatable { case idle, checking, downloading, installing, failed(String) }

    @Published private(set) var release: DesktopRelease?
    @Published private(set) var phase: Phase = .idle
    var token: () async -> String? = { nil }

    let installed = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0"

    var updateAvailable: Bool { release?.isUpdate(over: installed) ?? false }

    /// When the backend was last asked (`UpdateSchedule`).
    private(set) var lastCheck: Date?

    /// At launch, on a timer and on wake: ask only when six hours have passed.
    func checkIfDue(now: Date = Date()) async {
        guard phase != .downloading, phase != .installing,
              UpdateSchedule.shouldCheck(last: lastCheck, now: now) else { return }
        await check()
    }

    func check() async {
        lastCheck = Date()
        phase = .checking
        defer { if phase == .checking { phase = .idle } }
        do {
            let (data, response) = try await URLSession.shared.data(for: request("/api/desktop/release"))
            guard (response as? HTTPURLResponse)?.statusCode == 200 else {
                phase = .failed((response as? HTTPURLResponse)?.statusCode == 401 ? "Sign in to Edward first." : "I couldn't reach my Mac.")
                return
            }
            release = try JSONDecoder().decode(DesktopRelease.self, from: data)
        } catch {
            phase = .failed("I couldn't reach my Mac.")
        }
    }

    func install() async {
        guard updateAvailable else { return }
        let target = Bundle.main.bundleURL
        guard FileManager.default.isWritableFile(atPath: target.deletingLastPathComponent().path) else {
            phase = .failed("I can't write to \(target.deletingLastPathComponent().path). Download the DMG from Settings → House in Edward instead.")
            return
        }
        phase = .downloading
        do {
            let work = FileManager.default.temporaryDirectory.appendingPathComponent("edward-update-\(UUID().uuidString)")
            try FileManager.default.createDirectory(at: work, withIntermediateDirectories: true)
            let (file, response) = try await URLSession.shared.download(for: request("/api/desktop/download"))
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw Failure("the download failed") }
            let dmg = work.appendingPathComponent("Edward.dmg")
            try FileManager.default.moveItem(at: file, to: dmg)

            phase = .installing
            let mount = work.appendingPathComponent("mnt")
            try run("/usr/bin/hdiutil", ["attach", "-nobrowse", "-readonly", "-mountpoint", mount.path, dmg.path])
            let fresh = work.appendingPathComponent("Edward.app")
            let copied = Result { try run("/usr/bin/ditto", [mount.appendingPathComponent("Edward.app").path, fresh.path]) }
            _ = try? run("/usr/bin/hdiutil", ["detach", mount.path, "-quiet"])
            try copied.get()
            guard let v = Bundle(url: fresh)?.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String,
                  AppVersion(v) > AppVersion(installed) else { throw Failure("the download wasn't a newer Edward") }

            let script = work.appendingPathComponent("swap.sh")
            try swapScript(pid: ProcessInfo.processInfo.processIdentifier, fresh: fresh, target: target)
                .write(to: script, atomically: true, encoding: .utf8)
            let swap = Process()
            swap.executableURL = URL(fileURLWithPath: "/bin/sh")
            swap.arguments = [script.path]
            try swap.run()
            NSApp.terminate(nil)
        } catch {
            phase = .failed("The update didn't install: \((error as? Failure)?.message ?? error.localizedDescription).")
        }
    }

    private func swapScript(pid: Int32, fresh: URL, target: URL) -> String {
        func q(_ s: String) -> String { "'" + s.replacingOccurrences(of: "'", with: "'\\''") + "'" }
        let t = q(target.path), old = q(target.path + ".old"), n = q(fresh.path)
        return """
        #!/bin/sh
        # Edward for Mac's updater: wait for the app to quit, swap the bundle, reopen it.
        while kill -0 \(pid) 2>/dev/null; do sleep 0.2; done
        rm -rf \(old)
        if mv \(t) \(old) && /usr/bin/ditto \(n) \(t); then
          rm -rf \(old)
        else
          rm -rf \(t); mv \(old) \(t)
        fi
        /usr/bin/xattr -dr com.apple.quarantine \(t) 2>/dev/null
        /usr/bin/open \(t)
        """
    }

    private func request(_ path: String) async -> URLRequest {
        var r = URLRequest(url: Settings.url(path))
        if let t = await token() { r.setValue("\(Settings.cookieName)=\(t)", forHTTPHeaderField: "Cookie") }
        return r
    }

    private struct Failure: Error { let message: String; init(_ m: String) { message = m } }

    @discardableResult
    private func run(_ tool: String, _ args: [String]) throws -> Int32 {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: tool)
        p.arguments = args
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        try p.run()
        p.waitUntilExit()
        guard p.terminationStatus == 0 else { throw Failure("\((tool as NSString).lastPathComponent) failed") }
        return p.terminationStatus
    }
}
