from dexstant.canvas import Canvas, fit, text_width, wrap
from dexstant.overlay import Pill, outline, part


def test_nothing_but_the_drawing_is_painted():
    c = Canvas(300, 200)
    c.line([(100, 100), (200, 100)], 0xFFF3C24F, 6)
    assert c.alpha(150, 100) == 255
    assert [c.alpha(*p) for p in ((0, 0), (299, 199), (150, 50), (20, 100))] == [0, 0, 0, 0]
    c.close()


def test_long_text_is_shortened_to_fit():
    assert fit("kısa", 20, 500) == "kısa"
    t = fit("çok uzun bir cümle " * 20, 20, 300)
    assert t.endswith("…") and text_width(t, 20) <= 300


def test_pill_follows_voice_but_not_typed_questions():
    p = Pill()
    p.event("state", "listening", 0)
    assert p.on and p.text == "Dinliyorum"
    p.event("state", "idle", 1)
    assert p.until == 1
    p = Pill()
    for kind, data in (("job", {"voice": False}), ("heard", "saat kaç"), ("reply", "20:00"), ("state", "idle")):
        p.event(kind, data, 0)
    assert not p.on


def test_shapes_and_partial_lines():
    assert len(outline("ok", [(0, 0), (100, 0)])) == 2
    assert outline("kutu", [(0, 0), (10, 20)])[0][2] == (10, 20)
    assert part([(0, 0), (10, 0), (10, 10)], 0.75) == [(0, 0), (10, 0), (10, 5)]


def test_spoken_reply_stays_long_enough_to_read():
    for reply, gone in (("Saat 20:00.", 12.6), ("a" * 84, 17.3)):
        p = Pill()
        for kind, data in (("state", "listening"), ("job", {"voice": True}), ("state", "thinking"), ("heard", "soru"), ("reply", reply), ("state", "idle")):
            p.event(kind, data, 10)
        p.tick(gone - 0.2)
        assert (p.on, p.text) == (True, reply)
        p.tick(gone)
        assert not p.on


def test_reply_stays_readable_while_listening_goes_on():
    p = Pill()
    for kind, data in (("state", "listening"), ("job", {"voice": True}), ("heard", "saat kaç"), ("reply", "Saat 20:00."), ("state", "listening")):
        p.event(kind, data, 10)
    p.tick(12)
    assert (p.on, p.text, p.mode) == (True, "Saat 20:00.", "listen")
    p.tick(13)
    assert (p.on, p.text) == (True, "Dinliyorum")


def test_long_reply_is_wrapped():
    lines = wrap("çok uzun bir cümle " * 30, 20, 300)
    assert len(lines) == 3 and lines[-1].endswith("…") and all(text_width(t, 20) <= 300 for t in lines)
    assert wrap("kısa", 20, 300) == ["kısa"] and wrap("", 20, 300) == [""]


def test_ink_follows_requested_color_and_stays_readable():
    from dexstant.overlay import INK, ink
    assert ink("")[0] == INK and ink("#ff0000")[0] == 0xFFFF0000
    assert ink("#000080")[2] == 0xFFFFFFFF and ink("#ffffff")[2] == 0xFF172024  # koyuya açık, açığa koyu kenar


def test_shown_text_follows_a_language_change(monkeypatch):
    from dexstant import dil
    monkeypatch.setattr(dil, "current", "en")
    listening, asking, saved = Pill(), Pill(), Pill()
    listening.event("state", "listening", 0)
    asking.voice = True
    asking.event("question", "Silinsin mi?", 0)
    saved.event("saved_job", {"state": "start", "name": "Sabah"}, 0)
    assert listening.text == "Listening"
    for language in dil.LANGUAGES:
        dil.use(language)
        assert listening.text == dil.say("Dinliyorum") and asking.text == dil.say("Silinsin mi? Evet ya da hayır de.")
        assert saved.text == dil.say("Kayıtlı iş “Sabah” yapılıyor")
    dil.use("tr")
    assert listening.text == "Dinliyorum"


def test_muted_question_does_not_ask_for_a_spoken_answer():
    p = Pill()
    p.voice, p.muted = True, True
    p.event("question", "Silinsin mi?", 0)
    assert p.text == "Silinsin mi?"


def test_pill_colors_match_the_sample_on_the_welcome_page():
    """Karşılamadaki örnek gösterge (#kap) gerçeğiyle aynı renkte, iki temada da."""
    import re
    from pathlib import Path
    from dexstant import overlay
    css = (Path(overlay.__file__).parent / "arayuz" / "stil.css").read_text(encoding="utf-8")
    light, dark = re.search(r"#kap \{.*?background: light-dark\(#(\w+), #(\w+)\)", css).groups()
    assert (int(light, 16), int(dark, 16)) == (overlay.LIGHT.back & 0xFFFFFF, overlay.DARK.back & 0xFFFFFF)
    lum = lambda c: sum(w * ((v / 255 / 12.92) if v <= 10 else ((v / 255 + 0.055) / 1.055) ** 2.4) for w, v in zip((0.2126, 0.7152, 0.0722), (c >> 16 & 255, c >> 8 & 255, c & 255)))
    contrast = lambda a, b: (max(lum(a), lum(b)) + 0.05) / (min(lum(a), lum(b)) + 0.05)
    for look in (overlay.LIGHT, overlay.DARK):
        assert contrast(look.text, look.back) > 7 and contrast(look.faint, look.back) > 4.5 and contrast(look.live, look.back) > 3


def test_formatted_answer_is_plain_on_the_gauge():
    from dexstant.textfilter import plain
    assert plain("## Özet\n- **Spor:** maç *bitti*\n1. `kod`") == "Özet\n• Spor: maç bitti\n1. kod"
    assert plain("2*3*4 ve dosya_adi_uzun.txt, 5 * 6 * 7") == "2*3*4 ve dosya_adi_uzun.txt, 5 * 6 * 7"


def play(*events):
    p = Pill()
    for now, kind, data in events:
        p.tick(now)
        p.event(kind, data, now)
    return p


SPOKEN = ((0, "state", "listening"), (1, "state", "thinking"), (1, "job", {"voice": True}), (2, "reply", "Saat 20:00."), (2, "state", "listening"))


def test_listening_text_does_not_come_back_after_listening_is_closed():
    p = play(*SPOKEN, (3, "state", "idle"))
    for now in (3, 4.6, 60):
        p.tick(now)
        assert not p.on


def test_late_notice_never_stays_forever():
    p = play(*SPOKEN, (3, "state", "idle"), (3, "notice", "İndirilemedi: x"))
    p.tick(60)
    assert not p.on
    for kind in ("notice", "picked"):  # dinleme sürerken: okunur, sonra yine "Dinliyorum"
        p = play((0, "state", "listening"), (1, kind, "Model: X"))
        p.tick(2)
        assert (p.on, p.said) == (True, "Model: X")
        p.tick(60)
        assert (p.on, p.said, p.mode) == (True, "Dinliyorum", "listen")


def test_reason_is_readable_when_the_microphone_fails():
    p = play((0, "state", "listening"), (1, "notice", "Mikrofon açılamadı."), (1, "state", "idle"))
    p.tick(3)
    assert p.on and p.said == "Mikrofon açılamadı."
    p.tick(60)
    assert not p.on


def test_answered_question_leaves_the_gauge():
    p = play((0, "state", "thinking"), (0, "job", {"voice": True}), (1, "question", "Silinsin mi?"), (1, "state", "confirm"), (2, "state", "thinking"))
    assert p.said == "Sürüyor"


def test_gauge_says_what_is_going_on():
    p = Pill()
    p.event("state", "idle", 0)
    assert p.shown(False) == ("Bekliyorum", "wait", "talk")  # başlatma düğmesi mikrofon simgesi değildir
    p.event("state", "thinking", 0)  # yazılı iş
    assert p.shown(False) == ("Sürüyor", "wait", "stop")
    p.event("state", "listening", 0)
    assert p.shown(True) == ("Dinliyorum", "listen", "stop")
    p.muted = True
    assert p.shown(True) == ("Mikrofon kapalı", "wait", "stop")
    p = play(*SPOKEN)
    p.muted = True
    assert p.shown(True)[0] == "Saat 20:00."  # cevap okunmadan kapanmaz
