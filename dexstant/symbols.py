"""Arayüzdeki simge ve logoları (index.html, semboller.js) ekrana doğrudan çizilen yerlerde de kullanır: iki ayrı takım olmasın."""
import functools
import math
import re
from pathlib import Path

PAGE = Path(__file__).parent / "arayuz"
OWN = {  # yalnızca tepsi menüsünde olanlar
    "pencere": ("0 0 20 20", '<rect x="3" y="4" width="14" height="12" rx="2"/><path d="M3 7.500h14"/>'),
    "cikis": ("0 0 20 20", '<path d="M10 3v6.500M6.200 5.600a6 6 0 1 0 7.600 0"/>'),
    "ileri": ("0 0 20 20", '<path d="M8 5l5 5-5 5"/>'),
}
COLORS = {"claude": (0xFFD97757,) * 2, "openrouter": (0xFF7624F4, 0xFFC8FF00), "nvidia": (0xFF5A8F00, 0xFF76B900), "qwen": (0xFF615CED, 0xFF918DFF)}  # açık, koyu; stil.css ile aynı
MARKS = {"antigravity": "gemini", "ollama": "qwen", "openai": "chatgpt", "claude_code": "claude"}  # hesap → logo


def _arc(x1, y1, rx, ry, turn, large, sweep, x2, y2) -> list:
    """SVG yayı (uçları belli elips parçası) → noktalar."""
    if not rx or not ry or (x1, y1) == (x2, y2):
        return [(x2, y2)]
    rx, ry, c, s = abs(rx), abs(ry), math.cos(math.radians(turn)), math.sin(math.radians(turn))
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    a, b = c * dx + s * dy, c * dy - s * dx
    if (grow := math.sqrt((a / rx) ** 2 + (b / ry) ** 2)) > 1:
        rx, ry = rx * grow, ry * grow
    k = math.sqrt(max(0, (rx * ry) ** 2 - (rx * b) ** 2 - (ry * a) ** 2) / ((rx * b) ** 2 + (ry * a) ** 2)) * (-1 if large == sweep else 1)
    p, q = k * rx * b / ry, -k * ry * a / rx
    cx, cy = c * p - s * q + (x1 + x2) / 2, s * p + c * q + (y1 + y2) / 2
    start, end = math.atan2((b - q) / ry, (a - p) / rx), math.atan2((-b - q) / ry, (-a - p) / rx)
    if sweep and end < start:
        end += 2 * math.pi
    elif not sweep and end > start:
        end -= 2 * math.pi
    n = max(3, math.ceil(abs(end - start) / 0.2))
    out = []
    for i in range(1, n + 1):
        t = start + (end - start) * i / n
        u, v = rx * math.cos(t), ry * math.sin(t)
        out.append((c * u - s * v + cx, s * u + c * v + cy))
    return [*out[:-1], (x2, y2)]


def _numbers(cmd, text) -> list:
    if cmd not in "aA":
        return [float(n) for n in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?", text)]
    num, out = r"[\s,]*([-+]?(?:\d+\.?\d*|\.\d+))", []  # bayraklar bitişik yazılabiliyor: "01-4.45"
    for m in re.finditer(num * 3 + r"[\s,]*([01])[\s,]*([01])" + num * 2, text):
        out += map(float, m.groups())
    return out


@functools.lru_cache(maxsize=None)
def outlines(d: str) -> tuple:
    """SVG yolu → ((noktalar, kapalı mı), …)."""
    figures, now, x, y, bend = [], [], 0.0, 0.0, None

    def end(closed):
        if len(now) > 1:
            figures.append((tuple(now), closed))
    for cmd, rest in re.findall(r"([a-zA-Z])([^a-zA-Z]*)", d):
        if cmd in "zZ":
            end(True)
            if now:
                x, y = now[0]
            now = [(x, y)]
            continue
        v, size = _numbers(cmd, rest), {"m": 2, "l": 2, "h": 1, "v": 1, "c": 6, "s": 4, "q": 4, "a": 7}[cmd.lower()]
        for i in range(0, len(v), size):
            p, ox, oy = v[i:i + size], *((x, y) if cmd.islower() else (0.0, 0.0))
            kind = cmd.lower()
            if kind == "m" and i == 0:
                end(False)
                x, y = p[0] + ox, p[1] + oy
                now = [(x, y)]
            elif kind in "ml":
                x, y = p[0] + ox, p[1] + oy
                now.append((x, y))
            elif kind == "h":
                x = p[0] + ox
                now.append((x, y))
            elif kind == "v":
                y = p[0] + oy
                now.append((x, y))
            elif kind == "a":
                points = _arc(x, y, p[0], p[1], p[2], p[3], p[4], p[5] + ox, p[6] + oy)
                now += points
                x, y = points[-1]
            else:
                q = [(p[j] + ox, p[j + 1] + oy) for j in range(0, size, 2)]
                if kind == "q":  # tek denetim noktalı eğri, iki noktalıya çevrilir
                    (ax, ay), last = q
                    q = [(x + (ax - x) * 2 / 3, y + (ay - y) * 2 / 3), (last[0] + (ax - last[0]) * 2 / 3, last[1] + (ay - last[1]) * 2 / 3), last]
                if kind == "s":
                    q.insert(0, (2 * x - bend[0], 2 * y - bend[1]) if bend else (x, y))
                (ax, ay), (bx, by), (cx, cy) = q
                for j in range(1, 11):
                    t = j / 10
                    u = 1 - t
                    now.append((u ** 3 * x + 3 * u * u * t * ax + 3 * u * t * t * bx + t ** 3 * cx, u ** 3 * y + 3 * u * u * t * ay + 3 * u * t * t * by + t ** 3 * cy))
                x, y, bend = cx, cy, (bx, by)
                continue
            bend = None
    end(False)
    return tuple(figures)


@functools.lru_cache(maxsize=None)
def _icon(name) -> tuple:
    """(kutunun boyu, yollar, içi dolu dikdörtgenler)"""
    if name in OWN:
        box, body = OWN[name]
    else:
        box, body = re.search(rf'<symbol id="i-{name}" viewBox="([^"]+)">(.*?)</symbol>', (PAGE / "index.html").read_text(encoding="utf-8"), re.S).groups()
    lines, solid = [], []
    for tag, inside in re.findall(r"<(path|rect|circle)([^>]*)>", body):
        a = dict(re.findall(r'([\w-]+)="([^"]*)"', inside))
        n = lambda k: float(a.get(k, 0))
        if tag == "path":
            lines += outlines(a["d"])
        elif tag == "circle":
            r = n("r")
            lines += outlines(f"M{n('cx') - r} {n('cy')}a{r} {r} 0 1 0 {2 * r} 0a{r} {r} 0 1 0 {-2 * r} 0z")
        elif "fill" in a:
            solid.append((n("x"), n("y"), n("width"), n("height"), n("rx")))
        else:
            x, y, w, h, r = n("x"), n("y"), n("width"), n("height"), n("rx")
            lines += outlines(f"M{x + r} {y}h{w - 2 * r}a{r} {r} 0 0 1 {r} {r}v{h - 2 * r}a{r} {r} 0 0 1 {-r} {r}h{2 * r - w}a{r} {r} 0 0 1 {-r} {-r}v{2 * r - h}a{r} {r} 0 0 1 {r} {-r}z")
    return float(box.split()[2]), tuple(lines), tuple(solid)


def icon(c, name, x, y, size, color):
    """Çizgi simge; x, y sol üst köşesi."""
    box, lines, solid = _icon(name)
    k = size / box
    for points, closed in lines:
        c.line([(x + a * k, y + b * k) for a, b in (*points, *(points[:1] if closed else ()))], color, 1.6 * k)
    for a, b, w, h, r in solid:
        c.round_rect(x + a * k, y + b * k, w * k, h * k, r * k, color)


@functools.lru_cache(maxsize=None)
def _logo(name) -> tuple:
    js = (PAGE / "semboller.js").read_text(encoding="utf-8")
    box = re.search(rf"const BOX = .*?\b{name}: '([^']+)'", js)
    return tuple(map(float, (box[1] if box else "0 0 24 24").split())), outlines(re.search(rf"^  {name}: '([^']+)'", js, re.M)[1])


GEMINI = ((0x08B962, 7, 15.5, 11, 12, 1), (0xF94543, 8, 5.5, 11.5, 11, 1), (0xFABC12, 3.5, 13.5, 17.5, 12, .46))  # semboller.js'teki geçişler


def logo(c, provider, x, y, size, text, light):
    """Hesabın logosu; rengi olmayan logo yazı rengindedir."""
    name = MARKS.get(provider, provider)
    (left, top, box, _), figures = _logo(name)
    k = size / box
    place = lambda a, b: (x + (a - left) * k, y + (b - top) * k)
    shape = [[place(*p) for p in points] for points, _ in figures]
    if name != "gemini":
        return c.shape(shape, COLORS[name][0 if light else 1] if name in COLORS else text)
    c.shape(shape, 0xFF3186FF)
    for color, x1, y1, x2, y2, end in GEMINI:
        c.shape(shape, 0xFF000000 | color, fade=(place(x1, y1), place(x2, y2), end))
