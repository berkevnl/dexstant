"""Izgara doldurma oyunları: model yalnızca görünen rakamları okur, çözümü program bulur; hücreler tıklama ve klavyeyle doldurulur."""
import re
import time

import numpy as np

BOXES = {4: ((2, 2),), 6: ((2, 3), (3, 2)), 9: ((3, 3),)}  # kutunun satır ve sütun sayısı; 6x6 iki biçimde de olabiliyor
KEYS = {"up", "down", "left", "right", "tab", "backspace"}


def _solutions(rows, box=None, limit=2) -> list:
    """En çok limit çözüm; en az seçeneği kalan hücreden başlar. Çok uzarsa boş döner."""
    n = len(rows)
    h, w = box or BOXES[n][0]
    stop = time.monotonic() + 2
    rows, found = [r[:] for r in rows], []
    groups = lambda r, c: (("r", r), ("c", c), ("b", r // h, c // w))
    used = {}
    for r in range(n):
        for c in range(n):
            for g in groups(r, c) if rows[r][c] else ():
                if rows[r][c] in used.setdefault(g, set()):
                    return []
                used[g].add(rows[r][c])

    def go():
        if time.monotonic() > stop:
            raise TimeoutError
        best = None
        for r in range(n):
            for c in range(n):
                if not rows[r][c]:
                    free = [d for d in range(1, n + 1) if not any(d in used.get(g, ()) for g in groups(r, c))]
                    if best is None or len(free) < len(best[2]):
                        best = r, c, free
        if best is None:
            found.append([r[:] for r in rows])
            return
        r, c, free = best
        for d in free:
            rows[r][c] = d
            for g in groups(r, c):
                used.setdefault(g, set()).add(d)
            go()
            rows[r][c] = 0
            for g in groups(r, c):
                used[g].discard(d)
            if len(found) >= limit:
                return
    try:
        go()
    except TimeoutError:
        return []
    return found


def _only(rows) -> list | None:
    """Tek çözüm; yoksa ya da birden çoksa None."""
    return next((f[0] for box in BOXES[len(rows)] if len(f := _solutions(rows, box)) == 1), None)


def _glyphs(pixels, first, last, n) -> dict:
    """Yazı olan hücreler → (biçim, renk). Kenar çizgileri dışarıda kalsın diye hücrenin ortasına bakılır."""
    (x0, y0), (x1, y1) = first, last
    dx, dy = (x1 - x0) / (n - 1), (y1 - y0) / (n - 1)
    out = {}
    for r in range(n):
        for c in range(n):
            x, y = x0 + c * dx, y0 + r * dy
            cell = pixels[max(0, round(y - 0.34 * dy)):round(y + 0.34 * dy), max(0, round(x - 0.34 * dx)):round(x + 0.34 * dx)].astype(np.float32)
            if not cell.size:
                continue
            far = np.abs(cell - np.median(cell, axis=(0, 1))).max(axis=2)
            ink = far > 60
            if ink.mean() < 0.015:
                continue
            ys, xs = np.nonzero(ink)
            top, left, h, w = ys.min(), xs.min(), np.ptp(ys) + 1, np.ptp(xs) + 1
            if h < 0.25 * dy:  # köşedeki küçük notlar rakam değildir
                continue
            shape = far[top + (np.arange(16) * h // 16)][:, left + (np.arange(12) * w // 12)] / far.max()
            out[r, c] = np.append(shape.ravel(), 6 * w / h), cell[far > 0.8 * far.max()].mean(axis=0)
    return out


def _groups(cells, same) -> list[list]:
    groups = []
    for cell in cells:
        hit = [g for g in groups if any(same(cell, other) for other in g)]
        groups = [g for g in groups if g not in hit] + [[cell, *(x for g in hit for x in g)]]
    return groups


def _readings(rows, pixels, first, last):
    """(çözülecek, ekranda duran) ızgaralar: modelin okuduğu ve görüntüye bakılarak düzeltilmiş hâlleri. Model rakamı doğru okuyup yanlış sütuna yazabiliyor ya da 6 ile 8'i karıştırabiliyor."""
    if pixels is None:
        yield rows, rows
        return
    seen = _glyphs(pixels, first, last, len(rows))
    fixed = []
    for r, row in enumerate(rows):
        digits, places = [d for d in row if d], [c for c in range(len(row)) if (r, c) in seen]
        fixed.append([digits[places.index(c)] if c in places else 0 for c in range(len(row))] if len(digits) == len(places) else row[:])
    cells = [p for p in seen if fixed[p[0]][p[1]]]
    alike, ties = [r[:] for r in fixed], []
    for group in _groups(cells, lambda a, b: np.abs(seen[a][0] - seen[b][0]).mean() < 0.05):
        said = [fixed[r][c] for r, c in group]
        usual = max(set(said), key=said.count)
        if said.count(usual) > len(said) / 2:
            for r, c in group:
                alike[r][c] = usual
        else:
            ties.append((group, set(said)))
    maybe = [[[v if (r, c) in group else alike[r][c] for c in range(len(rows))] for r in range(len(rows))] for group, said in ties for v in said]  # aynı görünen hücreler aynı rakamdır
    for reading in (*([] if ties else [alike]), *maybe, fixed, rows):  # görüntüyle doğrulanan önce: tek yanlış rakam bambaşka bir çözüm verebiliyor
        yield reading, reading
    # Sonradan girilmiş rakamlar çoğu oyunda başka renktedir ve yanlış olabilir: yalnızca tek renktekilerle denenir
    colors = _groups(cells, lambda a, b: np.abs(seen[a][1] - seen[b][1]).max() < 40)
    if len(colors) > 1:
        for base in ([alike, fixed] if alike != fixed else [fixed]):
            kept = [[[v if (r, c) in group else 0 for c, v in enumerate(row)] for r, row in enumerate(base)] for group in colors]
            good = [k for k in kept if _only(k)]
            if len(good) == 1:
                yield good[0], base


def sudoku(points, text: str, pixels=None) -> list[tuple]:
    """Köşe hücrelerin ortası ile ızgaradan, sırayla yapılacaklar: ("click", x, y) ve ("key", tuş). pixels: noktalarla aynı ölçüde görüntü; okuma hatalarını düzeltir."""
    rows = [[int(c) if c.isdigit() else 0 for c in re.findall(r"\d|[.\-_]", line)] for line in re.split(r"[\n/;]+", text)]
    rows = [r for r in rows if r]
    n = len(rows)
    if n not in BOXES or any(len(r) != n for r in rows) or max(max(r) for r in rows) > n:
        raise ValueError("ızgara okunamadı; 4x4, 6x6 ya da 9x9 olmalı, boş hücre nokta")
    (x0, y0), (x1, y1) = points[0], points[-1]
    dx, dy = (x1 - x0) / (n - 1), (y1 - y0) / (n - 1)
    if dx < 8 or dy < 8 or not 0.8 < dx / dy < 1.25:
        raise ValueError("ızgaranın köşeleri uymuyor, sol üst ve sağ alt hücrenin ortasını yeniden ver")
    for given, shown in _readings(rows, pixels, points[0], points[-1]):
        if answer := _only(given):
            break
    else:  # tek çözümü olmayan ızgara yanlış ya da eksik okunmuştur
        raise ValueError("ızgaranın birden çok çözümü var, eksik okunan rakam var" if any(_solutions(rows, box) for box in BOXES[n]) else
                         "ızgaranın çözümü yok, yanlış okunan ya da yanlış yazılmış rakam var; yanlış yazılanı nokta yap")
    return [what for r in range(n) for c in range(n) if answer[r][c] != shown[r][c]
            for what in (("click", round(x0 + c * dx), round(y0 + r * dy)), ("key", str(answer[r][c])))]


def play(points, text: str) -> list[tuple]:
    """"click 5 click right 3": her click sıradaki noktaya tıklar, ötekiler tuştur. Enter, silme ve kısayol tuşları burada kullanılamaz."""
    words, left, out = text.lower().replace(",", " ").split(), list(points), []
    if words.count("click") != len(left):
        raise ValueError("click sayısı ile nokta sayısı aynı olmalı")
    for word in words[:400]:
        if word == "click":
            out.append(("click", *left.pop(0)))
        elif word in KEYS or len(word) == 1 and word.isascii() and word.isalnum():
            out.append(("key", word))
        else:
            raise ValueError(f"bilinmeyen tuş: {word[:20]}")
    return out
