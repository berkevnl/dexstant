import pytest
from dexstant.apps import find_app
from dexstant.commands import Command, parse
from dexstant.textfilter import accept


@pytest.mark.parametrize("t", ["", " . ", "Altyazı M.K.", "İzlediğiniz için teşekkür ederim.", "Abone olmayı unutmayın", "hı", "Teşekkürler."])
def test_hallucinations_rejected(t):
    assert accept(t, 0.1, -0.2) is None


def test_low_confidence_rejected():
    assert accept("spotify aç", 0.9, -0.2) is None
    assert accept("spotify aç", 0.1, -1.5) is None


def test_good_text_kept():
    assert accept(" Sesi kıs. ", 0.1, -0.3) == "Sesi kıs."
    assert accept("Dur.", 0.1, -0.3) == "Dur."


CASES = {
    "Spotify'ı aç.": Command("open", "spotify"),
    "Hesap makinesini açar mısın?": Command("open", "hesap makinesini"),
    "Chrome uygulamasını başlat": Command("open", "chrome"),
    "Sesi aç": Command("volume", "+10"),
    "SESİ KIS": Command("volume", "-10"),
    "Sesi yüzde 40 yap": Command("volume", "40"),
    "Sesi %30'a getir": Command("volume", "30"),
    "Sesi kapat": Command("volume", "mute"),
    "Müziği durdur": Command("media", "playpause"),
    "Sonraki şarkıya geç": Command("media", "next"),
    "Google'da kedi ve köpek ara": Command("search", "kedi ve köpek"),
    "YouTube'da lofi müzik ara": Command("youtube", "lofi müzik"),
    "youtube'u aç": Command("site", "https://www.youtube.com"),
    "Saat kaç?": Command("time", ""),
    "Aşağı kaydır": Command("scroll", "down"),
    "Pencereyi kapat": Command("close_window", ""),
    "Şunu yaz: Merhaba Dünya": Command("type", "Merhaba Dünya"),
    "Masaüstünü göster": Command("desktop", ""),
    "Boş ver": Command("cancel", ""),
}


@pytest.mark.parametrize("text,cmd", CASES.items())
def test_fast_commands(text, cmd):
    assert parse(text) == cmd


@pytest.mark.parametrize("t", [
    "Spotify'ı aç ve caz çal", "Chrome'u aç sonra haberleri bul", "Google'da hava durumu ara ve ilkini aç",
    "Kaydet düğmesine tıkla", "bana bir şiir yaz", "Ayarlardan karanlık modu aç",
])
def test_everything_else_goes_to_model(t):
    assert parse(t) is None


APPS = {"Spotify": "1", "Hesap Makinesi": "2", "Google Chrome": "3", "Not Defteri": "4", "Visual Studio Code": "5", "Ayarlar": "6"}


@pytest.mark.parametrize("q,name", [
    ("spotify", "Spotify"), ("hesap makinesini", "Hesap Makinesi"), ("chrome", "Google Chrome"),
    ("not defterini", "Not Defteri"), ("spotifay", "Spotify"), ("ayarları", "Ayarlar"), ("vs code", "Visual Studio Code"),
])
def test_find_app(q, name):
    assert find_app(q, APPS)[0] == name


@pytest.mark.parametrize("q", ["kapıyı", "ışıkları", "a", ""])
def test_find_app_does_not_guess(q):
    assert find_app(q, APPS) is None


def test_desktop_written_as_two_words_is_the_same_command():
    from dexstant.commands import Command, parse
    assert parse("Masa üstünü göster.") == Command("desktop") and parse("Sesi biraz kız.") == Command("volume", "-10")


def test_hinted_transcript_needs_to_sound_like_the_plain_one():
    from dexstant.textfilter import likelier
    assert likelier("Sesikus.", "Sesi kıs.") == "Sesi kıs." and likelier("Şarkı çağır.", "Şarkı çal.") == "Şarkı çal."
    assert likelier("Şnaşist.", "Sesi kıs.") == "Şnaşist." and likelier("Saat kaç?", "") == "Saat kaç?"
    assert likelier("Sesi kıs.", "Sesi kıs, " * 12) == "Sesi kıs."
