import Foundation

/// The address of the owner's own Edward, as typed: an origin, nothing after it.
public enum ServerAddress {
    /// Edward on this very Mac.
    public static let usual = URL(string: "http://localhost:3000")!

    /// "edward.example.com" → https; "localhost:3000", "my-mac.local:3000" and
    /// a bare LAN address → http. Nil for anything that isn't a web address.
    public static func parse(_ typed: String) -> URL? {
        let text = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !text.contains(where: \.isWhitespace) else { return nil }
        let full = text.contains("://") ? text : (isLocal(text) ? "http://" : "https://") + text
        guard let c = URLComponents(string: full), let scheme = c.scheme?.lowercased(), ["http", "https"].contains(scheme),
              let host = c.host, !host.isEmpty, c.user == nil, c.password == nil else { return nil }
        var origin = URLComponents()
        origin.scheme = scheme
        origin.host = host.lowercased()
        origin.port = c.port
        return origin.url
    }

    /// Names and addresses that only answer at home, so plain http is the likely one.
    static func isLocal(_ text: String) -> Bool {
        let host = (text.split(whereSeparator: { ":/".contains($0) }).first.map(String.init) ?? "").lowercased()
        let numbers = host.split(separator: ".")
        return host == "localhost" || host.hasSuffix(".local") || (numbers.count == 4 && numbers.allSatisfy { UInt8($0) != nil })
    }
}
