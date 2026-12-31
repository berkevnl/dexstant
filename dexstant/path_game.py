"""Zip gibi yol çizme oyunları: model ızgarayı okur, yolu program bulur. Dil modelleri bu yolu kafadan çözerken dakikalarca düşünüp yanılıyor."""
import re
import time

import numpy as np


def grid(text: str) -> list[list[int]]:
    """Satır satır ızgara; boş hücre nokta ya da 0."""
    rows = [[int(c) if c.isdigit() else 0 for c in re.findall(r"\d+|[.\-_]", line)] for line in re.split(r"[\n/;|]+", text)]
    rows = [r for r in rows if r]
    if not 2 <= len(rows) <= 15 or not 2 <= len(rows[0]) <= 15 or len({len(r) for r in rows}) > 1:
        raise ValueError("ızgara okunamadı, her satırda aynı sayıda hücre olmalı")
    marks = sorted(n for r in rows for n in r if n)
    if len(marks) < 2 or marks != list(range(1, len(marks) + 1)):
        raise ValueError("ızgaradaki sayılar eksik ya da tekrarlı, yeniden oku")
    return rows


def walls(pixels, first, last, rows: int, cols: int) -> set:
    """Komşu hücrelerin arasındaki kalın çizgiler. Ölçü, aynı görüntüdeki sıradan ızgara çizgileridir."""
    (x0, y0), (x1, y1) = first, last
    dx, dy = (x1 - x0) / (cols - 1), (y1 - y0) / (rows - 1)
    gray = pixels.astype(np.float32).mean(axis=2)
    H, W = gray.shape
    found = {}
    for r in range(rows):
        for c in range(cols):
            x, y = x0 + c * dx, y0 + r * dy
            for down, right in ((0, 1), (1, 0)):
                if r + down >= rows or c + right >= cols:
                    continue
                # sınırı dik kesen 7 ince şerit; sayı yuvarlakları şeridin dışında kalır
                across = np.linspace(0.3, 0.7, max(9, round(0.4 * (dx if right else dy))))
                along = np.linspace(-0.3, 0.3, 7)
                px = x + dx * across[None, :] if right else x + dx * along[:, None]
                py = y + dy * along[:, None] if right else y + dy * across[None, :]
                px, py = np.broadcast_arrays(np.clip(px.round().astype(int), 0, W - 1), np.clip(py.round().astype(int), 0, H - 1))
                strip = gray[py, px]
                differs = np.abs(strip - np.median(strip)).min(axis=0)  # yalnızca boydan boya süren çizgi sayılır
                found[(r, c), (r + down, c + right)] = float(differs.sum())
    usual = float(np.median(list(found.values())))
    return {pair for pair, ink in found.items() if ink > max(150.0, 2.5 * usual)}


def solve(rows: list[list[int]], blocked=frozenset(), limit=6.0, cancel=None) -> list[tuple[int, int]] | None:
    """1'den son sayıya, sayılardan sırayla geçip bütün hücreleri dolduran yol; yoksa None. Hücre kümeleri tam sayının bitleridir."""
    R, C = len(rows), len(rows[0])
    number = {r * C + c: n for r in range(R) for c in range(C) if (n := rows[r][c])}
    order = sorted(number, key=number.get)
    start, end = order[0], order[-1]
    near = [0] * (R * C)
    for r in range(R):
        for c in range(C):
            for q in ((r + 1, c), (r, c + 1)):
                if q[0] < R and q[1] < C and ((r, c), q) not in blocked and (q, (r, c)) not in blocked:
                    near[r * C + c] |= 1 << q[0] * C + q[1]
                    near[q[0] * C + q[1]] |= 1 << r * C + c
    dead, path, stop = set(), [start], time.monotonic() + limit

    def cells(mask):
        while mask:
            yield (mask & -mask).bit_length() - 1
            mask &= mask - 1

    def flood(seed, room):
        seen = todo = seed
        while todo:
            p = (todo & -todo).bit_length() - 1
            todo &= todo - 1
            new = near[p] & room & ~seen
            seen |= new
            todo |= new
        return seen

    def moves(at, free, k):
        """Denenmeye değer sonraki hücreler. k: sıradaki sayının order içindeki yeri."""
        later = sum(1 << p for p in order[k + 1:])
        here, forced = 1 << at, 0
        if flood(here, free) & free != free or not flood(here, free & ~later) >> order[k] & 1:
            return []  # kalan hücreler kopuk ya da sıradaki sayıya ulaşılamıyor
        for p in cells(free):
            exits = near[p] & (free | here)
            many = exits.bit_count()
            if many == 0 or p != end and many == 1:
                return []
            if p != end and many == 2 and exits & here:
                forced |= 1 << p  # şimdi girilmezse bir daha girilip çıkılamaz
        if forced.bit_count() > 1:
            return []
        steps = [p for p in cells(forced or near[at] & free) if not later >> p & 1 and (p != end or free == 1 << end)]
        return sorted(steps, key=lambda p: (near[p] & free).bit_count())

    def go(at, free, k):
        if not free:
            return at == end
        if (at, free) in dead:
            return False
        if time.monotonic() > stop or cancel and cancel.is_set():
            raise TimeoutError
        for p in moves(at, free, k):
            path.append(p)
            if go(p, free & ~(1 << p), k + (p == order[k])):
                return True
            path.pop()
        dead.add((at, free))
        return False
    try:
        return [divmod(p, C) for p in path] if go(start, (1 << R * C) - 1 & ~(1 << start), 1) else None
    except TimeoutError:
        return None


def route(points, text: str, pixels, cancel=None) -> list[tuple[int, int]]:
    """Sol üst ve sağ alt hücrenin ortası ile ızgaradan, sürüklenecek noktalar. Noktalar ve pikseller aynı ölçüdedir."""
    rows = grid(text)
    (x0, y0), (x1, y1) = points[0], points[-1]
    R, C = len(rows), len(rows[0])
    dx, dy = (x1 - x0) / (C - 1), (y1 - y0) / (R - 1)
    if dx < 8 or dy < 8 or not 0.8 < dx / dy < 1.25:
        raise ValueError("ızgaranın köşeleri uymuyor, sol üst ve sağ alt hücrenin ortasını yeniden ver")
    path = solve(rows, walls(pixels, points[0], points[-1], R, C), cancel=cancel)
    if not path:
        raise ValueError("bu ızgaranın yolu bulunamadı, sayıları ve köşeleri yeniden oku")
    return [(round(x0 + c * dx), round(y0 + r * dy)) for r, c in path]
