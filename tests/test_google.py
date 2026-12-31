"""Google işleri: hesap erişimi olmadan, kullanıcının tarayıcısında dolu gelen sayfalar."""
import pytest

from dexstant.agent import _in_calendar, site_name, system_prompt, web_address
from dexstant.commands import Command, parse
from dexstant.safety import needs_confirmation
from dexstant.screen import Snapshot


def test_mail_text_with_spaces_and_lines_becomes_a_valid_address():
    url = web_address("https://mail.google.com/mail/?view=cm&fs=1&to=ali@ornek.com&su=Yarınki toplantı&body=Merhaba,\nyarın görüşelim")
    assert url == "https://mail.google.com/mail/?view=cm&fs=1&to=ali@ornek.com&su=Yarınki%20toplantı&body=Merhaba,%0Ayarın%20görüşelim"
    assert web_address("kötü adres.com") == "" and web_address("javascript:alert(1)?a b") == "" and web_address("file:///c:/x?a=b") == ""


@pytest.mark.parametrize("url,shown", [
    ("https://calendar.google.com/calendar/render?action=TEMPLATE&text=Di%C5%9F%C3%A7i&dates=20261227T150000/20261227T160000", "calendar.google.com, Dişçi"),
    ("https://mail.google.com/mail/?view=cm&fs=1&to=ali@ornek.com&su=Toplant%C4%B1", "mail.google.com, Toplantı"),
    ("https://mail.google.com/mail/u/0/#search/from%3Aali%20fatura", "mail.google.com, from:ali fatura"),
    ("https://www.youtube.com/results?search_query=kedi+videolar%C4%B1", "youtube.com, kedi videoları"), ("https://docs.new", "docs.new")])
def test_user_sees_a_short_name(url, shown):
    assert site_name(url) == shown


@pytest.mark.parametrize("title", ["Google Takvim - Etkinlik ayrıntıları - Google Chrome", "Google Calendar - Event details", "Google Agenda – Détails", "Google Kalender"])
def test_saving_is_asked_only_in_the_calendar(title):
    calendar = _in_calendar(Snapshot(1, title))
    assert calendar and needs_confirmation("click", {"name": "Kaydet", "calendar": calendar}) and needs_confirmation("click", {"name": "Speichern", "calendar": calendar})
    assert needs_confirmation("click", {"name": "Kaydet", "calendar": _in_calendar(Snapshot(1, "Adsız - Not Defteri"))}) is None


def test_sending_a_mail_is_always_an_important_step():
    assert needs_confirmation("click", {"name": "Gönder ‪(Ctrl-Enter)‬"}) and needs_confirmation("press_key", {"key": "ctrl+enter"})


def test_model_is_told_the_ready_addresses():
    assert all(a in system_prompt() for a in ("calendar/render?action=TEMPLATE", "view=cm", "#search/", "drive/search?q="))


def test_opening_google_pages_needs_no_model():
    assert parse("Takvimimi aç") == Command("site", "https://calendar.google.com") and parse("Maillerimi aç") == Command("site", "https://mail.google.com")
