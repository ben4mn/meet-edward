import EdwardCore
import Foundation

/// The body's line to the backend: one server-sent-event stream
/// (GET /api/presence/desktop) carrying his mind (/api/mind/now every 20 s)
/// and the `screen` tool's desktop commands, each answered on
/// POST /api/presence/desktop/ack. When the stream is down it polls
/// /api/mind/now, and after two failures in a row he reads offline.
@MainActor
final class MiniLink {
    enum State: Equatable { case signedOut, connecting, live, down }

    var tokenProvider: () async -> String? = { nil }
    var onPresence: (Presence) -> Void = { _ in }
    var onEvent: (DesktopEvent) async -> (ok: Bool, detail: String) = { _ in (false, "not ready") }
    var onState: (State) -> Void = { _ in }

    private(set) var state: State = .connecting { didSet { if oldValue != state { onState(state) } } }
    private var failures = 0
    private var lastMind: MindNow?
    private var task: Task<Void, Never>?
    private var pollTask: Task<Void, Never>?
    private let session: URLSession = {
        let c = URLSessionConfiguration.default
        c.timeoutIntervalForRequest = 60 * 60 // the stream stays open; keep-alives arrive every 15 s
        c.httpCookieStorage = nil
        c.httpShouldSetCookies = false
        return URLSession(configuration: c)
    }()

    func start() {
        task?.cancel()
        task = Task { [weak self] in await self?.run() }
    }

    func stop() {
        task?.cancel()
        pollTask?.cancel()
    }

    private func request(_ path: String, token: String) -> URLRequest {
        var r = URLRequest(url: Settings.url(path))
        r.setValue("\(Settings.cookieName)=\(token)", forHTTPHeaderField: "Cookie")
        r.setValue("EdwardForMac/1", forHTTPHeaderField: "User-Agent")
        r.nameThisMac()
        return r
    }

    private func run() async {
        var attempt = 0
        while !Task.isCancelled {
            guard let token = await tokenProvider() else {
                state = .signedOut
                try? await Task.sleep(for: .seconds(5))
                continue
            }
            state = .connecting
            do {
                let host = Host.current().localizedName ?? "Mac"
                var r = request("/api/presence/desktop?name=\(host.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? "Mac")", token: token)
                r.setValue("text/event-stream", forHTTPHeaderField: "Accept")
                let (bytes, response) = try await session.bytes(for: r)
                let code = (response as? HTTPURLResponse)?.statusCode ?? 0
                if code == 401 {
                    state = .signedOut
                    try? await Task.sleep(for: .seconds(10))
                    continue
                }
                guard code == 200 else { throw URLError(.badServerResponse) }
                state = .live
                attempt = 0
                pollTask?.cancel()
                var parser = SSEParser()
                for try await line in bytes.lines {
                    // `lines` drops empty lines, so every data line is its own event here.
                    _ = parser.feed(line: line)
                    if let data = parser.feed(line: ""), let event = DesktopEvents.decode(Data(data.utf8)) {
                        await handle(event, token: token)
                    }
                }
                throw URLError(.networkConnectionLost)
            } catch {
                if Task.isCancelled { return }
                state = .down
                startPolling()
                try? await Task.sleep(for: .seconds(reconnectDelay(attempt: attempt)))
                attempt += 1
            }
        }
    }

    private func handle(_ event: DesktopEvent, token: String) async {
        switch event {
        case .hello:
            break
        case .mind(let now):
            failures = now == nil ? failures + 1 : 0
            lastMind = now ?? lastMind
            publish()
        case .notice:
            _ = await onEvent(event) // told, never acked
        default:
            guard let id = event.commandID else { return }
            let answer = await onEvent(event)
            await ack(id: id, ok: answer.ok, detail: answer.detail, token: token)
        }
    }

    private func publish() {
        let hour = Calendar.current.component(.hour, from: Date())
        onPresence(PresenceReducer.reduce(lastMind, failures: failures, hour: hour))
    }

    private func ack(id: String, ok: Bool, detail: String, token: String) async {
        var r = request("/api/presence/desktop/ack", token: token)
        r.httpMethod = "POST"
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        r.httpBody = try? JSONSerialization.data(withJSONObject: ["id": id, "ok": ok, "detail": detail])
        _ = try? await session.data(for: r)
    }

    /// While the stream is down: GET /api/mind/now every 20 s.
    private func startPolling() {
        guard pollTask == nil || pollTask!.isCancelled else { return }
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                if let token = await self.tokenProvider() {
                    do {
                        let (data, response) = try await self.session.data(for: self.request("/api/mind/now", token: token))
                        if (response as? HTTPURLResponse)?.statusCode == 200 {
                            self.lastMind = try JSONDecoder().decode(MindNow.self, from: data)
                            self.failures = 0
                        } else {
                            self.failures += 1
                        }
                    } catch {
                        self.failures += 1
                    }
                    self.publish()
                }
                if self.state == .live { return }
                try? await Task.sleep(for: .seconds(20))
            }
        }
    }
}
