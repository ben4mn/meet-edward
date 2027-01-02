import Foundation

/// The words and the pace of a Mac's shared location (the app's
/// LocationSharer does the asking).
public enum SharedPlace {
    public static let every: TimeInterval = 15 * 60
    public static let denied = "macOS isn't letting me see where this Mac is. Switch Edward on in System Settings → Privacy & Security → Location Services."

    /// "12 Main St, Springfield"; nil with nothing to go on.
    public static func words(name: String?, street: String?, city: String?) -> String? {
        let clean = { (s: String?) -> String? in
            let t = s?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            return t.isEmpty ? nil : t
        }
        let first = clean(name) ?? clean(street)
        let parts = [first, clean(city)].compactMap { $0 }
        guard !parts.isEmpty else { return nil }
        return parts.count == 2 && parts[0] == parts[1] ? parts[0] : parts.joined(separator: ", ")
    }

    /// The account signed in on this Mac, as Edward reads it.
    public static func account(full: String, short: String) -> String {
        let f = full.trimmingCharacters(in: .whitespacesAndNewlines)
        return f.isEmpty ? short : f
    }
}
