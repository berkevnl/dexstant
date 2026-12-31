import pytest

from dexstant import actions, app
from dexstant.steps import to_call


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setattr(actions, "folder_path", lambda f: tmp_path)
    return tmp_path


def test_creates_txt_with_turkish_text(desk):
    assert actions.create_file("enes", "desktop", "ığüşöç") == "enes.txt"
    assert (desk / "enes.txt").read_text(encoding="utf-8") == "ığüşöç"


def test_never_overwrites(desk):
    (desk / "enes.txt").write_text("eski", encoding="utf-8")
    with pytest.raises(ValueError, match="zaten var"):
        actions.create_file("enes.txt", "desktop", "yeni")
    assert (desk / "enes.txt").read_text(encoding="utf-8") == "eski"


@pytest.mark.parametrize("name", ["..\\..\\kötü", "C:\\Windows\\x", "a/b/c", "virus.bat", "x.ps1", "x.txt.exe"])
def test_stays_in_folder_and_never_makes_programs(desk, name):
    made = actions.create_file(name, "desktop", "x")
    assert made.endswith(".txt") and [p.name for p in desk.iterdir()] == [made]


@pytest.mark.parametrize("name", ["", "...", "nul", "CON.txt"])
def test_bad_names(desk, name):
    with pytest.raises(ValueError):
        actions.create_file(name, "desktop", "")
    assert not list(desk.iterdir())


def test_model_answer_fills_defaults():
    assert to_call('{"action":"create_file","id":null,"name":"enes.txt","folder":null,"text":null}') == \
        ("create_file", {"name": "enes.txt", "folder": "desktop", "text": ""})


def test_follow_up_sees_previous_command(monkeypatch):
    seen = []

    class Model:
        def warm_up(self): ...

        def __call__(self, messages):
            seen.append(messages[1]["content"])
            return "done", {"message": "olmadı"}

    class Desk:
        def begin(self): ...

        def snapshot(self):
            from dexstant.screen import Snapshot
            return Snapshot(1, "x")
    b = app.Brain.__new__(app.Brain)
    b.desk, b.model, b.talk, b.cancel = Desk(), Model(), [], app.threading.Event()
    b.confirm, b.log, b.on_step = (lambda q: False), (lambda s: None), (lambda *a: None)
    b.handle("enes adında dosya oluştur")
    b.handle("tekrar dene")
    assert "enes adında dosya oluştur" not in seen[1].split("Hedef:")[1] and "enes adında dosya oluştur" in seen[1]
