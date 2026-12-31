"""Tepsi menüsünde ne göründüğü. Çizimi menu.py yapar."""
import threading

from . import accounts, openrouter, textfilter
from .dil import say
from .menu import Row
from .steps import ModelError


def name(provider) -> str:
    return "Ollama" if provider == "ollama" else accounts.PROVIDERS[provider][0]


class TrayMenu:
    def __init__(self, assistant, show, settings, pick, set_mic, leave):
        """settings(modeller mi), pick(hesap, model), set_mic(açık mı)"""
        self.a, self.show, self.settings, self.pick, self.set_mic, self.leave = assistant, show, settings, pick, set_mic, leave
        self.keys = {}  # kısayollar: iş → tuşların adı
        self.changed = lambda: None  # açık menünün satırları yenilensin
        self.asked = {}  # hesap → "soruluyor" ya da "alınamadı"

    def main(self) -> list[Row]:
        a = self.a
        if a.teaching:  # karşılama bitmeden yalnızca pencere kullanılır
            return [Row(say("Arayüzü aç"), self.show, icon="pencere"), Row(), Row(say("Çıkış"), self.leave, icon="cikis")]
        rows = [Row(say("Sesli Etkileşimi kapat" if a.session else "Sesli Etkileşim"), a.toggle if a.session or a.ears and not a.listener.busy else None, icon="konus", note=self.keys.get("talk") or "")]
        if a.listener.busy:
            rows.append(Row(say("İşi durdur"), a.stop, icon="stop", note="Esc"))
        rows.append(Row(say("Arayüzü aç"), self.show, icon="pencere", note=self.keys.get("window") or ""))
        if textfilter.wake_phrase and a.ears:
            on = a.mic_on
            rows.append(Row(say("Seslenince dinle"), lambda: self.set_mic(not on), icon="mic", on=on))
        if getattr(getattr(getattr(a, "brain", None), "desk", None), "marks", False):
            rows.append(Row(say("Ekrandaki çizimleri sil"), a.clear_marks, icon="silgi"))
        now = accounts.load()
        if now:
            free = not a.listener.busy  # iş sürerken model değişmez
            id = accounts.model_id(**now)
            title = accounts.model_title(**now) if now["provider"] != "openrouter" else next((m["title"] for m in openrouter.listed(False) if m["id"] == id), id.split("/")[-1])  # menü interneti beklemesin
            model = Row(say("Model"), page=(lambda: self.models(now["provider"])) if free else None, logo=now["provider"], note=title)
        else:
            model = Row(say("Model seç"), lambda: self.settings(True), icon="ayar")
        return [*rows, Row(), model, Row(say("Ayarlar"), self.settings, icon="ayar"), Row(), Row(say("Çıkış"), self.leave, icon="cikis")]

    def models(self, provider) -> list[Row]:
        """Bir hesabın modelleri, altta geçilebilecek öteki hesaplar."""
        back = Row(name(provider), page=self.main, logo=provider, back=True)
        found = accounts.choices(provider)
        if found:
            rows = [Row(m["title"], (lambda: None) if m["on"] else lambda id=m["id"]: self.pick(provider, id), chosen=m["on"]) for m in found]
        else:
            if self.asked.get(provider) != "soruluyor":
                failed = self.asked.pop(provider, None)
                if not failed:
                    self._ask(provider)
            rows = [Row(say("Modeller getiriliyor" if self.asked.get(provider) else "Model listesi alınamadı"))]
        others = [Row(name(p), page=lambda p=p: self.models(p), logo=p) for p in accounts.ready() if p != provider]
        return [back, Row(), *rows, *([Row(), *others] if others else [])]

    def _ask(self, provider):
        self.asked[provider] = "soruluyor"

        def load():
            try:
                found = accounts.choices(provider, load_now=True)
            except (ModelError, OSError):
                found = None
            if found:
                self.asked.pop(provider, None)
            else:
                self.asked[provider] = "alınamadı"
            self.changed()
        threading.Thread(target=load, daemon=True).start()
