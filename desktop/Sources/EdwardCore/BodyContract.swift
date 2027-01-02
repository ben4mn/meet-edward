// What Edward's body can be told — mirrors frontend/lib/edwardBody.ts.
//
// The same body plays on the web and here (Resources/body.html, packed by
// frontend/scripts/clay/body.cjs). Every enum input is a number whose value is
// the index in its list; 0 always means "nothing special".
// frontend/__tests__/desktopContract.test.ts fails when these lists drift from
// the TypeScript ones.

public enum BodyContract {
    public static let artboardSize = (width: 144.0, height: 152.0)
    /// The artboard's foot point (where his soles touch the ground), in artboard units.
    public static let footPoint = (x: 72.0, y: 106.0)

    /// His outline on the artboard as he stands. The body reads it live
    /// (`BodyPanel.outline`): bubbles sit on it, clicks land in it and edges keep
    /// clear of it, so a body that changes shape only has to say so.
    public static let outline = Outline(headTop: 36, halfWidth: 23)

    public struct Outline: Equatable, Sendable {
        /// The y of his highest point, and half his width, in artboard units.
        public var headTop: Double
        public var halfWidth: Double
        /// How far he comes below the foot point: a box's front edge, the toes of his boots.
        public var below: Double
        public init(headTop: Double, halfWidth: Double, below: Double = 1.5) {
            self.headTop = headTop
            self.halfWidth = halfWidth
            self.below = max(1.5, below)
        }
    }

    public static let moods = ["idle", "think", "work", "listen", "speak", "attention", "sleepy", "resting", "offline"]
    public static let locomotions = ["idle", "walk", "run", "hop", "climb", "sit", "fall", "peek", "push"]
    public static let props = ["none", "magnifier", "wrench", "clipboard", "suitcase", "envelope", "broom"]
    public static let beats = ["none", "nod", "wince", "wave", "acted", "perk", "land", "stretch", "flick", "tap", "yawn", "nodoff", "tilt", "wiggle", "joyhop", "shimmy"]
    public static let gazes = ["none", "left", "right", "up", "down"]

    /// Every input the body takes, in the order the web lists them. (`left` is
    /// the web's: the apps mirror his view.)
    public static let inputs: [(name: String, type: String)] = [
        ("mood", "number"), ("beat", "number"), ("gaze", "number"), ("handsDown", "boolean"),
        ("mouth", "number"), ("live", "boolean"), ("left", "boolean"), ("locomotion", "number"), ("prop", "number"),
        ("blink", "trigger"), ("level", "number"), ("hover", "boolean"),
    ]

    /// How long each beat-layer clip runs, ms (beats keep the web's BEAT_MS):
    /// slow, so he moves calmly.
    public static let beatMs: [String: Int] = [
        "nod": 900, "wince": 1100, "wave": 1600, "acted": 1400, "perk": 1100,
        "land": 420, "stretch": 2250, "flick": 1350, "tap": 1950, "yawn": 2850, "nodoff": 3900,
        "tilt": 2700, "wiggle": 1950, "joyhop": 1350, "shimmy": 3000,
    ]

    public static func index(_ value: String?, in list: [String]) -> Double {
        guard let value, let i = list.firstIndex(of: value) else { return 0 }
        return Double(i)
    }
}
