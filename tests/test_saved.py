"""Kayıtlı işler: ekleme, bulma, düzenleme, silme ve yeniden yaptırma."""
import threading

import pytest

from dexstant import accounts, actions, app, dil, saved


@pytest.fixture
def speak():
    yield dil.use
    dil.use("tr")


@pytest.mark.parametrize("text,want", [
    ("Bunu kayıtlı işlerime ekle.", ("", "")), ("bunu da kayıtlı işlere ekler misin?", ("", "")), ("Bunu kayitli islerime kaydet", ("", "")),
    ("Bunu kayıtlı işlerime Sabah Düzeni adıyla ekle", ("", "Sabah Düzeni")), ("Bunu sabah düzeni olarak kayıtlı işlerime ekle", ("", "sabah düzeni")),
    ("Spotify'da jazz çal ve bunu kayıtlı işlerime ekle", ("Spotify'da jazz çal", "")),
    ("Bunu kaydet", None), ("Kayıtlı işlerimi göster", None), ("Bunu kayıtlı işlerimden sil", None), ("Listeye süt ekle", None),
])
def test_save_request_is_understood(text, want):
    assert saved.wants(text) == want


@pytest.mark.parametrize("language,text,name", [
    ("en", "Add this to my saved jobs", ""), ("en", "Save this to my saved tasks as Morning Routine", "Morning Routine"), ("es", "Añade esto a mis tareas guardadas como Mañana", "Mañana"),
    ("fr", "Ajoute ça à mes tâches enregistrées", ""), ("de", "Füge das zu meinen gespeicherten Aufgaben hinzu", ""), ("pt", "Adicione isso às minhas tarefas salvas", ""),
])
def test_save_request_in_other_languages(speak, language, text, name):
    speak(language)
    assert saved.wants(text) == ("", name)


@pytest.mark.parametrize("text", [
    "Bunu kayıtlı işlere ekle", "Kayıtlı işlerime ekle", "Kayıtlı işlerime bunu ekle", "Bu işi kayıtlı işlerime ekle", "Bu işi kaydet", "Bunu işlerime ekle", "Bunu işlerime kaydet", "Bunu kayıtlı görevlerime ekle",
    "Bunu kayıtlılara ekle", "Bunu kayıtlı işler listesine ekle", "Bunu kayıtlı işlerin arasına koy", "Az önceki işi kayıtlı işlere at", "Son yaptığını kaydet", "Yaptığın işi kayıtlı işlerime ekler misin", "Bunu iş olarak kaydet",
    "Tamam, bunu kayıtlı işlerime ekleyebilir misin lütfen?", "Bunu kayıtlı işlerime eklemeni istiyorum", "Bunu kaydedilen işlere ekle", "Bunu kaytlı işlerine ekle", "Son işi kayıtlı komutlara kaydeder misin", "Bunu kayıtlı işlerime eklesene", "Bu işi kayıt et", "Yaptığımız işi kayıtlı işlere geçir", "Bunu ayarlardaki kayıtlı işler kısmına ekle", "Bunu kayıtlı işlere dahil et", "Bunu Dexstant'ın kayıtlı işlerine ekle",
])
def test_close_ways_of_asking_are_understood(text):
    assert saved.wants(text) == ("", "")


@pytest.mark.parametrize("text", [
    "Bunu kaydet", "Dosyayı kaydet", "Kaydet", "Bunu ekle", "Kayıtlı işlerimi göster", "Kayıtlı işlerimi aç", "Kayıtlı işlerimi sil", "Bunu kayıtlı işlerime ekleme", "Bu işi kaydetme", "Bunu kayıtlı işlerime ekledin mi",
    "Süt almayı işlerime ekle", "İşlerime toplantı ekle", "Yapılacak işlerime bunu ekle", "Bu fotoğrafı kaydet", "Yaptığım değişiklikleri kaydet", "Bu işi bitir", "Bunu sepete ekle", "Bunu rapor olarak kaydet", "Bunu masaüstüne rapor adıyla kaydet",
    "Kayıtlı ağlara bağlan", "Bunu kayıt et", "Kayıtlı işlerimi yap", "Bu işe devam et", "Bu şarkıyı listeme ekle", "Kayıtlı işler ne işe yarıyor", "İş takvimime bunu ekle", "Bu kişiyi iş grubuna ekle",
])
def test_similar_looking_requests_are_left_alone(text):
    assert saved.wants(text) is None


@pytest.mark.parametrize("text,want", [
    ("Bu işi sabah düzeni diye kaydet", ("", "sabah düzeni")), ("Bunu kayıtlı işlere ekle, adı sabah düzeni olsun", ("", "sabah düzeni")), ("Son işi iş başlangıcı adıyla kaydet", ("", "iş başlangıcı")),
    ("Haberleri pdf olarak indir ve bunu kayıtlı işlerime ekle", ("Haberleri pdf olarak indir", "")), ("Jazz çal, sonra bu işi kaydet", ("Jazz çal", "")), ("Jazz çal ve bunu kayıtlı işlere Müzik adıyla ekle", ("Jazz çal", "Müzik")),
])
def test_names_and_a_job_in_the_same_sentence(text, want):
    assert saved.wants(text) == want


@pytest.mark.parametrize("language,yes,no", [
    ("en", ["Save this job", "Add it to my jobs", "Add to my saved tasks", "Can you add this to the saved jobs please", "Save this as a saved job"], ["Save this", "Save this as report", "Show my saved jobs", "Don't save this job", "Save my tasks"]),
    ("es", ["Guarda esta tarea", "Añádelo a mis tareas", "Agrega esto a las tareas guardadas"], ["Guarda esto", "Muestra mis tareas guardadas", "No guardes esta tarea"]),
    ("fr", ["Enregistre cette tâche", "Mets ça dans mes tâches enregistrées"], ["Enregistre ça", "Montre mes tâches enregistrées"]),
    ("de", ["Speichere diese Aufgabe", "Nimm das in meine Aufgaben auf"], ["Speichere das", "Zeig meine gespeicherten Aufgaben", "Speichere das nicht"]),
    ("pt", ["Salve esta tarefa", "Coloque isso nas minhas tarefas"], ["Salve isso", "Mostre minhas tarefas salvas", "Não salve esta tarefa"]),
])
def test_close_ways_in_other_languages(speak, language, yes, no):
    speak(language)
    assert [t for t in yes if saved.wants(t) != ("", "")] == [] and [t for t in no if saved.wants(t) is not None] == []


def test_list_is_kept_found_changed_and_deleted():
    assert saved.add("Sabah düzeni", "Gmail'i ve takvimi aç", ["Açıldı: Gmail"]) == ""
    assert saved.add("sabah düzeni!", "başka iş") == "taken" and saved.add("dur", "x") == "command" and saved.add(" ", "x") == saved.add("x", "") == "empty"
    assert saved.add("Sabah düzeni", "Gmail'i ve takvimi aç", ["a", "b"]) == "" and [j["steps"] for j in saved.jobs()] == [["a", "b"]]
    job = saved.find("Sabah Düzeni.")
    assert job and saved.find("sabah düzeni çalıştır") == saved.find("sabah düzenı başlat") == job
    assert saved.find("sabah") is None and saved.find("akşam düzeni") is None
    assert saved.update(job["id"], "Güne başla", "Gmail'i aç", "bir\n\n iki ") == ""
    assert saved.find("güne başla")["steps"] == ["bir", "iki"] and saved.find("sabah düzeni") is None
    assert saved.update("yok", "a", "b", "") == "gone"
    saved.delete(job["id"])
    assert saved.jobs() == []


def test_similar_names_never_mix():
    saved.add("Ayşe'ye mail at", "a")
    saved.add("sesi yüzde 40 yap", "b")
    assert saved.find("Ali'ye mail at") is None and saved.find("sesi yüzde 50 yap") is None


def test_unreadable_list_is_not_overwritten():
    saved.add("bir", "x")
    saved._path().write_text("{bozuk", encoding="utf-8")
    assert saved.jobs() == []
    saved.add("iki", "y")
    assert saved._path().with_suffix(".bozuk").read_text(encoding="utf-8") == "{bozuk"


class Desk:
    marks, files = False, None

    def __init__(self):
        self.opened = []

    def open_app(self, name, heard=False):
        self.opened.append(name)
        return None if name == "yok" else name

    def erase(self): ...


@pytest.fixture
def brain(monkeypatch):
    b = app.Brain.__new__(app.Brain)
    b.desk, b.model, b.talk, b.background, b.log = Desk(), object(), [], False, lambda s: None
    b.confirm, b.cancel, b.on_step, b.asked = None, threading.Event(), None, []

    class Agent:
        thought, told, finished, ignored = 0.0, [], True, False

        def __init__(self, *a, **k):
            self.steps, self.finished, self.ignored = ["Açıldı: Spotify", "Tıklandı: Çal"], True, False

        def run(self, goal, before, background, blind=False, guide=""):
            b.asked.append((goal, guide, background))
            self.finished = "olmaz" not in goal
            self.ignored = "bana değil" in goal
            return "" if self.ignored else "Çalıyor."
    monkeypatch.setattr(app, "Agent", Agent)
    monkeypatch.setattr(app.Brain, "warm_up", lambda self: None)
    monkeypatch.setattr(app, "notify", lambda *a: None)
    b.saves = []
    b.on_saved = lambda: b.saves.append(1)
    return b


def test_done_job_is_saved_with_its_steps_and_done_again(brain):
    brain.handle("Spotify'da sakin bir liste çal")
    assert brain.handle("Bunu kayıtlı işlerime sakin müzik adıyla ekle") == "Tamam, kayıtlı işlere eklendi. “sakin müzik” deyince yapılacak." and brain.saves
    job = saved.jobs()[0]
    assert (job["phrase"], job["goal"], job["steps"]) == ("sakin müzik", "Spotify'da sakin bir liste çal", ["Açıldı: Spotify", "Tıklandı: Çal"])
    brain.handle("Sakin müzik")
    goal, guide, _ = brain.asked[-1]
    assert goal == "Spotify'da sakin bir liste çal" and "2. Tıklandı: Çal" in guide


def test_without_a_name_its_own_words_are_the_command(brain):
    assert "“Jazz çal ve sesi kıs” deyince" in brain.handle("Jazz çal ve sesi kıs ve bunu kayıtlı işlerime ekle")
    assert saved.find("jazz çal ve sesi kıs")


def test_unfinished_job_is_not_saved(brain):
    for text in ("olmaz iş", "yok uygulamasını aç"):
        brain.handle("Jazz bul çal")
        brain.handle(text)
        assert brain.handle("bunu kayıtlı işlerime ekle").startswith("Kaydedecek bitmiş")
    assert saved.jobs() == []


def test_words_for_someone_else_do_not_replace_the_last_job(brain):
    brain.handle("Jazz bul çal")
    brain.handle("bana değil söz")
    brain.handle("bunu kayıtlı işlerime ekle")
    assert saved.jobs()[0]["goal"] == "Jazz bul çal"


def test_instant_lines_run_without_the_model(brain, monkeypatch):
    monkeypatch.setattr(actions, "volume", lambda arg: brain.desk.opened.append(arg))
    saved.add("sabah", "Spotify'ı aç\nsesi yüzde 40 yap")
    brain.handle("sabah")
    assert brain.desk.opened == ["spotify", "40"] and brain.asked == []
    job = saved.jobs()[0]
    saved.update(job["id"], "sabah", job["goal"], "Spotify'ı aç\nilk listeyi çal")
    brain.handle("sabah")
    assert "ilk listeyi çal" in brain.asked[0][1]  # düzenlenen adımlar geçerli


def test_background_and_retry_keep_the_real_job(brain):
    brain.handle("arka planda haberleri bul ve özetle")
    brain.handle("tekrar dene")
    brain.handle("bunu kayıtlı işlerime haberler adıyla ekle")
    assert saved.jobs()[0]["goal"] == "arka planda haberleri bul ve özetle"
    brain.handle("haberler")
    assert brain.asked[-1][2] is True


def test_request_during_a_job_is_kept_for_its_end(monkeypatch):
    a = app.Assistant(emit=lambda kind, data=None: None, log=lambda s: None)
    a.listener.busy, a.session = True, True
    a._redirect("bunu kayıtlı işlerime ekle", True)
    assert a.keep_next and a.steer.take() == []


def test_model_can_save_without_the_cursor(brain):
    brain.handle("Jazz bul çal")
    assert brain.keep("müzik") == (True, "Tamam, kayıtlı işlere eklendi. “müzik” deyince yapılacak.")
    brain.saying = "mesai adıyla Outlook'u ve Teams'i aç işini ekle"
    assert brain.keep("mesai", "Outlook'u ve Teams'i aç")[0] and saved.find("mesai")["steps"] == []
    assert brain.keep("dur")[0] is False


def test_saved_job_is_announced(brain):
    told = []
    brain.on_job = lambda *a: told.append(a)
    saved.add("sakin müzik", "Jazz bul çal")
    saved.add("zor iş", "olmaz iş")
    brain.handle("Sakin müzik")
    brain.handle("zor iş")
    brain.handle("Jazz bul çal")
    assert told == [("sakin müzik", "start"), ("sakin müzik", "done"), ("zor iş", "start"), ("zor iş", "fail")]


def test_gauge_shows_the_saved_job():
    from dexstant.overlay import Pill
    p = Pill()
    p.event("saved_job", {"name": "sakin müzik", "state": "start"}, 0)
    assert p.on and p.text == "Kayıtlı iş “sakin müzik” yapılıyor"


def test_finished_jobs_are_notified(brain, monkeypatch):
    sent = []
    monkeypatch.setattr(app, "notify", lambda title, text, note="": sent.append((title, text)))
    brain.handle("Jazz bul çal")
    brain.handle("olmaz iş")
    brain.handle("arka planda jazz bul çal")
    assert sent == [("İş tamamlandı", "Çalıyor."), ("İş tamamlanamadı", "Çalıyor."), ("Arka plandaki iş bitti", "Çalıyor.")]
    sent.clear()
    brain.handle("saat kaç")
    brain.handle("bana değil söz")
    monkeypatch.setattr(app.Agent, "__init__", lambda self, *a, **k: setattr(self, "steps", []))
    brain.handle("Türkiye'nin başkenti neresi")  # yalnızca cevap
    brain.cancel.set()
    brain.handle("Jazz bul çal")
    assert sent == []


def test_steps_are_kept_for_jobs_done_without_the_model(brain, monkeypatch):
    ran = []
    monkeypatch.setattr(brain, "_fast", lambda c: ran.append(c.kind) or "", raising=False)
    brain.handle("Chrome ve Spotify'ı aç")
    brain.handle("bunu kayıtlı işlerime ekle, adı sabah olsun")
    assert saved.jobs()[0]["steps"] == ["Chrome aç", "Spotify'ı aç"]
    brain.handle("sabah")
    assert ran == ["many", "open", "open"]
    brain.handle("yeni sekme aç")
    assert brain.keep("sekme")[0] and saved.find("sekme")["steps"] == ["yeni sekme aç"]
    brain.handle("sekme")
    assert ran[-1] == "tab"  # adımı var diye modele gitmez


def test_steps_survive_when_the_model_rewords_the_job(brain):
    brain.last = ("haberleri bul ve özetle", ["Açıldı: haber"])
    brain.saying = "şunu da listene alıver, adı haber olsun"
    assert brain.keep("haber", "Son haberleri bulup kullanıcıya özetle")[0]
    assert saved.find("haber")["goal"] == "haberleri bul ve özetle" and saved.find("haber")["steps"] == ["Açıldı: haber"]
    brain.saying = "kayıtlı işlerime mesai adıyla şunu ekle: Outlook'u ve Teams'i aç"
    assert brain.keep("mesai", "Outlook'u ve Teams'i aç")[0] and saved.find("mesai")["goal"] == "Outlook'u ve Teams'i aç"
    brain.saying = "havayı bul, bunu da sakla"
    assert brain.keep("hava", "", ["Aranıyor: hava"])[0] and saved.find("hava")["steps"] == ["Aranıyor: hava"]
