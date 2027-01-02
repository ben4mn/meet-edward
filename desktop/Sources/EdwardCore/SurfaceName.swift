import Foundation

/// Which of the owner's Macs this is. The
/// app's presence beacon carries this name; the owner can rename it in Settings.
public enum SurfaceName {
    /// A managed Mac's name is often its serial ("C02ABC123XYZ"): no spaces,
    /// capitals and digits only.
    public static func looksLikeSerial(_ name: String) -> Bool {
        let n = name.trimmingCharacters(in: .whitespaces)
        return n.count >= 8 && !n.contains(" ") && n.allSatisfy { $0.isUppercase || $0.isNumber }
            && n.contains(where: \.isNumber)
    }

    /// The computer's own name when it's a human one, else the kind of Mac.
    public static func friendly(computerName: String, model: String, laptop: Bool) -> String {
        let name = computerName.trimmingCharacters(in: .whitespaces)
        if !name.isEmpty && !looksLikeSerial(name) { return name }
        if model.hasPrefix("MacBookPro") { return "MacBook Pro" }
        if model.hasPrefix("MacBookAir") { return "MacBook Air" }
        if model.hasPrefix("Macmini") { return "Mac mini" }
        if model.hasPrefix("iMac") { return "iMac" }
        return laptop ? "MacBook" : "Mac"
    }

    /// The beacon's state (backend presence_logic.STATES) from the Mac's input idle time.
    public static func beaconState(idleSeconds: Int, locked: Bool) -> String {
        if locked { return "locked" }
        return idleSeconds < 120 ? "active" : "idle"
    }
}
