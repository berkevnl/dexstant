"""Modelsiz komutların genişletilmiş bölümü. Gerçek pencerelere, güce ve kutuya dokunmaz."""
import pytest

from dexstant import app, dil, files, saved, system, windows, words
from dexstant.actions import Desktop, VK
from dexstant.commands import Command, parse
from dexstant.file_commands import FileCommand
from test_file_commands import brain, home, put  # noqa: F401

SAID = {
    "sesi biraz daha kıs": ("volume", "-10"), "sesi sonuna kadar aç": ("volume", "100"), "sesi 20'ye düşür": ("volume", "20"), "sesi yüzde 20 artır": ("volume", "+20"), "ses kaç": ("volume", "?"), "sesi iyice kıs": ("volume", "-25"),
    "parlaklığı artır": ("brightness", "+20"), "ekran parlaklığını yüzde 50 yap": ("brightness", "50"), "parlaklığı azaltır mısın": ("brightness", "-20"), "pil yüzde kaç": ("battery", ""), "ne kadar şarjım kaldı": ("battery", ""),
    "bilgisayarı kapat": ("power", "off"), "bilgisayarı yeniden başlatır mısın": ("power", "restart"), "bilgisayarı uyku moduna al": ("power", "sleep"), "ekranı kapat": ("power", "screen"),
    "pencereyi küçült": ("window", "min"), "pencereyi küçültür müsün": ("window", "min"), "pencereyi büyüt": ("window", "max"), "pencereyi sağa yasla": ("window", "right"), "sola yasla": ("window", "left"), "diğer pencereye geç": ("window", "other"),
    "Chrome'u küçült": ("window", "min:chrome"), "Spotify'ı öne getir": ("focus", "spotify"), "Chrome'a geç": ("focus", "chrome"), "tüm pencereleri küçült": ("hotkey", "win+m"), "bütün pencereleri kapat": ("close_all", ""), "bütün Chrome pencerelerini kapat": ("close_every", "chrome"),
    "Spotify'dan çık": ("close_app", "spotify"), "Spotify'ı kapatsana": ("close_app", "spotify"), "Spotify'ı açıver": ("open", "spotify"), "şimdi Spotify'ı aç": ("open", "spotify"),
    "yeni sekme aç": ("tab", "ctrl+t"), "sekmeyi kapat": ("tab", "ctrl+w"), "kapattığım sekmeyi geri aç": ("tab", "ctrl+shift+t"), "sonraki sekmeye geç": ("tab", "ctrl+tab"), "ikinci sekmeye geç": ("tab", "ctrl+2"), "gizli sekme aç": ("tab", "private"),
    "sayfayı yenile": ("tab", "f5"), "geri git": ("tab", "alt+left"), "sayfayı yakınlaştır": ("tab", "ctrl+plus"), "sayfanın sonuna in": ("keys", "ctrl+end"), "en üste çık": ("keys", "ctrl+home"),
    "kopyala": ("keys", "ctrl+c"), "yapıştırır mısın": ("keys", "ctrl+v"), "hepsini seç": ("keys", "ctrl+a"), "dosyayı kaydet": ("keys", "ctrl+s"), "enter'a bas": ("keys", "enter"), "ctrl shift t'ye bas": ("keys", "ctrl+shift+t"), "boşluğa bas": ("keys", "space"), "f5 tuşuna bas": ("keys", "f5"), "yukarı ok tuşuna bas": ("keys", "up"),
    "görev yöneticisini aç": ("run", "tasks"), "çöp kutusunu aç": ("run", "bin"), "geri dönüşüm kutusunu boşalt": ("empty_bin", ""), "emoji panelini aç": ("hotkey", "win+period"), "bildirimleri aç": ("hotkey", "win+n"),
    "ayarları aç": ("settings", ""), "bluetooth ayarlarını aç": ("settings", "bluetooth"), "wifi ayarlarını açar mısın": ("settings", "wifi"), "ekran ayarlarına git": ("settings", "display"),
    "github.com aç": ("site", "https://github.com"), "trt nokta com nokta tr'yi aç": None, "example nokta com aç": ("site", "https://example.com"), "Instagram'a gir": ("open", "ınstagram"), "Instagram.com aç": ("site", "https://instagram.com"), "ayarlara gir": ("settings", ""), "bir sonraki şarkı": ("media", "next"), "youtube'a gir": ("site", "https://www.youtube.com"), "kedi videolarını youtube'da ara": ("youtube", "kedi videolarını"), "haritada Kadıköy göster": ("maps", "kadıköy"), "google'da kedi arat": ("search", "kedi"),
    "25 kere 4 kaç eder": ("calc", "25 × 4 = 100"), "7,5 bölü 3 kaç": ("calc", "7,5 ÷ 3 = 2,5"), "200'ün yüzde 15'i kaç": ("calc", "200 × %15 = 30"), "10 bölü 4": ("calc", "10 ÷ 4 = 2,5"),
}


@pytest.mark.parametrize("text", SAID)
def test_said_in_turkish(text):
    got = parse(text)
    if want := SAID[text]:
        assert got == Command(*want)


@pytest.mark.parametrize("text", [
    "ilkini aç", "bunu kapat ve gönder", "5-3", "3/4", "5 bölü 0 kaç", "a tuşuna bas", "ctrl alt delete'e bas", "sağ tuşa bas", "kaydet düğmesine bas", "Spotify'ı aç ve çal", "Spotify'ı aç ve caz çal", "Chrome'u aç, haberleri bul",
    "word dosyası oluştur ve içine şiir yaz", "bunu Ahmet'e gönder", "oturumu kapat ve çık", "sepete ekle", "bir sonraki bölüme geç ve oynat", "bütün dosyaları sil", "wikipedia'da Atatürk ara ve özetle",
])
def test_unclear_goes_to_the_model(text):
    got = parse(text)
    assert got is None or got.kind in ("open", "close_app", "focus")  # bunlar da program bulunmazsa modele gider


@pytest.mark.parametrize("text, parts", [
    ("Chrome ve Spotify'ı aç", ["open chrome", "open spotify"]), ("Chrome, Spotify ve Discord'u açar mısın", ["open chrome", "open spotify", "open discord"]), ("Spotify'ı aç ve sesi yüzde 40 yap", ["open spotify", "volume 40"]),
    ("müziği durdur ve ekranı kilitle", ["media playpause", "lock "]), ("Chrome ve Spotify'ı kapat", ["close_app chrome", "close_app spotify"]), ("sesi kıs sonra bluetooth ayarlarını aç", ["volume -10", "settings bluetooth"]),
])
def test_several_at_once(text, parts):
    got = parse(text)
    assert got.kind == "many" and [f"{c.kind} {c.arg}" for c in got.parts] == parts


@pytest.mark.parametrize("language, said", {
    "en": {"minimize the window": ("window", "min"), "open a new tab": ("tab", "ctrl+t"), "press ctrl s": ("keys", "ctrl+s"), "shut down the computer": ("power", "off"), "open bluetooth settings": ("settings", "bluetooth"), "what is 12 times 3": ("calc", "12 × 3 = 36"), "switch to Chrome": ("focus", "chrome"), "go to github.com": ("site", "https://github.com"), "set brightness to 40%": ("brightness", "40")},
    "es": {"minimiza la ventana": ("window", "min"), "abre una nueva pestaña": ("tab", "ctrl+t"), "pulsa enter": ("keys", "enter"), "apaga el ordenador": ("power", "off"), "vacía la papelera": ("empty_bin", ""), "abre la configuración de sonido": ("settings", "sound")},
    "fr": {"réduis la fenêtre": ("window", "min"), "ouvre un nouvel onglet": ("tab", "ctrl+t"), "appuie sur entrée": ("keys", "enter"), "éteins l'ordinateur": ("power", "off"), "copie": ("keys", "ctrl+c"), "ouvre les paramètres de son": ("settings", "sound")},
    "de": {"minimiere das Fenster": ("window", "min"), "öffne einen neuen Tab": ("tab", "ctrl+t"), "drücke Enter": ("keys", "enter"), "fahre den Computer herunter": ("power", "off"), "Papierkorb leeren": ("empty_bin", ""), "Bluetooth-Einstellungen öffnen": ("settings", "bluetooth")},
    "pt": {"minimize a janela": ("window", "min"), "abra uma nova aba": ("tab", "ctrl+t"), "aperte enter": ("keys", "enter"), "desligue o computador": ("power", "off"), "copie": ("keys", "ctrl+c"), "abra as configurações de som": ("settings", "sound")},
}.items())
def test_other_languages(language, said):
    dil.use(language)
    try:
        assert {t: parse(t) for t in said} == {t: Command(*w) for t, w in said.items()}
        first, both = {"en": ("open", "and"), "es": ("abre", "y"), "fr": ("ouvre", "et"), "de": ("öffne", "und"), "pt": ("abra", "e")}[language]
        assert [c.arg for c in parse(f"{first} Chrome {both} Spotify").parts] == ["chrome", "spotify"]
    finally:
        dil.use("tr")


def test_every_rule_can_run():
    for rules in words.RULES.values():
        for _, kind, arg in rules:
            assert kind not in ("tab", "keys", "hotkey") or arg == "private" or all(k in VK or len(k) == 1 for k in arg.split("+")), arg
            assert kind != "run" or arg in words.RUN
            assert kind != "settings" or arg == "topic" or arg in words.SETTINGS


@pytest.mark.parametrize("said, want", [
    ("yeni klasör oluştur", FileCommand("create_folder")), ("masaüstüne yeni bir klasör aç", FileCommand("create_folder", "", "desktop")), ("belgelerde yeni metin belgesi oluştur", FileCommand("create_file", "", "documents")),
    ("liste.txt oluştur", FileCommand("create_file", "liste.txt")), ("Ödevler klasörü oluştur", FileCommand("create_folder", "Ödevler")), ("masaüstünde ödev dosyası oluşturur musun", FileCommand("create_file", "ödev", "desktop")),
    ("son indirdiğim dosyayı aç", FileCommand("open_latest", "", "downloads")), ("word dosyası oluştur", None), ("excel dosyası oluştur", None),
])
def test_more_file_commands(said, want):
    assert parse(said) == want


def test_nameless_folder_gets_a_free_name(brain, home):
    assert brain.handle("yeni klasör oluştur") == "Yeni klasör oluşturuldu." and brain.handle("yeni klasör oluştur") == "Yeni klasör (2) oluşturuldu."
    brain.handle("onu sil")
    assert [p.name for p in (home / "desktop").iterdir()] == ["Yeni klasör"] and not brain.model_calls


def test_latest_download_asks_before_running_a_program(brain, home):
    put(home, "downloads/kurulum.exe", "downloads/yarim.crdownload")
    brain.answer = False
    assert brain.handle("son indirdiğim dosyayı aç") == "Peki, yapmadım." and "kurulum.exe" in brain.asked[0]


def test_power_and_bin_always_ask(brain, monkeypatch):
    done = []
    monkeypatch.setattr(system, "power", done.append)
    monkeypatch.setattr(system, "bin_count", lambda: 3)
    monkeypatch.setattr(system, "empty_bin", lambda: done.append("bin"))
    brain.answer = False
    for said in ("bilgisayarı kapat", "bilgisayarı yeniden başlat", "çöp kutusunu boşalt"):
        assert brain.handle(said) == "Peki, yapmadım." and brain.worked is False
    assert done == [] and len(brain.asked) == 3
    brain.answer = True
    brain.handle("bilgisayarı kapat")
    assert brain.handle("çöp kutusunu boşalt") == "Geri Dönüşüm Kutusu boşaltıldı." and done == ["off", "bin"]


def test_several_start_only_if_all_can_be_done(brain, monkeypatch):
    opened = []
    monkeypatch.setattr(app.actions, "volume", lambda a: opened.append(a) or "Ses yüzde 40.")
    desk = brain.desk
    desk.open_app = lambda name, *a: opened.append(name) or name
    desk.can_open = lambda name: name != "ilkin"
    desk.windows_of = lambda name: []
    brain.handle("Spotify'ı aç ve sesi yüzde 40 yap")
    assert opened == ["spotify", "40"] and not brain.model_calls
    assert brain.handle("Spotify ve ilkin aç") == "model" and brain.handle("sesi kıs ve Chrome'u kapat") == "model" and len(opened) == 2


class Screen:
    """Üstten alta: Not Defteri, Chrome, Spotify (şarkı çalıyor)."""
    list = [(1, "notlar - Not Defteri"), (2, "YouTube - Google Chrome"), (3, "Sezen Aksu - Gidiyorum")]
    exe = {1: "notepad", 2: "chrome", 3: "spotify"}


@pytest.fixture
def desk(monkeypatch):
    d, d.log = Desktop.__new__(Desktop), []
    front = [1]
    monkeypatch.setattr(windows, "open_windows", lambda: Screen.list)
    monkeypatch.setattr(windows, "program", Screen.exe.get)
    monkeypatch.setattr(windows, "is_small", lambda h: False)
    monkeypatch.setattr(windows, "foreground", lambda: front[0])
    monkeypatch.setattr(windows, "bring_to_front", lambda h: d.log.append(h) or front.__setitem__(0, h) or True)
    monkeypatch.setattr("dexstant.actions.press", d.log.append)
    monkeypatch.setattr("dexstant.actions.time.sleep", lambda s: None)
    return d


def test_program_is_found_by_its_file_when_the_title_is_a_song(desk):
    assert desk.windows_of("spotify") == [3] and desk.windows_of("chrome") == [2] and desk.windows_of("youtube") == []


def test_tab_keys_only_reach_a_browser(desk):
    assert not desk.tab("ctrl+w") and desk.log == []  # öndeki Not Defteri'nde yanlış şey kapanmasın
    assert desk.tab("ctrl+t") and desk.log == [2, "ctrl+t"]


def test_saved_job_name_may_be_a_new_command(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert saved.add("kopyala", "raporu yedekle") == "" and saved.instant({"steps": [], "goal": "Chrome ve Spotify'ı aç"}) and not saved.instant({"steps": [], "goal": "yapıştır"})


def test_known_site_opens_when_the_app_is_not_installed(brain, monkeypatch):
    seen = []
    monkeypatch.setattr(app.actions.webbrowser, "open", seen.append)
    assert brain.handle("Instagram aç") == "" and seen == ["https://www.instagram.com"] and not brain.model_calls
