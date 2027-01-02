import CoreGraphics
import Foundation
import Testing
@testable import EdwardCore

// On his own he stays in the left 30 % of the display he lives on (home,
// moods, wanders, window ledges, the Dock); `BodyPrefs.roam` widens it. The
// owner's hand and explicit commands go anywhere, and he walks back afterwards.

private let macbook = (frame: CGRect(x: 0, y: 0, width: 1470, height: 956),
                       visible: CGRect(x: 0, y: 70, width: 1470, height: 853)) // Dock 70, menu bar 33

private func floorOf(_ visible: CGRect) -> Surface { Desktop.floor(visible: visible) }

@Suite struct RoamBandTests {
    @Test func theDefaultIsTheLeftThirtyPercentOfHisDisplay() {
        let b = Roam.band(frame: macbook.frame, visible: macbook.visible, fraction: BodyPrefs().roam)
        #expect(BodyPrefs().roam == 0.3)
        #expect(b.lowerBound == 0)
        #expect(abs(b.upperBound - 441) < 0.5)
    }

    @Test func itScalesWithTheDisplayAndFollowsAResolutionChange() {
        for width in [1024.0, 1280, 1440, 1512, 1728, 1920, 2560, 3008, 5120] {
            let frame = CGRect(x: 0, y: 0, width: width, height: 900)
            let b = Roam.band(frame: frame, visible: frame.insetBy(dx: 0, dy: 30), fraction: 0.3)
            #expect(b.upperBound <= max(0.3 * CGFloat(width), Roam.minRoom) + 0.5, "width \(width)")
        }
        let wide = Roam.band(frame: CGRect(x: 0, y: 0, width: 2560, height: 1440), visible: CGRect(x: 0, y: 0, width: 2560, height: 1400), fraction: 0.3)
        let scaled = Roam.band(frame: CGRect(x: 0, y: 0, width: 1280, height: 720), visible: CGRect(x: 0, y: 0, width: 1280, height: 690), fraction: 0.3)
        #expect(wide.upperBound == 768 && scaled.upperBound == 384)
        // Standing at 700 was fine on the wide mode; after the change he is outside and goes back.
        #expect(Roam.contains(x: 700, band: wide))
        #expect(!Roam.contains(x: 700, band: scaled))
        #expect(Roam.shouldReturn(x: 700, band: scaled, settledFor: Roam.returnAfter))
    }

    @Test func aSecondDisplayToTheLeftUsesItsOwnLeftEdge() {
        // A 1920-wide external display arranged left of the main one (negative x).
        let frame = CGRect(x: -1920, y: 0, width: 1920, height: 1080)
        let b = Roam.band(frame: frame, visible: CGRect(x: -1920, y: 0, width: 1920, height: 1055), fraction: 0.3)
        #expect(b.lowerBound == -1920)
        #expect(b.upperBound == CGFloat(-1344))
        // and one above-right of it
        let other = CGRect(x: 1470, y: 956, width: 2560, height: 1440)
        let c = Roam.band(frame: other, visible: other, fraction: 0.3)
        #expect(c.lowerBound == 1470 && c.upperBound == 1470 + 768)
    }

    @Test func aDockOnTheLeftIsNotRoom() {
        let frame = CGRect(x: 0, y: 0, width: 1440, height: 900)
        let visible = CGRect(x: 64, y: 0, width: 1376, height: 875)
        let b = Roam.band(frame: frame, visible: visible, fraction: 0.3)
        #expect(b.lowerBound == 64)
        #expect(b.upperBound == 432)
    }

    @Test func aSmallScreenStillLeavesHimRoomToStand() {
        let frame = CGRect(x: 0, y: 0, width: 640, height: 480)
        let b = Roam.band(frame: frame, visible: frame, fraction: 0.3)
        #expect(b.upperBound - b.lowerBound >= Roam.minRoom)
        #expect(b.upperBound <= frame.maxX)
        let tiny = CGRect(x: 0, y: 0, width: 200, height: 200)
        #expect(Roam.band(frame: tiny, visible: tiny, fraction: 0.3).upperBound == 200)
    }

    @Test func thePrefWidensItAndAnywhereIsTheWholeScreen() {
        let half = Roam.band(frame: macbook.frame, visible: macbook.visible, fraction: 0.5)
        #expect(half.upperBound == 735)
        let all = Roam.band(frame: macbook.frame, visible: macbook.visible, fraction: 1)
        #expect(all == 0...1470)
        // nonsense is clamped
        #expect(Roam.band(frame: macbook.frame, visible: macbook.visible, fraction: 7).upperBound == 1470)
        #expect(Roam.band(frame: macbook.frame, visible: macbook.visible, fraction: -1).upperBound >= Roam.minRoom)
    }
}

@Suite struct RoamSurfaceTests {
    let band: ClosedRange<CGFloat> = 0...441

    @Test func surfacesAreCutToTheBandAndThoseOutsideAreGone() {
        let dock = Surface(id: "dock", kind: .dock, y: 70, minX: 300, maxX: 1170)
        let ledgeRight = Surface(id: "w1", kind: .window(owner: "Mail"), y: 600, minX: 800, maxX: 1400)
        let ledgeAcross = Surface(id: "w2", kind: .window(owner: "Safari"), y: 500, minX: 100, maxX: 1300)
        let sliver = Surface(id: "w3", kind: .window(owner: "Notes"), y: 400, minX: 400, maxX: 900) // 41 pt in the band
        let out = Roam.surfaces([dock, ledgeRight, ledgeAcross, sliver, floorOf(macbook.visible)], band: band)
        #expect(out.map(\.id) == ["dock", "w2", "floor"])
        for s in out { #expect(s.minX >= band.lowerBound && s.maxX <= band.upperBound) }
        #expect(out[0].minX == 300 && out[0].maxX == 441)
    }

    @Test func noLedgeWhereHeWouldStandInTheMenuBar() {
        let high = Surface(id: "w", kind: .window(owner: "Xcode"), y: 900, minX: 0, maxX: 400)
        let low = Surface(id: "v", kind: .window(owner: "Notes"), y: 700, minX: 0, maxX: 400)
        let out = Roam.surfaces([high, low], band: band, ceiling: macbook.visible.maxY, headroom: 130)
        #expect(out.map(\.id) == ["v"])
    }

    @Test func everyWanderTargetIsInsideTheBand() {
        let surfaces = [
            Surface(id: "dock", kind: .dock, y: 70, minX: 300, maxX: 1170),
            Surface(id: "w2", kind: .window(owner: "Safari"), y: 500, minX: 100, maxX: 1300),
            Surface(id: "w1", kind: .window(owner: "Mail"), y: 600, minX: 800, maxX: 1400),
            floorOf(macbook.visible),
        ]
        let screenWidth = macbook.frame.width
        for i in 0..<200 {
            let r1 = Double(i % 20) / 19, r2 = Double(i / 20) / 9
            let spot = Roam.wanderSpot(options: surfaces, band: band, pick: r1, along: r2)
            #expect(spot != nil)
            if let spot {
                #expect(spot.x <= 0.3 * screenWidth, "wander x \(spot.x)")
                #expect(spot.surface.maxX <= band.upperBound)
                #expect(spot.surface.id != "w1")
            }
        }
        // The pref lifts it: Anywhere reaches the right of the screen.
        let all = Roam.band(frame: macbook.frame, visible: macbook.visible, fraction: 1)
        let far = (0..<50).compactMap { Roam.wanderSpot(options: surfaces, band: all, pick: Double($0) / 49, along: 1) }.map(\.x).max() ?? 0
        #expect(far > 0.3 * screenWidth)
    }

    @Test func aTargetOutsideTheBandComesBackInsideIt() {
        let floor = floorOf(macbook.visible)
        let dock = Surface(id: "dock", kind: .dock, y: 70, minX: 300, maxX: 1170)
        // the middle of the Dock (waiting on the owner) is the Dock's part nearest it, in the band
        let kept = Roam.keep(Spot(surface: dock, x: 735), band: band, floor: floor)
        #expect(kept.surface.id == "dock")
        #expect(kept.x <= band.upperBound - Roam.margin)
        #expect(kept.x >= 300)
        // a Dock that doesn't reach the band: the floor at the band's edge
        let farDock = Surface(id: "dock", kind: .dock, y: 70, minX: 600, maxX: 900)
        let k2 = Roam.keep(Spot(surface: farDock, x: 750), band: band, floor: floor)
        #expect(k2.surface.id == "floor")
        #expect(k2.x == band.upperBound - Roam.margin)
        // a home already inside stays where it is
        let home = Spot(surface: floor, x: 200)
        #expect(Roam.keep(home, band: band, floor: floor) == Spot(surface: Roam.clip(floor, to: band)!, x: 200))
    }

    /// A home picked on the right is not pulled back to the left 30 %: the band goes to the home, not the home to the band.
    @Test func everyHomeIsInsideTheBandAroundIt() {
        let floor = floorOf(macbook.visible)
        let dock = Surface(id: "dock", kind: .dock, y: 70, minX: 300, maxX: 1170)
        for home in BodyPrefs.Home.allCases {
            var p = BodyPrefs()
            p.home = home
            for d in [dock, nil] as [Surface?] {
                let spot = p.homeSpot(dock: d, floor: floor)
                let b = Roam.band(around: spot.x, frame: macbook.frame, visible: macbook.visible, fraction: 0.3)
                #expect(b.contains(spot.x), "\(home)")
                #expect(Roam.keep(spot, band: b, floor: floor).x == spot.x, "\(home) \(d == nil ? "no dock" : "dock")")
            }
        }
        var right = BodyPrefs()
        right.home = .screenRight
        #expect(right.homeSpot(dock: dock, floor: floor).x == 1390)
    }

    @Test func aWalkFromInsideNeverLeavesTheBand() {
        // He stands on a ledge that runs far right; the target is a ledge with no overlap.
        let ledge = Surface(id: "w2", kind: .window(owner: "Safari"), y: 500, minX: 100, maxX: 1300)
        let other = Surface(id: "w4", kind: .window(owner: "Notes"), y: 300, minX: 0, maxX: 90)
        let steps = Roam.plan(from: Spot(surface: ledge, x: 380), to: Spot(surface: other, x: 40), band: band)
        #expect(!steps.isEmpty)
        for s in steps {
            switch s {
            case .walk(let x, _): #expect(x <= band.upperBound)
            case .hop(_, let x), .climb(_, let x), .fall(_, let x): #expect(x <= band.upperBound)
            }
        }
        // and the target to the right on the same long ledge stops at the edge
        let right = Roam.plan(from: Spot(surface: ledge, x: 200), to: Spot(surface: ledge, x: 1200), band: band)
        #expect(right == [.walk(toX: band.upperBound - Roam.margin, on: "w2")])
    }

    @Test func outsideAfterAnErrandHeWalksBackOnlyOnceSettled() {
        #expect(!Roam.shouldReturn(x: 900, band: band, settledFor: 5))
        #expect(Roam.shouldReturn(x: 900, band: band, settledFor: Roam.returnAfter))
        #expect(!Roam.shouldReturn(x: 200, band: band, settledFor: 999))
    }
}

@Suite struct RoamPrefsTests {
    @Test func roamDecodesTolerantlyAndClamps() throws {
        let old = try JSONDecoder().decode(BodyPrefs.self, from: Data(#"{"home":"nearLeft","rev":3}"#.utf8))
        #expect(old.roam == 0.3)
        let half = try JSONDecoder().decode(BodyPrefs.self, from: Data(#"{"roam":0.5,"rev":3}"#.utf8))
        #expect(half.roam == 0.5)
        let silly = try JSONDecoder().decode(BodyPrefs.self, from: Data(#"{"roam":9}"#.utf8))
        #expect(silly.roam == 1)
        var p = BodyPrefs()
        p.roam = 1
        let back = try JSONDecoder().decode(BodyPrefs.self, from: try JSONEncoder().encode(p))
        #expect(back.roam == 1)
    }

    @Test func theChoicesSpeakToOwner() {
        #expect(BodyPrefs.roamChoices.map(\.value) == [0.3, 0.5, 1.0])
        #expect(BodyPrefs.roamChoices.first?.title == "Close to home")
    }
}
