"""Zip bulmacası: ızgarayı model okur, duvarları ve yolu program bulur."""
import json
import threading

import numpy as np
import pytest

from dexstant import path_game
from dexstant.agent import _clean, describe
from dexstant.steps import to_call

EASY = "1 . .\n. . .\n. 2 3"
C = 40


def draw(rows, cols, thick=()):
    """İnce ızgara çizgileri, istenen kenarlarda kalın duvar."""
    p = np.full((rows * C + 20, cols * C + 20, 3), 250, np.uint8)
    for i in range(rows + 1):
        p[10 + i * C, 10:10 + cols * C] = 200
    for i in range(cols + 1):
        p[10:10 + rows * C, 10 + i * C] = 200
    for (r, c), (r2, c2) in thick:
        if r == r2:
            p[10 + r * C:10 + (r + 1) * C, 10 + c2 * C - 2:10 + c2 * C + 3] = 20
        else:
            p[10 + r2 * C - 2:10 + r2 * C + 3, 10 + c * C:10 + (c + 1) * C] = 20
    return p


def ends(rows, cols):
    return (10 + C // 2, 10 + C // 2), (10 + cols * C - C // 2, 10 + rows * C - C // 2)


def test_path_visits_every_cell_and_numbers_in_order():
    rows = path_game.grid("1 . . 2\n. . . .\n. . . .\n4 . . 3")
    path = path_game.solve(rows)
    assert len(path) == len(set(path)) == 16 and all(abs(a - c) + abs(b - d) == 1 for (a, b), (c, d) in zip(path, path[1:]))
    assert [rows[r][c] for r, c in path if rows[r][c]] == [1, 2, 3, 4]


def test_only_thick_lines_are_walls_and_the_path_goes_around():
    wall = ((0, 0), (0, 1))
    assert path_game.walls(draw(3, 3, [wall]), *ends(3, 3), 3, 3) == {wall} and not path_game.walls(draw(3, 3), *ends(3, 3), 3, 3)
    points = path_game.route(ends(3, 3), "1 . .\n. . .\n. . 2", draw(3, 3, [wall]))
    assert points[0] == (30, 30) and points[1] == (30, 70) and points[-1] == (110, 110) and len(points) == 9


@pytest.mark.parametrize("text", ["", "1 . .\n. 2", "1 . .\n. . .\n. . 3", "1 1 .\n. . .\n. . 2", "1 2 .\n. . .\n. . ."])
def test_misread_grid_draws_nothing(text):
    with pytest.raises(ValueError):
        path_game.route(ends(3, 3), text, draw(3, 3))


def test_search_stops_when_cancelled():
    stop = threading.Event()
    stop.set()
    assert path_game.solve(path_game.grid(EASY), cancel=stop) is None


def test_model_answer_becomes_a_step():
    name, args = to_call(json.dumps({"action": "solve_path", "points": [{"x": 5, "y": 6}, {"x": 90, "y": 91}], "text": EASY}))
    args = _clean(name, args)
    assert name == "solve_path" and args == {"points": [(5, 6), (90, 91)], "name": "Zip", "text": EASY}
    assert describe(name, args, None) == "Yol çözülüyor" and _clean(name, {"points": [(1, 2)], "text": EASY}) is None
