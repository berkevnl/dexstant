"""Modelsiz dosya işleri: sözün anlaşılması ve gerçek dosyalar üzerinde (geçici klasörde) uygulanması."""
import threading

import pytest

from dexstant import accounts, actions, app, dil, files
from dexstant.agent import Agent
from dexstant.commands import parse
from dexstant.file_commands import FileCommand as F
from dexstant.file_commands import mentioned, parse_file
from dexstant.files import FileProblem, Files, NotFound
from dexstant.screen import Snapshot


@pytest.mark.parametrize("said, want", [
    ("masaüstündeki selam.txt'yi sil", F("delete", "selam.txt'yi", "desktop")),
    ("Selam.txt dosyasını siler misin?", F("delete", "Selam.txt", what="file")),
    ("selam nokta txt'yi sil", F("delete", "selam.txt'yi")),
    ("sil masaüstündeki selam.txt'yi", F("delete", "selam.txt'yi", "desktop")),
    ("İndirilenlerdeki Fatura klasörünü çöpe at", F("delete", "Fatura", "downloads", what="folder")),
    ("onu sil", F("delete")), ("geri al", F("undo")), ("onu aç", F("open")),
    ("Masaüstüne notlar adında bir dosya oluştur", F("create_file", "notlar", "desktop")),
    ("masaüstünde Tatil Planı adında klasör oluşturur musun", F("create_folder", "Tatil Planı", "desktop")),
    ("belgelere liste.txt oluştur", None),
    ("belgelerime liste.txt oluştur", F("create_file", "liste.txt", "documents")),
    ("masaüstündeki rapor.docx'in adını Son Rapor yap", F("rename", "rapor.docx", "desktop", "Son Rapor")),
    ("indirilenlerdeki rapor.pdf'i masaüstüne taşı", F("move", "rapor.pdf'i", "downloads", "desktop")),
    ("rapor.pdf'i belgelere kopyala", None),
    ("rapor.pdf'i belgelerime kopyala", F("copy", "rapor.pdf'i", to="documents")),
    ("rapor.pdf'i Okul klasörüne taşı", F("move", "rapor.pdf'i", to="Okul")),
    ("masaüstündeki ders notlarını aç", F("open", "ders notlarını", "desktop")),
    ("indirilenler klasörünü aç", F("open_place", place="downloads")),
])
def test_turkish_file_commands(said, want):
    got = parse(said)
    assert got == want if want else got is None or got.kind == "file"


@pytest.mark.parametrize("said", [
    "bu mesajı sil", "son yazdığım cümleyi sil", "masaüstündeki bütün dosyaları sil", "indirilenlerdeki en son dosyayı aç", "selam.txt ve rapor.pdf'i sil",
    "selam.txt'yi aç ve içine merhaba yaz", "masaüstündeki eski dosyaları sil", "sepetteki ürünü sil", "e-postayı sil", "bunu masaüstüne taşı", "sekmeyi aç",
    "Photoshop'u kaldır", "hesabımı sil",
])
def test_anything_unclear_is_not_a_file_command(said):
    got = parse(said)
    assert got is None or got.kind != "file"


@pytest.mark.parametrize("said, want", [
    ("Delete selam.txt on my desktop", F("delete", "selam.txt", "desktop")),
    ("Can you delete the Holiday folder?", F("delete", "Holiday", what="folder")),
    ("create a file called notes on my desktop", F("create_file", "notes", "desktop")),
    ("rename report.docx to Final", F("rename", "report.docx", to="Final")),
    ("move photo.png from downloads to pictures", F("move", "photo.png", "downloads", "pictures")),
    ("delete it", F("delete")), ("undo that", F("undo")), ("delete this message", None), ("delete all files on my desktop", None),
])
def test_english_file_commands(monkeypatch, said, want):
    monkeypatch.setattr(dil, "current", "en")
    assert parse(said) == want


@pytest.fixture
def home(tmp_path, monkeypatch):
    """Gerçek klasörlere ve Geri Dönüşüm Kutusu'na dokunmadan."""
    for p in (*files.PLACES, "ortak", "kutu"):
        (tmp_path / p).mkdir()
    monkeypatch.setattr(files, "place_path", lambda p: tmp_path / p)
    monkeypatch.setattr(app, "place_path", lambda p: tmp_path / p)
    monkeypatch.setattr(files, "public_desktop", lambda: tmp_path / "ortak")
    monkeypatch.setattr(files, "recycle", lambda p: p.rename(tmp_path / "kutu" / p.name))
    monkeypatch.setattr(files, "restore", lambda p: (tmp_path / "kutu" / p.name).rename(p))
    monkeypatch.setattr(files.os, "startfile", lambda p: None)
    return tmp_path


def put(home, *names):
    for n in names:
        (home / n).write_text(n, encoding="utf-8")


@pytest.fixture
def brain(home, monkeypatch):
    monkeypatch.setattr(accounts, "asks", lambda: False)
    b = app.Brain.__new__(app.Brain)

    class Desk:
        marks, on_desktop = False, False
        begin = open_app = lambda self, *a: None
        snapshot = lambda self: Snapshot(1, "x")
    b.desk = Desk()
    b.desk.files = Files()
    b.asked, b.model_calls, b.shown = [], [], []
    b.model = lambda messages: (b.model_calls.append(messages), ("done", {"message": "model"}))[1]
    b.model.warm_up = lambda: None
    b.talk, b.background, b.cancel = [], False, threading.Event()
    b.confirm, b.log, b.on_step = lambda q: b.asked.append(q) or b.answer, lambda s: None, lambda k, t, s: b.shown.append((t, s))
    b.answer = True
    return b


def test_delete_is_instant_and_can_be_undone(brain, home):
    put(home, "desktop/selam.txt")
    assert brain.handle("masaüstündeki selam.txt'yi sil") == "selam.txt Geri Dönüşüm Kutusu'na taşındı."
    assert not (home / "desktop/selam.txt").exists() and brain.shown == [("Siliniyor: selam.txt", "start"), ("Silindi: selam.txt", "done")]
    assert brain.handle("geri al") == "Geri alındı." and (home / "desktop/selam.txt").exists() and not brain.model_calls


def test_that_one_means_the_file_just_made(brain, home):
    brain.handle("Masaüstüne notlar adında bir dosya oluştur")
    assert (home / "desktop/notlar.txt").exists()
    brain.handle("onu sil")
    assert not (home / "desktop/notlar.txt").exists() and not brain.model_calls


def test_that_one_goes_to_model_after_something_else(brain, home):
    brain.handle("Masaüstüne notlar adında bir dosya oluştur")
    brain.handle("saat kaç")
    assert brain.handle("onu sil") == "model" and (home / "desktop/notlar.txt").exists()


def test_same_name_twice_deletes_nothing(brain, home):
    put(home, "desktop/rapor.pdf", "downloads/rapor.pdf")
    assert "Birden çok" in brain.handle("rapor.pdf dosyasını sil")
    assert (home / "desktop/rapor.pdf").exists() and (home / "downloads/rapor.pdf").exists() and not brain.model_calls


def test_similar_name_is_never_deleted(brain, home):
    put(home, "desktop/selam2.txt", "desktop/selamlar.txt")
    assert "bulamadım" in brain.handle("masaüstündeki selam.txt'yi sil") and len(list((home / "desktop").iterdir())) == 2


def test_unknown_plain_name_goes_to_model_with_names_and_no_picture(brain, home):
    put(home, "desktop/Bütçe 2026.xlsx")
    brain.model.watches = True
    brain.desk.glance = lambda snap: pytest.fail("görüntü alınmamalı")
    assert brain.handle("masaüstündeki bütçe dosyasını sil") == "model"
    assert "Bütçe 2026.xlsx" in brain.model_calls[0][1]["content"] and brain.model_calls[0][1]["image"] is None


def test_asks_first_when_permission_is_on(brain, home, monkeypatch):
    monkeypatch.setattr(accounts, "asks", lambda: True)
    put(home, "desktop/selam.txt")
    brain.answer = False
    assert brain.handle("selam.txt'yi sil") == "Peki, yapmadım." and (home / "desktop/selam.txt").exists() and brain.asked


def test_turkish_suffixes_find_the_real_name(home):
    f = Files()
    put(home, "desktop/Ders_Notları.pdf", "desktop/kitap.txt", "desktop/selam.txt")
    assert f.find("ders notlarını").name == "Ders_Notları.pdf"
    assert f.find("kitabı").name == "kitap.txt" and f.find("selam.txt'yi").name == "selam.txt"
    with pytest.raises(NotFound):
        f.find("sel")


def test_rename_move_copy_never_overwrite(home):
    f, d = Files(), home / "desktop"
    put(home, "desktop/a.txt", "desktop/b.txt", "documents/a.txt")
    for act in (lambda: f.rename(d / "a.txt", "b"), lambda: f.send(d / "a.txt", home / "documents"), lambda: f.send(d / "a.txt", home / "documents", copy=True)):
        with pytest.raises(FileProblem):
            act()
    f.rename(d / "a.txt", "yeni.exe")
    assert (d / "yeni.exe.txt").exists()  # belge programa çevrilmez
    f.undo()
    assert (d / "a.txt").read_text(encoding="utf-8") == "desktop/a.txt" and (d / "b.txt").read_text(encoding="utf-8") == "desktop/b.txt"


def test_model_cannot_delete_unless_user_asked(home):
    put(home, "desktop/a.txt")

    class Desk(actions.Desktop):
        def __init__(self):
            self.cancel, self.files, self.marks = threading.Event(), Files(), False
        begin = lambda self: None
        snapshot = lambda self: Snapshot(1, "x")
    replies = lambda: iter([("delete_file", {"name": "a.txt", "folder": "desktop", "text": ""}), ("done", {"message": "bitti"})])
    for goal, left in (("a.txt dosyasını özetle", True), ("a.txt dosyasını sil", False)):
        r = replies()
        Agent(Desk(), lambda m: next(r), lambda q: True, threading.Event(), ask=False).run(goal)
        assert (home / "desktop/a.txt").exists() == left


def test_only_file_talk_skips_the_picture():
    assert mentioned("indirilenlerdeki en son dosyayı aç") and mentioned("rapor.pdf'i bul") and not mentioned("ekrandaki dosya simgesine tıkla") and not mentioned("şarkı aç")


def test_misheard_app_name_goes_to_model_only_when_spoken(brain, home, monkeypatch):
    monkeypatch.setattr(accounts, "load", lambda: {"provider": "chatgpt"})
    assert "bulamadım" in brain.handle("Sputifli aç") and not brain.model_calls  # yazılan ad yanlış duyulmuş olamaz
    brain.open_mic = True
    assert brain.handle("Sputifli aç") == "model" and len(brain.model_calls) == 1
    monkeypatch.setattr(accounts, "load", lambda: {})
    assert "bulamadım" in brain.handle("Sputifli aç") and len(brain.model_calls) == 1  # model yoksa yine söylenir
