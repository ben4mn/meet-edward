import Combine
import EdwardCore
import Foundation

/// The owner's on-screen settings for Edward (EdwardCore.BodyPrefs), kept in
/// UserDefaults and applied live: every change is published.
@MainActor
final class PrefsStore: ObservableObject {
    static let key = "EdwardBodyPrefs"
    @Published var prefs: BodyPrefs {
        didSet { save() }
    }

    init() {
        if let data = UserDefaults.standard.data(forKey: Self.key),
           let p = try? JSONDecoder().decode(BodyPrefs.self, from: data) {
            prefs = p
        } else {
            prefs = BodyPrefs()
        }
    }

    func reset() { prefs = BodyPrefs() }

    private func save() {
        if let data = try? JSONEncoder().encode(prefs) { UserDefaults.standard.set(data, forKey: Self.key) }
    }
}
