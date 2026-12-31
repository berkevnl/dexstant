import pytest

from dexstant import textfilter


@pytest.fixture(autouse=True)
def own_settings(monkeypatch, tmp_path):
    """Hiçbir test kullanıcının gerçek ayarlarına dokunmasın."""
    monkeypatch.setenv("APPDATA", str(tmp_path))


@pytest.fixture(autouse=True)
def no_real_voice_key(monkeypatch, tmp_path):
    """Kullanıcının ElevenLabs anahtarı testlerde kullanılmasın, kullanım hakkından düşmesin."""
    from dexstant import accounts
    real, saved = {n: getattr(accounts, n) for n in ("load_key", "save_key", "delete_key")}, {}
    monkeypatch.setattr("dexstant.local_voice.folder", lambda: tmp_path / "ses")  # inmiş gerçek model de kullanılmasın
    monkeypatch.setattr(accounts, "load_key", lambda p: saved.get(p) if p == "elevenlabs" else real["load_key"](p))
    monkeypatch.setattr(accounts, "save_key", lambda p, k: saved.update({p: k}) if p == "elevenlabs" else real["save_key"](p, k))
    monkeypatch.setattr(accounts, "delete_key", lambda p: saved.pop(p, None) if p == "elevenlabs" else real["delete_key"](p))


@pytest.fixture(autouse=True)
def wake_phrase():
    """Testlerde seslenme sözü "Hey Dexstant"; gerçekte kullanıcı yazana kadar boştur."""
    textfilter.set_wake("Hey Dexstant")
    yield
    textfilter.set_wake(None)


@pytest.fixture(autouse=True)
def no_real_notifications(monkeypatch):
    """Testler ekrana Windows bildirimi çıkarmasın."""
    monkeypatch.setattr("dexstant.app.notify", lambda *a, **k: None)
    monkeypatch.setattr("dexstant.chime.alarm", lambda: None)


@pytest.fixture(autouse=True)
def no_real_mouse(monkeypatch):
    """Testler sürerken bilgisayarı kullanan kişinin faresi ve klavyesi işleri bekletmesin."""
    monkeypatch.setattr("dexstant.hand.Hand.start", lambda self: self._ready.set())
