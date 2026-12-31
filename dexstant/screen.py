"""Bir pencerenin öğelerini Windows erişilebilirlik ağacından tek seferde okur ve arka planda kullanır."""
from dataclasses import dataclass, field

from . import windows
from .textfilter import lower_tr
from .windows import H

MAX_ELEMENTS = 120
_TYPES = {50000: "Button", 50002: "CheckBox", 50003: "ComboBox", 50004: "Edit", 50005: "Link", 50007: "ListItem",
          50011: "MenuItem", 50013: "RadioButton", 50019: "Tab", 50024: "TreeItem", 50030: "Document", 50031: "SplitButton"}


@dataclass(frozen=True)
class Element:
    id: int
    kind: str
    name: str
    rect: tuple  # sol, üst, sağ, alt
    password: bool = False


@dataclass
class Snapshot:
    hwnd: int
    title: str
    elements: list = field(default_factory=list)
    others: list = field(default_factory=list)  # öteki açık pencereler: (hwnd, başlık)

    def get(self, id):
        return next((e for e in self.elements if e.id == id), None)

    def fingerprint(self):
        return self.title, tuple((e.kind, e.name, e.rect) for e in self.elements)

    def describe(self):
        lines = [f'[{e.id}] {e.kind} "{e.name[:80]}"' for e in self.elements]
        others = "\n".join(f'[{i}] "{t[:80]}"' for i, (_, t) in enumerate(self.others, 1))
        return (f'Çalışılan pencere: "{self.title}"\n' + ("\n".join(lines) or "(okunabilen öğe yok)")
                + (f"\n\nÖteki açık pencereler (use_window için):\n{others}" if others else ""))


class ScreenReader:
    """COM nesneleri iş parçacığına bağlıdır; kullanılacağı iş parçacığında oluşturulmalı."""

    def __init__(self):
        import comtypes
        import comtypes.client
        try:
            comtypes.CoInitialize()
        except OSError:
            pass
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        self.U = U
        self.uia = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
        cache = self.uia.CreateCacheRequest()
        for p in (U.UIA_NamePropertyId, U.UIA_ControlTypePropertyId, U.UIA_BoundingRectanglePropertyId, U.UIA_IsPasswordPropertyId):
            cache.AddProperty(p)
        self.cache = cache
        types = None
        for t in _TYPES:
            c = self.uia.CreatePropertyCondition(U.UIA_ControlTypePropertyId, t)
            types = c if types is None else self.uia.CreateOrCondition(types, c)
        shown = self.uia.CreateAndCondition(
            self.uia.CreatePropertyCondition(U.UIA_IsOffscreenPropertyId, False),
            self.uia.CreatePropertyCondition(U.UIA_IsEnabledPropertyId, True))
        self.cond = self.uia.CreateAndCondition(types, shown)

    def snapshot(self, hwnd: int) -> Snapshot:
        self.live = {}
        snap = Snapshot(hwnd, windows.title(hwnd) if hwnd else "")
        if not hwnd:
            return snap
        try:
            found = self.uia.ElementFromHandle(hwnd).FindAllBuildCache(self.U.TreeScope_Descendants, self.cond, self.cache)
            count = found.Length
        except Exception:  # pencere okuma sırasında kapanabilir
            return snap
        for i in range(count):
            if len(snap.elements) >= MAX_ELEMENTS:
                break
            e = found.GetElement(i)
            r = e.CachedBoundingRectangle
            if r.right - r.left < 3 or r.bottom - r.top < 3:
                continue
            id = len(snap.elements) + 1
            self.live[id] = e
            snap.elements.append(Element(id, _TYPES[e.CachedControlType], (e.CachedName or "").replace("\n", " ").strip(),
                                         (r.left, r.top, r.right, r.bottom), bool(e.CachedIsPassword)))
        return snap

    # --- arka planda kullanım: imleç oynamaz, pencere öne gelmez ---

    def _pattern(self, e, name):
        try:
            p = e.GetCurrentPattern(getattr(self.U, f"UIA_{name}PatternId"))
            return p.QueryInterface(getattr(self.U, f"IUIAutomation{name}Pattern")) if p else None
        except Exception:
            return None

    def still_there(self, el: Element) -> bool:
        """Öğe hâlâ aynı mı? Ekran arada değiştiyse yanlış düğmeye basılmasın."""
        try:
            return (self.live[el.id].CurrentName or "").replace("\n", " ").strip() == el.name
        except Exception:
            return False

    def rect(self, el: Element) -> tuple:
        """Öğenin şu anki yeri; pencere öne gelirken kaymış olabilir."""
        r = self.live[el.id].CurrentBoundingRectangle
        return (r.left, r.top, r.right, r.bottom) if r.right > r.left else el.rect

    def in_password(self) -> bool:
        try:
            return bool(self.uia.GetFocusedElement().CurrentIsPassword)
        except Exception:
            return False

    def click(self, id: int) -> bool:
        """Öğeye doğrudan basar. Öğe bunu desteklemiyorsa False."""
        e = self.live[id]
        for name, act in (("Invoke", lambda p: p.Invoke()), ("SelectionItem", lambda p: p.Select()), ("Toggle", lambda p: p.Toggle()),
                          ("ExpandCollapse", lambda p: p.Collapse() if p.CurrentExpandCollapseState == 1 else p.Expand())):
            p = self._pattern(e, name)
            if p:
                act(p)
                return True
        return False

    def open(self, id: int) -> bool:
        """Dosya, klasör ya da kısayolu imleçsiz açar (Windows'un o öğe için varsayılan eylemi)."""
        p = self._pattern(self.live[id], "LegacyIAccessible")
        if not p or not p.CurrentDefaultAction:
            return False
        p.DoDefaultAction()
        return True

    def type(self, el: Element, text: str) -> bool:
        """Metni kutuya koyar. Kutudaki yazının yerine geçer; belgelerde sona ekler."""
        e = self.live[el.id]
        p = self._pattern(e, "Value")
        if p and not p.CurrentIsReadOnly:
            old = p.CurrentValue or ""
            p.SetValue(old + text if el.kind == "Document" or "\n" in old or "\r" in old else text)
            return True
        hwnd = e.CurrentNativeWindowHandle
        if hwnd and "edit" in (e.CurrentClassName or "").lower():
            windows.user32.SendMessageW(H(hwnd), 0x00B1, H(-1), H(-1))  # imleci sona al
            data = text.replace("\n", "\r").encode("utf-16-le", "ignore")
            for i in range(0, len(data), 2):
                windows.user32.PostMessageW(H(hwnd), 0x0102, H(int.from_bytes(data[i:i + 2], "little")), H(1))
            return True
        return False

    def scroller(self, hwnd: int):
        """Penceredeki en büyük kaydırılabilir alan: (öğe, kaydırma kalıbı); yoksa None."""
        cond = self.uia.CreatePropertyCondition(self.U.UIA_IsScrollPatternAvailablePropertyId, True)
        found = self.uia.ElementFromHandle(hwnd).FindAll(self.U.TreeScope_Subtree, cond)
        best, area = None, 0
        for i in range(min(found.Length, 40)):
            e = found.GetElement(i)
            p = self._pattern(e, "Scroll")
            if p and p.CurrentVerticallyScrollable:
                r = e.CurrentBoundingRectangle
                if (r.right - r.left) * (r.bottom - r.top) > area:
                    best, area = (e, p), (r.right - r.left) * (r.bottom - r.top)
        return best

    def place(self, pane) -> float:
        """Kaydırma çubuğunun yeri: 0 en üst, 100 en alt."""
        return round(pane[1].CurrentVerticalScrollPercent, 2)

    def height(self, pane) -> int:
        r = pane[0].CurrentBoundingRectangle
        return r.bottom - r.top

    def scroll(self, pane, direction: str, part: float):
        """Görünen alanın part kadarını kaydırır; imleç oynamaz."""
        p, sign = pane[1], -1 if direction == "up" else 1
        view = p.CurrentVerticalViewSize
        try:
            p.SetScrollPercent(-1, max(0.0, min(100.0, p.CurrentVerticalScrollPercent + sign * part * view / max(0.01, 100 - view) * 100)))
        except Exception:  # bazı uygulamalar yalnızca sayfa sayfa kaydırır
            p.Scroll(2, 0 if direction == "up" else 3)

    def find_text(self, pane, text: str, direction: str) -> list:
        """Alanda bu yazıyı taşıyan öğeler, en uygunu başta: önce istenen yöndekiler, sonra öteki yöndekiler, en son zaten görünenler."""
        want, area = " ".join(lower_tr(text).split()), pane[0].CurrentBoundingRectangle
        named = self.uia.CreateNotCondition(self.uia.CreatePropertyCondition(self.U.UIA_NamePropertyId, ""))
        found, hits = pane[0].FindAllBuildCache(self.U.TreeScope_Descendants, named, self.cache), []
        for i in range(found.Length):
            e = found.GetElement(i)
            name = " ".join(lower_tr(e.CachedName or "").split())
            if want in name and len(name) < len(want) + 200:
                r = e.CachedBoundingRectangle
                side = "down" if r.top >= area.bottom else "up" if r.bottom <= area.top else ""
                hits.append((0 if side == direction else 1 if side else 2, name != want, i, e))
        if not hits and (p := self._pattern(pane[0], "Text")):  # yazı birkaç parçaya bölünmüş olabilir
            t = p.DocumentRange.FindText(text, False, True)
            return [t.GetEnclosingElement()] if t else []
        return [h[-1] for h in sorted(hits, key=lambda h: h[:3])]

    def show(self, e) -> bool:
        """Öğeyi görünür alana getirir. Kendisi bunu bilmiyorsa onu içeren öğeye söylenir."""
        for _ in range(4):
            if not e:
                break
            if p := self._pattern(e, "ScrollItem"):
                p.ScrollIntoView()
                return True
            e = self.uia.ControlViewWalker.GetParentElement(e)
        return False

    def in_view(self, pane, e) -> bool:
        r, a = e.CurrentBoundingRectangle, pane[0].CurrentBoundingRectangle
        return r.bottom > r.top and r.top < a.bottom and r.bottom > a.top
