import EdwardCore
import Foundation
import Testing

@Suite struct LiveVoiceTests {
    @Test func talkingOpensTheAppsOwnLiveVoice() {
        #expect(LiveVoice.path(conversation: nil) == "/chat?voice=1")
        #expect(LiveVoice.path(conversation: "") == "/chat?voice=1")
        #expect(LiveVoice.path(conversation: "ab-1") == "/chat?c=ab-1&voice=1")
    }

    @Test func endingItPressesThePagesOwnButton() throws {
        let view = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appendingPathComponent("../../../frontend/components/chat/ContinuousVoiceView.tsx")
        // The Mac's own checkout may hold only desktop/ (the release build's export).
        guard let page = try? String(contentsOf: view, encoding: .utf8) else { return }
        #expect(page.contains(#"ariaLabel="End voice""#))
        #expect(LiveVoice.stop.contains(#"aria-label="End voice""#))
    }

    @Test func theHoverHint() {
        #expect(LiveVoice.hoverHint(live: true, click: .choices) == "Click to stop")
        #expect(LiveVoice.hoverHint(live: false, click: .talk) == "Click to talk")
        #expect(LiveVoice.hoverHint(live: false, click: .choices) == nil)
    }
}

@Suite struct ClickToTalkTests {
    @Test func oneClickTalksWhenTheSettingIsOn() {
        var eggs = EasterEggs()
        #expect(eggs.click(at: 0, one: .talk) == nil)
        #expect(eggs.settle(at: 0.5, one: .talk) == .talk)
        var off = EasterEggs()
        _ = off.click(at: 0)
        #expect(off.settle(at: 0.5, one: BodyPrefs.Click.chat.poke) == .openChat)
        var plain = EasterEggs()
        #expect(plain.click(at: 0, enabled: false, one: .talk) == .talk)
        // two clicks are still a hop
        var two = EasterEggs()
        _ = two.click(at: 0, one: .talk)
        _ = two.click(at: 0.2, one: .talk)
        #expect(two.settle(at: 0.6, one: .talk) == .giggle)
    }

    @Test func aClickNeverListensUnlessOwnerChoseThat() throws {
        #expect(BodyPrefs().click == .choices)
        let was = try JSONDecoder().decode(BodyPrefs.self, from: Data(#"{"clickToTalk":true}"#.utf8))
        #expect(was.click == .choices)
        let talk = try JSONDecoder().decode(BodyPrefs.self, from: JSONEncoder().encode({ var p = BodyPrefs(); p.click = .talk; return p }()))
        #expect(talk.click == .talk)
        let old = try JSONDecoder().decode(BodyPrefs.self, from: Data(#"{"rev":3}"#.utf8))
        #expect(old.click == .choices)
        let no = try JSONDecoder().decode(BodyPrefs.self, from: Data(#"{"clickToTalk":false}"#.utf8))
        #expect(no.click == .chat)
    }
}
