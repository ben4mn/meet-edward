"""The stage reads with one piece and with eight."""

import itertools

import pytest

from services import screen_service as ss


def _place(pieces, me=None):
    scene, w1 = ss.normalize_scene(pieces, me=me, why="")
    placed, me_out, w2 = ss.place_scene(scene)
    return placed, me_out, w1 + w2


def _rect(r):
    return (r["x"], r["y"], r["w"], r["h"])


def _overlap(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah


def _area(placed):
    return sum(p["rect"]["w"] * p["rect"]["h"] for p in placed)


EIGHT = [
    {"kind": "clock", "id": "clock", "place": "top-left", "size": "s"},
    {"kind": "calendar", "id": "cal", "place": "top-right"},
    {"kind": "pets", "id": "pets", "place": "bottom-right", "size": "s"},
    {"kind": "heartbeat", "id": "hb", "place": "right"},
    {"kind": "vitals", "id": "vit", "place": "top"},
    {"kind": "note", "id": "note", "place": "left", "title": "A thought", "body": "x"},
    {"kind": "stat", "id": "stat", "place": "center", "value": "$3.12"},
    {"kind": "list", "id": "list", "place": "bottom", "title": "Groceries", "items": ["Oat milk"]},
]


@pytest.mark.unit
class TestLayoutByCount:
    def test_a_lone_piece_is_drawn_larger_than_asked(self):
        # Production's scene: one words piece, size l, center.
        placed, me, warnings = _place([{"kind": "words", "text": "Sunday. The shortest day is tomorrow.",
                                        "place": "center", "size": "l"}])
        assert placed[0]["size"] == "xl" and placed[0]["asked"] == "l"
        assert ss.region(placed[0]["rect"]) == "center"
        assert not _overlap(_rect(placed[0]["rect"]), _rect(me["rect"]))
        assert not any("smaller" in w or "moved" in w or "left off" in w for w in warnings)

    def test_a_lone_small_card_fills_its_corner(self):
        placed, _, _ = _place([{"kind": "calendar", "place": "top-right"}])  # M by default
        assert placed[0]["size"] == "xl"
        assert ss.region(placed[0]["rect"]) in ("top-right", "right")
        assert _area(placed) >= 2 * 7 * 6  # At least twice the asked m (7x6)

    def test_two_pieces_are_drawn_a_step_larger(self):
        placed, _, _ = _place([
            {"kind": "clock", "place": "top-left", "size": "s"},
            {"kind": "calendar", "place": "top-right"},
        ])
        assert [p["size"] for p in placed] == ["m", "l"]
        assert [p.get("asked") for p in placed] == ["s", "m"]

    def test_three_or_four_pieces_land_as_asked(self):
        placed, _, warnings = ss.place_scene(ss.default_scene())
        assert warnings == [] and [p["size"] for p in placed] == ["s", "m", "s"]
        assert all("asked" not in p for p in placed)

    def test_a_grown_piece_never_leaves_its_region(self):
        for place in sorted(ss.PLACES):
            base, _, _ = _place([{"kind": "note", "body": "x", "place": place},
                                 {"kind": "clock", "place": "top-left" if place != "top-left" else "bottom-right"},
                                 {"kind": "stat", "value": "1", "place": "bottom"}])
            alone, _, _ = _place([{"kind": "note", "body": "x", "place": place}])
            assert ss.region(alone[0]["rect"]) == ss.region(base[0]["rect"]), place

    def test_his_own_cells_are_never_scaled(self):
        placed, _, _ = _place([{"kind": "note", "body": "x", "place": {"x": 2, "y": 2, "w": 5, "h": 3}}])
        assert _rect(placed[0]["rect"]) == (2, 2, 5, 3) and "asked" not in placed[0]

    def test_eight_default_pieces_all_fit_drawn_smaller(self):
        placed, me, warnings = _place(EIGHT)
        assert len(placed) == 8, warnings
        assert not any("left off" in w for w in warnings)
        rects = [_rect(p["rect"]) for p in placed] + [_rect(me["rect"])]
        for a, b in itertools.combinations(rects, 2):
            assert not _overlap(a, b)
        assert any(p.get("asked") for p in placed)  # A crowded stage draws smaller
        assert any("crowded" in w for w in warnings)  # And says so, as a fact

    def test_every_count_lands_without_overlap(self):
        for n in range(1, 9):
            placed, me, _ = _place(EIGHT[:n])
            rects = [_rect(p["rect"]) for p in placed] + [_rect(me["rect"])]
            for a, b in itertools.combinations(rects, 2):
                assert not _overlap(a, b), n
            assert len(placed) == n, n

    def test_fewer_pieces_never_draw_smaller(self):
        # The share of the stage the pieces take does not fall as pieces leave.
        sizes = [_area(_place(EIGHT[:n])[0]) / n for n in range(1, 9)]
        assert sizes[0] > sizes[2] and sizes[1] > sizes[3]

    def test_placement_is_deterministic(self):
        for n in range(1, 9):
            a = _place(EIGHT[:n])
            b = _place([dict(p) for p in EIGHT[:n]])
            assert a == b, n

    def test_the_reply_says_a_piece_was_drawn_larger(self):
        placed, me, _ = _place([{"kind": "calendar", "place": "top-right"}])
        assert "drawn xl" in ss.describe_placed(placed, me)


@pytest.mark.unit
class TestHeStandsByWhatHeLooksAt:
    def test_on_the_floor_he_stands_under_what_he_looks_at(self):
        placed, me, _ = _place([
            {"kind": "clock", "id": "clock", "place": "top-left", "size": "s"},
            {"kind": "note", "id": "plan", "place": "bottom-right", "body": "Saturday", "size": "s"},
            {"kind": "calendar", "id": "cal", "place": "top-right"},
        ], me={"at": "floor", "look": "cal"})
        cal = next(p for p in placed if p["id"] == "cal")["rect"]
        mid = me["rect"]["x"] + me["rect"]["w"] / 2
        assert me["at"] == "floor" and me["look"] == "cal"
        assert abs(mid - (cal["x"] + cal["w"] / 2)) <= 6  # Nearer the calendar than his stock spot (x 4)
        assert me["rect"]["x"] > ss.FLOOR_X
        rects = [_rect(p["rect"]) for p in placed]
        assert not any(_overlap(_rect(me["rect"]), r) for r in rects)

    def test_a_spot_of_his_own_wins(self):
        _, me, _ = _place([{"kind": "calendar", "id": "cal", "place": "top-right"}],
                          me={"at": "floor", "x": 2, "look": "cal"})
        assert me["rect"]["x"] == 2

    def test_looking_at_owner_keeps_his_spot(self):
        _, me, _ = _place([{"kind": "calendar", "id": "cal", "place": "top-right"}], me={"look": "owner"})
        assert me["rect"]["x"] == ss.FLOOR_X
