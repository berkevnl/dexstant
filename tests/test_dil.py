import json
import re
from pathlib import Path

import pytest

from dexstant import agent, dil, diller
from dexstant.commands import Command, parse, wants_background
from dexstant.safety import is_yes, needs_confirmation
from dexstant.textfilter import accept, after_wake

SRC = Path(dil.__file__).parent


@pytest.fixture
def en():
    dil.use("en")
    yield
    dil.use("tr")


def test_turkish_is_left_alone():
    assert dil.say("Dinliyorum") == "Dinliyorum"


def test_every_error_shown_to_user_has_english(en):
    texts = [t for f in SRC.glob("*.py") for t in re.findall(r'(?:ModelError|OSError|ValueError)\(f?"([^"]+)"', f.read_text(encoding="utf-8"))]
    texts = [re.sub(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", "5", t) for t in texts]
    assert len(texts) > 20
    texts = [t for t in texts if t != "5 (5). 5"]  # sebep parçası ayrı sınanıyor
    assert [t for t in texts if dil.say(t) == t] == []
    assert dil.say("kullanım sınırı doldu (429). x") == "Usage limit reached (429). x"


def test_patterns_keep_details(en):
    assert dil.say("Bağlanamadı: API anahtarı geçersiz. Anahtarı denetleyip yeniden gir.") == "Couldn't connect: The API key isn't valid. Check it and enter it again."
    assert dil.say("I opened your notes.") == "I opened your notes."


def test_steps_are_described_in_english(en):
    assert agent.describe("open_app", {"name": "Spotify"}, None) == "Opening: Spotify"
    assert agent.describe("open_app", {"name": "X"}, None, "uygulama bulunamadı") == "Couldn't open: X (app not found)"
    assert set(agent._WORDS_EN) == set(agent._WORDS)


@pytest.mark.parametrize("text,want", [
    ("What time is it?", Command("time")), ("Stop.", Command("sleep")), ("Stop listening", Command("sleep")), ("Never mind", Command("cancel")),
    ("Turn the volume up", Command("volume", "+10")), ("Set the volume to 40%", Command("volume", "40")), ("Mute", Command("volume", "mute")),
    ("Open Spotify", Command("open", "spotify")), ("Could you open YouTube, please?", Command("site", "https://www.youtube.com")),
    ("Search YouTube for lofi beats", Command("youtube", "lofi beats")), ("Google weather tomorrow", Command("search", "weather tomorrow")),
    ("Scroll down", Command("scroll", "down")), ("Pause the music", Command("media", "playpause")), ("Next song", Command("media", "next")),
    ("Show the desktop", Command("desktop")), ("Clear the drawings", Command("erase")),
    ("Open Spotify and play jazz", None), ("Open the newest notes on my desktop", None), ("Close all Chrome tabs", None)])
def test_english_instant_commands(en, text, want):
    assert parse(text) == want


def test_english_words_elsewhere(en):
    assert wants_background("Open Spotify in the background") == (True, "Open Spotify")
    assert is_yes("Yes, go ahead") and not is_yes("No") and not is_yes("yes but wait")
    assert accept("Thanks for watching!", 0.1, -0.2) is None


def test_every_interface_text_has_english():
    page = SRC / "arayuz"
    en = json.loads(re.search(r"const EN = (\{.*?\n\})", (page / "dil.js").read_text(encoding="utf-8"), re.S)[1])
    html = (page / "index.html").read_text(encoding="utf-8").split("<body", 1)[1]
    used = {t.strip() for t in re.findall(r">([^<>]+)<", html)} | set(re.findall(r'(?:aria-label|title|placeholder)="([^"]+)"', html))
    for f in ("arayuz.js", "tanitim.js"):
        used |= set(re.findall(r"'([^'\n]*[çğıöşüÇĞİÖŞÜ][^'\n]*)'", (page / f).read_text(encoding="utf-8")))
    same = {"", "!", "Dexstant", "DEXSTANT", "Esc", "“Hey Dexstant”", "Türkçe", "English", "Español", "Français", "Deutsch", "Português"}
    ratings = {"önerilen", "yavaş", "büyük"}
    assert sorted(used - set(en) - same - ratings) == []
    assert all(re.findall(r"\{\d\}", k).sort() == re.findall(r"\{\d\}", v).sort() for k, v in en.items())


def test_silence_guesses_are_not_commands(en):
    assert accept("you", 0.1, -0.2) is None and accept("Thank you.", 0.1, -0.2) is None
    assert accept("Thank you, now open Spotify", 0.1, -0.2)


def _ui():
    page = SRC / "arayuz"
    en = json.loads(re.search(r"const EN = (\{.*?\n\})", (page / "dil.js").read_text(encoding="utf-8"), re.S)[1])
    more = json.loads(re.search(r"const MORE = (\{.*?\n\})", (page / "diller.js").read_text(encoding="utf-8"), re.S)[1])
    return en, more


def test_other_languages_cover_every_text_and_keep_its_values():
    en, more = _ui()
    assert set(more) == set(en) and set(diller.TEXTS) == set(dil._EN) and set(diller.STEPS) == set(agent._WORDS)
    holes = lambda t: sorted(re.findall(r"\{\d\}|\\\d", t))
    for texts, source in ((more, en), (diller.TEXTS, dil._EN)):
        for key, row in texts.items():
            assert len(row) == len(diller.LANGUAGES) and all(row), key
            assert all(holes(t) == holes(source[key]) for t in row), key
    assert len(diller.PATTERNS) == len(dil._PATTERNS)
    assert all(holes(t) == holes(english) for (_, english), row in zip(dil._PATTERNS, diller.PATTERNS) for t in row)
    js = (SRC / "arayuz" / "diller.js").read_text(encoding="utf-8")
    assert json.loads(re.search(r"OTHERS = (\[.*?\])", js)[1].replace("'", '"')) == list(diller.LANGUAGES)
    listed = re.search(r"const LANGUAGES = \[(.*)\]", (SRC / "arayuz" / "arayuz.js").read_text(encoding="utf-8"))[1]
    assert re.findall(r"\['(\w\w)'", listed) == list(dil.LANGUAGES)


@pytest.fixture
def speak():
    yield dil.use
    dil.use("tr")


SAID = {
    "es": {"¿Qué hora es?": Command("time"), "Para": Command("sleep"), "Sube el volumen": Command("volume", "+10"), "Pon el volumen al 40 %": Command("volume", "40"),
           "Abre Spotify, por favor": Command("open", "spotify"), "Abre, por favor, Spotify": Command("open", "spotify"), "Abre YouTube": Command("site", "https://www.youtube.com"), "Busca gatos en YouTube": Command("youtube", "gatos"),
           "Borra los dibujos": Command("erase"), "Cierra Spotify": Command("close_app", "spotify"), "Abre Spotify y pon jazz": None, "Abre el archivo notas.txt": None},
    "fr": {"Quelle heure est-il ?": Command("time"), "Stop": Command("sleep"), "Monte le son": Command("volume", "+10"), "Mets le son à 40 %": Command("volume", "40"),
           "Ouvre Spotify, s’il te plaît": Command("open", "spotify"), "Ouvre YouTube": Command("site", "https://www.youtube.com"), "Cherche des chats sur YouTube": Command("youtube", "des chats"),
           "Efface les dessins": Command("erase"), "Ferme Spotify": Command("close_app", "spotify"), "Ouvre Spotify et mets du jazz": None, "Ouvre mes notes": None},
    "de": {"Wie spät ist es?": Command("time"), "Stopp": Command("sleep"), "Lauter": Command("volume", "+10"), "Stell die Lautstärke auf 40 %": Command("volume", "40"),
           "Öffne bitte mal Spotify": Command("open", "spotify"), "Bitte öffne Spotify": Command("open", "spotify"), "Kannst du YouTube öffnen": Command("site", "https://www.youtube.com"), "Suche auf YouTube nach Katzen": Command("youtube", "katzen"),
           "Lösche die Zeichnungen": Command("erase"), "Spotify schließen": Command("close_app", "spotify"), "Öffne Spotify und spiel Jazz": None},
    "pt": {"Que horas são?": Command("time"), "Pare": Command("sleep"), "Aumente o volume": Command("volume", "+10"), "Coloque o volume em 40%": Command("volume", "40"),
           "Abra o Spotify, por favor": Command("open", "spotify"), "Abra o YouTube": Command("site", "https://www.youtube.com"), "Pesquise gatos no YouTube": Command("youtube", "gatos"),
           "Apague os desenhos": Command("erase"), "Feche o Spotify": Command("close_app", "spotify"), "Abra o Spotify e toque jazz": None},
}


@pytest.mark.parametrize("language,text,want", [(k, t, w) for k, said in SAID.items() for t, w in said.items()])
def test_instant_commands_in_other_languages(speak, language, text, want):
    speak(language)
    assert parse(text) == want


@pytest.mark.parametrize("language,yes,no,behind", [
    ("es", "Sí, adelante", "sí, pero espera", "abre Spotify en segundo plano"), ("fr", "D’accord", "oui mais attends", "ouvre Spotify en arrière-plan"),
    ("de", "Ja, gerne", "ja, aber nicht jetzt", "öffne Spotify im Hintergrund"), ("pt", "Sim, pode", "não", "abra o Spotify em segundo plano")])
def test_answers_and_background_in_other_languages(speak, language, yes, no, behind):
    speak(language)
    assert is_yes(yes) and not is_yes(no) and not is_yes("") and not is_yes("Spotify")
    on, rest = wants_background(behind)
    assert on and rest.endswith("Spotify")
    assert dil.say("Rapor.pdf silinecek. Onaylıyor musun?") not in ("Rapor.pdf silinecek. Onaylıyor musun?", "Rapor.pdf will be deleted. Is that OK?")
    assert agent.describe("open_app", {"name": "Spotify"}, None).endswith(": Spotify")


@pytest.mark.parametrize("name", ["Enviar", "Eliminar", "Comprar ahora", "Envoyer", "Supprimer", "Payer", "Senden", "Löschen", "Jetzt kaufen", "Zahlungspflichtig bestellen", "SENDEN", "Excluir", "Apagar", "Compartilhar", "Gönder", "Send"])
def test_risky_buttons_are_caught_whatever_the_app_language(name):
    assert needs_confirmation("click", {"name": name})


def test_deleting_can_be_asked_in_every_language():
    for text in ("borra notas.txt", "elimina el archivo", "supprime le fichier", "lösche die datei", "exclua o arquivo", "apague o arquivo", "sil şunu", "delete it"):
        assert agent._DELETE.search(text), text
    for text in ("muéstrame la barra de tareas", "écris sur l’écran", "zeig auf die taskleiste", "escreva na tela", "barra de tarefas"):
        assert agent._SCREEN.search(text), text


@pytest.mark.parametrize("text", ["Hey Dexstant, qué hora es", "Oye Dexstant", "Hé Dexstant, quelle heure est-il", "Eh Dextant", "Hei Dexstand", "Ei Dexstante, que horas são", "Hey, Dexstant"])
def test_wake_word_as_written_in_other_languages(text):
    assert after_wake(text) is not None


@pytest.mark.parametrize("text", ["he existed there", "hey dexterity", "ey destino nuevo", "hey daddy"])
def test_similar_words_do_not_wake(text):
    assert after_wake(text) is None


@pytest.mark.parametrize("code,want", [(0x041F, "tr"), (0x0409, "en"), (0x0C0A, "es"), (0x080A, "es"), (0x040C, "fr"), (0x0C07, "de"), (0x0416, "pt"), (0x0816, "pt"), (0x0411, "en"), (0x0419, "en")])
def test_first_start_uses_the_windows_language(monkeypatch, tmp_path, code, want):
    from dexstant import accounts
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(dil.ctypes, "windll", type("W", (), {"kernel32": type("K", (), {"GetUserDefaultUILanguage": staticmethod(lambda: code)})}))
    accounts.load_language()
    assert dil.current == want
    accounts.set_language("fr")  # kullanıcının seçimi Windows'un dilinden önce gelir
    dil.use("tr")
    accounts.load_language()
    assert dil.current == "fr"
    dil.use("tr")


def test_page_scripts_do_not_declare_the_same_name_twice():
    """Sayfadaki dosyalar aynı alanı paylaşır: iki kez tanımlanan ad bütün arayüzü durdurur."""
    names = []
    for f in (SRC / "arayuz").glob("*.js"):
        for line in f.read_text(encoding="utf-8").splitlines():
            if m := re.match(r"(?:async )?function\*? (\w+)", line):
                names.append(m[1])
            elif m := re.match(r"(?:let|const) (.+)", line):
                names += re.findall(r"(?:^|, )(\w+) = ", re.sub(r"\{.*|\(.*|\[.*", "", m[1]) if not re.match(r"\w+ = [^,({\[]+,", m[1]) else m[1])
    assert "windowKey" in names and sorted({n for n in names if names.count(n) > 1}) == []
