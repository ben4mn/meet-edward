import Foundation

/// A dotted version, compared number by number ("0.2.10" > "0.2.9").
public struct AppVersion: Comparable, Sendable {
    public let parts: [Int]

    public init(_ text: String) {
        var p = text.split(separator: ".").map { Int($0.filter(\.isNumber)) ?? 0 }
        while p.count > 1, p.last == 0 { p.removeLast() }
        parts = p
    }

    public static func < (a: AppVersion, b: AppVersion) -> Bool {
        for i in 0..<max(a.parts.count, b.parts.count) {
            let x = i < a.parts.count ? a.parts[i] : 0
            let y = i < b.parts.count ? b.parts[i] : 0
            if x != y { return x < y }
        }
        return false
    }
}

/// GET /api/desktop/release: the latest Edward for Mac build the owner's own Edward offers
/// (desktop/scripts/publish-release.sh), with the changelog (desktop/changelog.json).
public struct DesktopRelease: Decodable, Sendable {
    public struct Entry: Decodable, Sendable, Identifiable {
        public let version: String
        public let date: String?
        public let notes: [String]
        public var id: String { version }
    }

    public let available: Bool
    public let version: String?
    public let builtAt: String?
    public let signing: String?
    public let size: Int?
    public let changelog: [Entry]

    enum CodingKeys: String, CodingKey { case available, version, built_at, signing, size, changelog }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = (try? c.decode(Bool.self, forKey: .available)) ?? false
        version = try? c.decode(String.self, forKey: .version)
        builtAt = try? c.decode(String.self, forKey: .built_at)
        signing = try? c.decode(String.self, forKey: .signing)
        size = try? c.decode(Int.self, forKey: .size)
        changelog = (try? c.decode([Entry].self, forKey: .changelog)) ?? []
    }

    /// Is this build newer than the one running?
    public func isUpdate(over installed: String) -> Bool {
        guard available, let version else { return false }
        return AppVersion(version) > AppVersion(installed)
    }

    /// What changed after the installed version, newest first.
    public func changes(since installed: String) -> [Entry] {
        changelog.filter { AppVersion($0.version) > AppVersion(installed) }
    }
}

/// When the app asks the backend for a newer build: at launch, then
/// whenever six hours have passed (a timer and waking from sleep both ask
/// this), never twice inside six hours.
public enum UpdateSchedule {
    public static let interval: TimeInterval = 6 * 3600

    public static func shouldCheck(last: Date?, now: Date) -> Bool {
        guard let last else { return true }
        if last > now { return true } // the clock went back
        return now.timeIntervalSince(last) >= interval
    }
}
