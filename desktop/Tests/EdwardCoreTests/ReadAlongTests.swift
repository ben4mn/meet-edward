import XCTest
@testable import EdwardCore

/// Reading along: the panel keeps what the owner has seen, brings
/// thoughts in one at a time, and says how a wake ended.
final class ReadAlongTests: XCTestCase {
    private func line(_ text: String, _ s: Int) -> ThinkingNow.Line { .init(text: text, at: at(s)) }
    private func at(_ s: Int) -> String { String(format: "2026-12-22T20:19:%02d.5+00:00", s) }
    private func live(_ turn: String, _ lines: [ThinkingNow.Line], _ receipts: [ThinkingNow.Receipt] = [], about: String? = "self") -> ThinkingNow {
        ThinkingNow(thinking: .init(turn: turn, about: about, since: at(0), lines: lines, receipts: receipts))
    }
    private func words(_ a: ReadAlong) -> [String] { a.current?.items.map(\.text) ?? [] }

    func testItDecodesWhatTheBackendSends() throws {
        let json = """
        {"thinking": {"turn": "t-1", "source": "mind", "about": "self", "since": "2026-12-22T20:19:00+00:00",
          "lines": [{"text": "One.", "at": "2026-12-22T20:19:01+00:00"}],
          "receipts": [{"tool": "bash", "state": "running", "at": "2026-12-22T20:19:02+00:00"}]},
         "folded": [{"text": "x", "about": null, "at": "x", "tools": 0, "turn": "t-0"}], "recent": [], "now": "x"}
        """
        let now = try JSONDecoder().decode(ThinkingNow.self, from: Data(json.utf8))
        var a = ReadAlong()
        XCTAssertEqual(a.take(now), "t-1", "first seen under way: ask for the whole of it")
        XCTAssertEqual(words(a), ["One.", "Running a command…"])
        XCTAssertEqual(a.current?.headline, "Thinking · following up on something")
        let done = try JSONDecoder().decode(WakeAnswer.self, from: Data("""
        {"id": "t-1", "state": "done", "reason": "self", "started_at": null, "thinking": null,
         "wake": {"at": null, "reason": "self", "outcome": "acted", "line": "I left a note.", "thought_id": "c-1"}}
        """.utf8))
        a.take(done, for: "t-1")
        XCTAssertEqual(a.current?.conclusion, "I left a note.")
        XCTAssertEqual(a.current?.thoughtID, "c-1")
        XCTAssertEqual(words(a), ["One.", "Ran a command"], "nothing still runs once it is over")
        XCTAssertNil(a.unsettled)
    }

    func testNewThoughtsWaitTheirTurn() {
        var a = ReadAlong()
        a.take(live("t", [line("One.", 1)]))
        XCTAssertEqual(words(a), ["One."], "what was there already shows at once")
        a.take(live("t", [line("One.", 1), line("Two.", 2), line("Three.", 4)], [.init(tool: "look", state: "ok", at: at(3))]))
        XCTAssertEqual(words(a), ["One."])
        XCTAssertGreaterThanOrEqual(a.revealNext() ?? 0, 0.7)
        XCTAssertEqual(words(a), ["One.", "Two."])
        a.revealNext(); a.revealNext()
        XCTAssertEqual(words(a), ["One.", "Two.", "Looked at something", "Three."])
        XCTAssertNil(a.revealNext())
        XCTAssertEqual(a.latestLine, "Three.")
    }

    func testAnOlderItemLandingLateHidesNothing() {
        var a = ReadAlong()
        a.take(live("t", [line("One.", 1), line("Three.", 5)]))
        a.take(live("t", [line("One.", 1), line("Three.", 5)], [.init(tool: "bash", state: "ok", at: at(3))]))
        XCTAssertEqual(words(a), ["One.", "Three."])
        a.revealNext()
        XCTAssertEqual(words(a), ["One.", "Ran a command", "Three."])
    }

    func testTheLaneMovingOnKeepsWhatWasRead() {
        var a = ReadAlong()
        a.take(live("t", [line("One.", 1), line("Two.", 2)]))
        a.take(live("t", [line("Two.", 2), line("Three.", 3)]))
        a.revealAll()
        XCTAssertEqual(words(a), ["One.", "Two.", "Three."])
    }

    func testAnEndedWakeStaysAndTheNextStartsUnderIt() {
        var a = ReadAlong()
        a.take(live("t1", [line("One.", 1)]))
        a.take(ThinkingNow(thinking: nil, folded: [.init(turn: "t1", about: "self", lines: [line("One.", 1), line("Last.", 2)])]))
        a.revealAll()
        XCTAssertEqual(words(a), ["One.", "Last."], "the end carries lines no poll saw")
        XCTAssertNil(a.running)
        XCTAssertEqual(a.unsettled, "t1")
        a.take(live("t2", [line("New.", 9)]))
        XCTAssertEqual(a.turns.map(\.id), ["t1", "t2"])
        XCTAssertEqual(a.turns[0].items.count, 2)
        XCTAssertNil(a.unsettled)
        for n in 3...8 { a.take(live("t\(n)", [line("x", 10 + n)])) }
        XCTAssertEqual(a.turns.count, ReadAlong.maxTurns)
        XCTAssertEqual(a.turns.filter(\.running).map(\.id), ["t8"])
    }

    func testOpenedBetweenWakesItHasHisLastOne() {
        var a = ReadAlong()
        XCTAssertNil(a.take(ThinkingNow(thinking: nil, folded: [.init(turn: "t", about: "free", lines: [line("Done thinking.", 1)])])))
        XCTAssertEqual(words(a), ["Done thinking."])
        XCTAssertEqual(a.current?.headline, "Thought · free time")
        XCTAssertNil(a.latestLine, "the menu quotes only a wake that is running")
        a.take(WakeAnswer(state: "gone"), for: "t")
        XCTAssertEqual(a.unsettled, "t", "its row may still be on the way")
        a.giveUp(on: "t")
        XCTAssertNil(a.unsettled)
    }

    func testAWakeAboutAMessageSaysNothingOfIt() {
        var a = ReadAlong()
        a.take(live("t", [], about: "speak"))
        XCTAssertEqual(a.current?.emptyLine, "Looking into something I noticed.")
        XCTAssertEqual(ReadAlong.label("some_new_tool", "running"), "Working…", "never a raw tool name")
        XCTAssertEqual(ReadAlong.label("web_search", "error"), "Searched the web, but it failed")
    }

    func testOlderLinesFadeButStayReadable() {
        XCTAssertEqual(ReadAlong.opacity(index: 9, count: 10), 1)
        XCTAssertGreaterThanOrEqual(ReadAlong.opacity(index: 0, count: 100), 0.59)
    }
}
