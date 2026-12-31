"""Sudoku ve hücre doldurma: çözüm, tıklama ve tuş sırası."""
import threading

import numpy as np
import pytest

from dexstant import actions, grid_game as g, windows
from dexstant.agent import NEEDS_FRONT, _clean
from dexstant.screen import Element, Snapshot

NINE = "53..7....\n6..195...\n.98....6.\n8...6...3\n4..8.3..1\n7...2...6\n.6....28.\n...419..5\n....8..79"


def test_sudoku_fills_only_empty_cells_with_the_right_digits():
    moves = g.sudoku([(20, 20), (340, 340)], NINE)
    assert len(moves) == 2 * NINE.count(".") and moves[:4] == [("click", 100, 20), ("key", "4"), ("click", 140, 20), ("key", "6")]
    board = [[int(c) if c != "." else 0 for c in line] for line in NINE.split("\n")]
    for (_, x, y), (_, d) in zip(moves[::2], moves[1::2]):
        board[(y - 20) // 40][(x - 20) // 40] = int(d)
    assert all(sorted(r) == list(range(1, 10)) for r in [*board, *zip(*board)])


@pytest.mark.parametrize("text,why", [(". " * 9 + "\n" + "\n".join([". " * 9] * 8), "birden çok"), (NINE.replace("53..7", "55..7"), "çözümü yok"), ("1 2\n3 4", "okunamadı"), (NINE.replace("5", "", 1), "okunamadı")])
def test_misread_grids_are_reported_not_filled(text, why):
    with pytest.raises(ValueError, match=why):
        g.sudoku([(20, 20), (340, 340)], text)


def test_play_mixes_clicks_and_keys_but_never_risky_keys():
    assert g.play([(1, 2), (3, 4)], "click 5 click a right") == [("click", 1, 2), ("key", "5"), ("click", 3, 4), ("key", "a"), ("key", "right")]
    for bad in ("click enter", "click ctrl+a", "click delete", "click space", "click click"):
        with pytest.raises(ValueError):
            g.play([(1, 2)], bad)


@pytest.fixture
def desk(monkeypatch):
    d = actions.Desktop.__new__(actions.Desktop)
    d.cancel, d.target, d.view, d.did = threading.Event(), 7, (7, (0, 0, 400, 400), (0, 0, 400, 400), 1), []
    monkeypatch.setattr(d, "in_password", lambda: False)
    monkeypatch.setattr(d, "_show", lambda h: None)
    monkeypatch.setattr(windows, "rect", lambda h: (0, 0, 400, 400))
    monkeypatch.setattr(windows, "is_desktop", lambda h: False)
    monkeypatch.setattr(windows, "belongs", lambda h, x, y: True)
    monkeypatch.setattr(windows, "foreground", lambda: 7)
    monkeypatch.setattr(windows, "pixels", lambda h: None)
    monkeypatch.setattr(actions, "glide", lambda *a: None)
    monkeypatch.setattr(actions, "tap", lambda x, y: d.did.append((x, y)))
    monkeypatch.setattr(actions, "press", lambda k: d.did.append(k))
    return d


ARGS = {"points": [(20, 20), (340, 340)], "name": "Sudoku", "text": NINE}


def test_sudoku_is_typed_with_the_keyboard_in_one_step(desk):
    assert desk._by_hand("sudoku", ARGS, Snapshot(7, "x", [])) == "yapıldı"
    assert len(desk.did) == 2 * NINE.count(".") and desk.did[:2] == [(100, 20), "4"]


def test_filling_stops_when_another_window_comes_forward(desk, monkeypatch):
    monkeypatch.setattr(windows, "foreground", lambda: 8)
    with pytest.raises(OSError):
        desk._by_hand("sudoku", ARGS, Snapshot(7, "x", []))
    assert desk.did == [(100, 20)]


def test_filling_never_touches_password_fields_or_works_in_background(desk):
    snap = Snapshot(7, "x", [Element(1, "Edit", "Parola", (90, 10, 110, 30), True)])
    assert "parola" in desk._by_hand("play", {"points": [(100, 20)], "name": "x", "text": "click 5"}, snap) and desk.did == []
    assert desk._behind("sudoku", ARGS, snap) == NEEDS_FRONT


def test_model_output_for_the_new_steps_is_checked():
    assert _clean("play", {"points": [(1, 2)], "text": "click 5"})["points"] == [(1, 2)]
    assert _clean("sudoku", {"points": [(1, 2)], "text": NINE}) is None


FONT = {"1": "010110010010111", "2": "111001111100111", "3": "111001111001111", "4": "101101111001001", "5": "111100111001111", "6": "111100111101111", "7": "111001010010010", "8": "111101111101111", "9": "111101111001111"}


def photo(rows, blue=()):
    """40 piksellik hücreler; blue: kullanıcının sonradan yazdığı hücreler."""
    p = np.full((400, 400, 3), 250, np.uint8)
    p[20:381:40, 20:381] = p[20:381, 20:381:40] = 120
    for r, line in enumerate(rows):
        for c, d in enumerate(line):
            if d != ".":
                bits = np.array([int(b) for b in FONT[d]], bool).reshape(5, 3).repeat(4, 0).repeat(4, 1)
                p[30 + r * 40:50 + r * 40, 34 + c * 40:46 + c * 40][bits] = (220, 110, 0) if (r, c) in blue else (20, 20, 20)
    return p


CORNERS = [(40, 40), (360, 360)]


def filled(text, seen, blue=()):
    board = [[int(c) if c != "." else 0 for c in line] for line in seen]
    moves = g.sudoku(CORNERS, text, photo(seen, blue))
    for (_, x, y), (_, d) in zip(moves[::2], moves[1::2]):
        board[(y - 40) // 40][(x - 40) // 40] = int(d)
    return board


def test_reading_mistakes_are_corrected_from_the_picture():
    rows = NINE.split("\n")
    right = filled(NINE, rows)
    assert filled(NINE.replace("6..195...", ".6.195..."), rows) == right  # rakam yan sütuna yazılmış
    assert filled(NINE.replace("8...6...3", "8...6...8"), rows) == right  # 3, 8 sanılmış


def test_wrong_digits_typed_earlier_are_overwritten():
    rows = NINE.split("\n")
    seen = ["534.7....", *rows[1:4], "4..853..1", *rows[5:]]
    seen[2] = "798....6."  # yanlış: doğrusu 1
    assert filled("\n".join(seen), seen, {(0, 2), (2, 0), (4, 4)}) == filled(NINE, rows)


def test_six_by_six_boxes_can_stand_upright():
    full = [[1, 2, 3, 4, 5, 6], [3, 4, 5, 6, 1, 2], [5, 6, 1, 2, 3, 4], [2, 1, 4, 3, 6, 5], [4, 3, 6, 5, 2, 1], [6, 5, 2, 1, 4, 3]]
    text = "\n".join("".join("." if (r + c) % 4 == 0 else str(v) for c, v in enumerate(line)) for r, line in enumerate(full))
    assert [int(k) for w, k, *_ in g.sudoku([(20, 20), (220, 220)], text) if w == "key"] == [v for r, line in enumerate(full) for c, v in enumerate(line) if (r + c) % 4 == 0]
