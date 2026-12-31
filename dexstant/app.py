"""Parçaları birleştirir: dinle → bir kez çevir → bir kez karar ver → yap."""
import atexit
import datetime
import queue
import re
import threading
import time

import numpy as np

from . import accounts, actions, chime, dil, diller, hand, history, local_models, local_voice, memory, saved, schedule, speech, stand_in, store, system, voiceprint, windows, words
from .agent import OPEN_MIC, Agent, Steer, describe
from .commands import SITES, parse, wants_background
from .file_commands import FileCommand, mentioned
from .files import PLACES, NotFound, place_path
from .hand import Hand
from .notify import notify
from .listener import RATE, Draft, Listener, ListenerConfig, Overheard, Timeout, Utterance, Woke
from .safety import is_yes
from .screen import ScreenReader
from .steps import ModelError
from . import textfilter
from .textfilter import after_wake, lower_tr

DAYS = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
EN_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
EN_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
MONTHS = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]


class Brain:
    """Bir cümleyi tek kararla işe çevirir. Hep aynı iş parçacığında çalışmalı."""

    steer = None  # iş sürerken söylenenler
    thought = 0.0  # son komutta modelin düşündüğü süre, sn
    open_mic = False  # söz mikrofondan mı geldi
    asked_model = failed = False  # son komutta modele soruldu mu, hata çıktı mı
    background = False
    worked = True  # son komut gerçekten yapıldı mı
    last = None  # yapılan son iş, (söz, adımlar): "bunu kayıtlı işlerime ekle" bunu kaydeder
    timed = False  # zamanı gelen iş yapılıyor: başında kullanıcı olmayabilir
    saying = ""  # şu an yapılan komutun sözü
    goal = ""  # son komutun sözü; "tekrar dene" onu sürdürür
    on_saved = staticmethod(lambda: None)
    on_show = staticmethod(lambda part: None)  # ayarlarda bir bölüm açılsın
    on_memory = on_plan = staticmethod(lambda: None)  # talimatlar, zamanlanmış işler değişti
    on_job = staticmethod(lambda name, state: None)  # kayıtlı iş başladı, bitti: start, done, fail
    on_switch = staticmethod(lambda: None)  # çalışan model değişti
    stand = None  # seçilen modelin hakkı dolunca geçici çalışan: (hesap, model kimliği, model, ne zamana dek)
    spent = None  # hakkı dolanlar: {hesap: ne zaman yeniden denenir}

    def __init__(self, confirm, cancel, log=store.log, model=None, on_step=lambda kind, text, state: None, paint=None):
        self.on_step = on_step
        actions.dpi_aware()
        self.desk = actions.Desktop(ScreenReader(), cancel)
        self.desk.paint = paint
        self.model = model
        self.talk = []  # son konuşmalar: "tekrar dene", "onu kapat" anlaşılsın
        self.background = False
        self.confirm, self.cancel, self.log = confirm, cancel, log

    def warm_up(self):
        """Bağlı hesabı hazırlar; hesap yoksa ModelError verir."""
        if self.model is None:
            self.model = accounts.current(self.cancel)
            atexit.register(self.model.close)
        self.model.warm_up()

    def using(self) -> dict:
        """Şu an çalışan hesap ve model: seçilen ya da onun yerine geçen."""
        return {"provider": self.stand[0], "model": self.stand[1]} if self.stand else accounts.load()

    def drop_stand(self, forget=False):
        """Geçici modeli bırakır. forget: hakkı dolanlar da unutulur, kullanıcı yeni bir seçim yaptı."""
        old, self.stand = self.stand, None
        if forget:
            self.spent = None
        if old:
            old[2].close()
            self.on_switch()

    def _ready(self):
        """Bu komutu yapacak model. Seçilen modelin yeniden denenme zamanı geldiyse ona dönülür."""
        if self.stand and time.monotonic() < self.stand[3] and accounts.switches():
            return self.stand[2]
        self.drop_stand()
        self.warm_up()
        return self.model

    def _fallback(self, model, error):
        """İş sürerken hakkı dolan modelin yerine geçecek olanı hazırlar; yoksa ya da kullanıcı istemezse None."""
        ended = stand_in.used_up(error)
        if not accounts.switches() or self.cancel.is_set() or not (ended or self.stand) or not (now := self.using()):
            return None
        busy = getattr(error, "busy", False)
        end = time.monotonic() + (stand_in.PAUSE if busy else stand_in.REST)
        self.spent = {k: t for k, t in (self.spent or {}).items() if t > time.monotonic()} | {stand_in.key(**now): end}
        old = stand_in.title(**now)
        self.log(f"  {old}: {error}")
        self.drop_stand()
        for provider, id, paid in stand_in.options(self.spent):
            new = stand_in.title(provider, id)
            if paid and (busy or self.timed or not self._ask(f"{old} kullanım hakkı doldu. İş {new} ile sürsün mü? Kullandıkça ücret yazılır.")):
                return None
            try:
                other = accounts.make(provider, id, self.cancel)
                other.warm_up()
            except (ModelError, OSError) as e:
                self.log(f"  {new}: {e}")
                self.spent[stand_in.key(provider, id)] = end
                continue
            atexit.register(other.close)
            self.stand = provider, id, other, end
            said = dil.say(f"{old} kullanım hakkı doldu, {new} ile sürüyor" if ended and not busy else f"{old} cevap vermedi, {new} ile sürüyor")
            self.log(f"  {said}")
            self.on_step("switch", said, "start")
            self.on_step("switch", said, "done")
            self.on_switch()
            return other
        return None

    def handle(self, text: str) -> str:
        """Yazılacak cevabı döndürür; boşsa yalnızca iş yapılmıştır."""
        if not self.timed and (line := memory.wants(text)):
            return self.remember(line)[1]
        if want := saved.wants(text):
            first, name = want
            reply = self.handle(first) if first else ""
            if self.cancel.is_set():
                return reply
            return " ".join(filter(None, (dil.say(reply), dil.say(self.keep(name)[1]))))
        again = re.match(r"(?:tekrar|yeniden|devam|again|retry|try again|continue|de nuevo|otra vez|inténtalo de nuevo|continúa|encore|réessaie|nochmals?|noch ?mal|noch einmal|weiter|de novo|tente de novo|continua)\b", lower_tr(text.strip()))
        asked, command = wants_background(text)
        job = saved.find(command)
        if job:
            own, command = wants_background(job["goal"])
            asked = asked or own
        goal = self.goal if again and self.goal else job["goal"] if job else text
        self.background = self.background if self.timed else asked or bool(again) and self.background  # "tekrar dene" önceki işin biçimini sürdürür
        files = getattr(self.desk, "files", None)
        if files:
            files.touched = False
        self.asked_model = self.failed = False
        self.worked, self.steps, self.told, before = True, [], [], self.last
        self.saying = text
        if job and not self.timed:
            self.on_job(job["phrase"], "start")
        reply = self._saved(job, command) if job else self._handle(command)
        if job and not self.timed:
            self.on_job(job["phrase"], "done" if self.worked and not self.cancel.is_set() else "fail")
        self.goal = goal
        self.last = ("\n".join([goal, *self.told]), self.steps) if self.worked and not self.cancel.is_set() else before if self.worked is None else None
        if files:
            files.fresh = files.touched  # "onu sil" yalnızca hemen önceki komut bir dosyayla ilgiliyse o dosyadır
        if not self.timed and (self.background or self.asked_model and self.steps and self.worked is not None) and not self.cancel.is_set():  # modelin yalnızca cevap verdiği sorular iş sayılmaz
            ok = not self.failed and self.worked is not False
            notify(dil.say(("Arka plandaki iş bitti" if ok else "Arka plandaki iş tamamlanamadı") if self.background else "İş tamamlandı" if ok else "İş tamamlanamadı"), textfilter.plain(dil.say(reply or "Yapıldı.")), self._model_note())
        left = f"\nBu iş yarım kaldı. Yapılan adımlar: {'; '.join(map(str, self.steps[-12:]))}"[:900] if self.worked is False and self.steps else ""  # "devam et" denince, model değişse de kaldığı yer bilinsin
        self.talk = [*self.talk[-5:], f"Kullanıcı: {text[:400]}\nSen: {reply[:500] or 'Yapıldı.'}{left}"]
        return reply

    def keep(self, name: str, text: str = "", steps=()) -> tuple[bool, str]:
        """Son işi (text verildiyse onun anlattığı işi) kayıtlı işlere ekler. Ad verilmediyse işin kendi sözü komutu olur. (eklendi mi, cevap)"""
        if text and saved.wants(text):
            text = ""
        if steps:  # iş ve kaydetme aynı sözde istendi, adımlar bu işin
            text = text or self.saying
        elif text and self.last and (saved.alike(text, self.last[0]) or not saved.alike(text, self.saying)):
            text = ""  # model yeni bir iş değil, son yapılan işi kendi sözleriyle anlatmış: asıl söz ve adımlar kaydedilir
        if not text and not self.last:
            return False, "Kaydedecek bitmiş bir iş yok. Önce işi yaptır, sonra ekle."
        goal, steps = (text, steps) if text else self.last
        phrase = " ".join((name or goal).split()).strip(" .!?…")[:saved.LONGEST["phrase"]]
        problem = saved.add(phrase, goal, steps)
        if problem:
            return False, "Bu söz bir komut. Başka bir ad söyle." if problem != "taken" else f"“{phrase}” sözüyle kayıtlı başka bir iş var. Başka bir ad söyle."
        self.log(f"  kaydedildi: {phrase}")
        self.on_saved()
        return True, f"Tamam, kayıtlı işlere eklendi. “{phrase}” deyince yapılacak."

    def remember(self, text: str) -> tuple[bool, str]:
        """Talimatlara bir satır ekler."""
        problem = memory.add(text)
        self.worked = not problem
        if problem:
            return False, "Talimatlar dolu. Ayarlar > Talimatlar'dan yer aç." if problem == "full" else "Neyi hatırlayacağımı anlamadım."
        self.on_memory()
        return True, f"Tamam, talimatlara eklendi: {' '.join(text.split())}"

    def plan(self, when: str, goal: str) -> tuple[bool, str]:
        """Modelin verdiği işi zamanlar."""
        if m := schedule.REMIND.fullmatch(goal):  # listede kullanıcının dilinde görünsün
            goal = f"{dil.say('Hatırlatma')}: {m[1].strip()}"
        problem, job = schedule.save({**(asked := schedule.from_model(when, goal)), "screen": asked["screen"] and bool(schedule.SCREEN.search(self.saying))})
        if problem:
            return False, "Bu zaman geçmiş. İleri bir zaman söyle." if problem == "past" else "Zamanı anlayamadım. Tarihi ve saati söyle."
        self.log(f"  zamanlandı: {when}")
        self.on_plan()
        name = " ".join(goal.split())
        return True, f"Tamam, zamanlandı: {name}. Zamanı: {schedule.shown(job)}." if job["kind"] == "once" else f"Tamam, rutin işlere eklendi: {name}. İlk zamanı: {schedule.shown(job)}."

    def do_timed(self, job: dict) -> tuple[bool, str]:
        """Zamanı gelen iş. Kullanıcının o sıradaki konuşmasını ve "bunu kaydet" ile kastettiği son işini değiştirmez."""
        if m := schedule.REMIND.fullmatch(job["goal"]):
            return True, m[1].strip()
        kept = self.last, self.talk, self.goal, self.background
        self.timed, self.talk, self.background, self.open_mic = True, [], not job.get("screen"), False
        try:
            reply = self.handle(job["goal"])
            return self.worked is not False and not self.failed, dil.say(reply)
        finally:
            self.timed = False
            self.last, self.talk, self.goal, self.background = kept

    def _saved(self, job, command) -> str:
        """Kayıtlı iş: bütün satırları anlık komutsa modelsiz, değilse adımları modele göstererek yapılır."""
        self.log(f"  kayıtlı iş: {job['phrase']}")
        lines = [] if self.background else saved.instant(job)
        if not lines:
            return self._handle(command, "" if saved.ready(job) else saved.guide(job))
        said = []
        for i, line in enumerate(lines):
            if i and self.cancel.wait(0.3):
                return "İptal ettim."
            said.append(dil.say(self._handle(line)))
            if self.worked is False:
                break
        self.steps = lines
        return said[-1] if len(said) == 1 or not self.worked else " ".join(filter(None, said))

    def _model_note(self) -> str:
        """Bildirimin altında işi yapan model; modelsiz yapılan anlık işlerde boş."""
        used = self.using() if self.asked_model else {}
        return f"{dil.say('Model:')} {accounts.model_title(**used)}" if used else ""

    def _handle(self, text: str, guide: str = "") -> str:
        """guide: kayıtlı işin modele gösterilecek adımları."""
        cmd = None if guide else parse(text)
        if getattr(self.desk, "marks", False) and (cmd or not self.open_mic):  # sesli sözün komut olup olmadığını önce model anlar, orada silinir
            self.desk.erase()
        try:
            if cmd and not (self.background and cmd.kind in ("open", "site", "search", "youtube", "scroll", "type", "desktop", "close_window", "close_app", "close_every", "close_all", "window", "focus", "tab", "keys", "hotkey", "settings", "run", "maps", "many", "own") or self.background and getattr(cmd, "op", "").startswith("open")):  # bunlar pencereleri öne alır
                reply = self._file(cmd) if cmd.kind == "file" else self._fast(cmd)
                if reply is not None:
                    self.log(f"  anlık: {cmd.kind} {cmd.arg}")
                    self.steps = list(getattr(cmd, "said", ())) or [text.strip(" .!?…")]  # kaydedilirse adım olarak görünür, yine modelsiz çalışır
                    return reply
            self.asked_model = True
            model = self._ready()
            self.log(f"  {type(model).__name__} düşünüyor")
            self.desk.on_desktop = bool(re.search(r"\bmasa ?üst|\bdesktop\b|\bescritorio\b|\bbureau\b|\bschreibtisch\b|\bárea de trabalho\b", lower_tr(text)))
            about_files = mentioned(text) and getattr(self.desk, "files", None)
            listing = self.desk.files.listing(text) + "\n\n" if about_files else ""
            agent = Agent(self.desk, model, self._ask, self.cancel, self.log, self.on_step, ask=accounts.asks(), steer=self.steer, hand=Hand())
            agent.save, agent.fallback = self.keep, self._fallback
            agent.schedule, agent.remember = (None, None) if self.timed else (self.plan, self.remember)
            try:
                return agent.run(
                        text, (OPEN_MIC if self.open_mic else "") + ("Önceki konuşma:\n" + "\n".join(self.talk) + "\n\n" if self.talk else "") + memory.told() + listing, self.background, blind=bool(about_files), guide=guide)
            finally:
                self.thought = agent.thought
                self.steps = agent.steps
                self.told = agent.told
                self.worked = None if agent.ignored else agent.finished  # None: söz asistana değildi
        except ModelError as e:
            self.failed, self.worked = True, False
            self.log(f"  model: {e}")
            return str(e) if accounts.load() else "Bunun için bir yapay zekâ modeli gerekiyor. Yazı kutusunun yanından seç."
        except Exception as e:
            self.failed, self.worked = True, False
            self.log(f"  hata: {type(e).__name__}: {e}")
            return "Bir hata oldu, yapamadım."

    def _file(self, c) -> str | None:
        """Dosya işini modelsiz yapar. Neyin istendiği kesin değilse None: iş modele gider."""
        files = getattr(self.desk, "files", None)
        if not files:
            return None
        step = {"delete": "delete_file", "open": "open_file", "open_place": "open_file", "open_latest": "open_file", "rename": "rename_file", "move": "move_file", "copy": "copy_file"}.get(c.op, c.op)
        try:
            if c.op == "undo":
                return files.undo() if files.fresh and files.can_undo else None
            if c.op in ("create_file", "create_folder"):
                name, act = c.name, None
                if not name:
                    file = c.op == "create_file"
                    name = files.free_name(dil.say("Yeni metin belgesi" if file else "Yeni klasör"), c.place, ".txt" if file else "")
            elif c.op == "open_place":
                path = place_path(c.place)
                name, act = path.name, lambda: files.open(path)
            elif c.op == "open_latest":
                path = files.latest(c.place)
                if files.is_program(path) and not self._ask(f"{path.name} bir program. Açılsın mı?"):
                    self.worked = False
                    return "Peki, yapmadım."
                name, act = path.name, lambda: files.open(path)
            else:
                if c.name:
                    path = files.find(c.name, c.place, c.what, opening=c.op == "open")
                elif files.fresh and files.last and files.last.exists():
                    path = files.last
                else:
                    return None
                name = path.name
                if c.op in ("move", "copy"):
                    folder = place_path(c.to) if c.to in PLACES else files.find(c.to, what="folder")
                act = {"delete": lambda: files.delete(path), "open": lambda: files.open(path), "rename": lambda: files.rename(path, c.to),
                       "move": lambda: files.send(path, folder), "copy": lambda: files.send(path, folder, copy=True)}[c.op]
            if c.op == "delete" and accounts.asks() and not self._ask(f"{name} silinecek. Onaylıyor musun?"):
                self.worked = False
                return "Peki, yapmadım."
            shown = {"name": name}
            self.on_step(step, describe(step, shown, None), "start")
            try:
                if c.op == "create_file":
                    shown["name"] = actions.create_file(name, c.place or "desktop", "")
                    said = files.made(actions.folder_path(c.place or "desktop") / shown["name"])
                else:
                    said = act() if act else files.create_folder(name, c.place)
            except (OSError, ValueError):
                self.on_step(step, describe(step, shown, None, "yapılmadı").replace(" (yapılmadı)", ""), "fail")
                raise
            self.on_step(step, describe(step, shown, None, "yapıldı") if c.op != "create_file" else describe(step, shown, None, f"yapıldı, dosyanın adı {shown['name']}"), "done")
            return said
        except NotFound as e:
            self.worked = False  # iş modele giderse sonucu o belirler
            return str(e) if re.search(r"\.\w{2,5}(?:'\w+)?$", c.name) else None  # tam ad söylenmediyse model ne kastedildiğini anlamaya çalışır
        except PermissionError:
            self.worked = False
            return f"{c.name} için Windows izin vermedi. Dosya başka bir programda açık olabilir."
        except OSError as e:
            self.worked = False
            self.log(f"  dosya: {type(e).__name__}: {e}")
            return "Bir hata oldu, yapamadım."
        except ValueError as e:
            self.worked = False
            said = str(e)
            return said if said.endswith(".") else said[:1].upper() + said[1:] + "."

    def _ask(self, question):
        if self.background:
            notify(dil.say("Onayın gerekiyor"), dil.say(question), self._model_note())
        return self.confirm(question)

    def _sure(self, question, act) -> str:
        """Geri dönüşü olmayan anlık iş: "önce sor" kapalı olsa da sorulur, çünkü yanlış duyulmuş olabilir."""
        if self.timed:  # önceden istendi ve başında kimse olmayabilir: sorulmaz, durdurmaya zaman bırakılır
            notify(dil.say("Zamanlanmış iş 1 dakika sonra yapılacak"), f"{self.saying}\n{dil.say('Durdurmak için Esc tuşuna bas.')}")
            if self.cancel.wait(60):
                self.worked = False
                return "İptal ettim."
            act()
            return ""
        if not self._ask(question):
            self.worked = False
            return "Peki, yapmadım."
        act()
        return ""

    def _many(self, parts) -> str | None:
        """Birkaç anlık iş art arda. Biri yapılamayacaksa hiçbirine başlanmaz, işin tamamı modele gider."""
        for c in parts:
            if c.kind == "open" and not self.desk.can_open(c.arg) or c.kind == "close_app" and len(self.desk.windows_of(c.arg)) != 1 or c.kind == "close_every" and not self.desk.windows_of(c.arg):
                return None
        said = []
        for i, c in enumerate(parts):
            if i and self.cancel.wait(0.2):
                break
            reply = self._file(c) if c.kind == "file" else self._fast(c)
            if reply is None:  # arada bir şey değişti
                self.worked = False
                reply = "Bir hata oldu, yapamadım."
            said.append(dil.say(reply))
            if not self.worked:
                break
        return " ".join(filter(None, said))

    def _fast(self, c) -> str | None:
        now = datetime.datetime.now()
        match c.kind:
            case "time":
                return f"Saat {now:%H:%M}."
            case "date":
                if dil.current == "en":
                    return f"It's {EN_DAYS[now.weekday()]}, {EN_MONTHS[now.month - 1]} {now.day}."
                if dil.current in diller.DATES:
                    form, days, months = diller.DATES[dil.current]
                    return form.format(days.split()[now.weekday()], now.day, months.split()[now.month - 1])
                return f"Bugün {now.day} {MONTHS[now.month - 1]} {DAYS[now.weekday()]}."
            case "open":
                name = self.desk.open_app(c.arg)
                if not name and (reply := self._file(FileCommand("open", c.arg))):  # uygulama değilse aynı adlı dosya ya da klasör
                    return reply
                if not name and self.open_mic:
                    name = self.desk.open_app(c.arg, True)  # "Sputifli" → Spotify
                if not name and words.site(c.arg):
                    actions.webbrowser.open(words.site(c.arg))
                    return ""
                if not name and (self.open_mic or words.THINGS.search(c.arg)) and accounts.load():
                    return None  # ad yanlış duyulmuş olabilir ("Sputifli"): model ne dendiğini anlar
                self.worked = bool(name)
                return f"{name} açılıyor." if name else f"{c.arg} adında bir uygulama bulamadım."
            case "site":
                actions.webbrowser.open(c.arg)
            case "search":
                self.desk.search(c.arg)
            case "youtube":
                self.desk.search(c.arg, "youtube")
            case "maps":
                actions.webbrowser.open("https://www.google.com/maps/search/" + actions.urllib.parse.quote(c.arg))
            case "own":
                self.on_show(c.arg)
                self.worked = None  # iş değil: geçmişe yazılmaz, son işin yerini almaz
            case "calc":
                return c.arg
            case "battery":
                return system.battery()
            case "brightness":
                said = system.brightness(c.arg)
                self.worked = said.startswith("Parlaklık")
                return said
            case "settings":
                system.settings(c.arg)
            case "run":
                system.run(c.arg)
            case "hotkey":
                actions.press(c.arg)
            case "keys":
                actions.leave_own_window()
                actions.press(c.arg)
            case "tab":
                return "" if self.desk.tab(c.arg) else None
            case "window":
                return "" if self.desk.window(c.arg) else None
            case "focus":
                if self.desk.focus(c.arg):
                    return ""
                url = SITES.get(c.arg) or words.site(c.arg)  # "go to youtube": penceresi yoksa sitesi
                return None if not url else actions.webbrowser.open(url) and ""
            case "close_every":
                found = self.desk.windows_of(c.arg)
                self.desk.close(found)
                return "" if found else None
            case "close_all":
                found = [h for h, _ in windows.open_windows()]
                return self._sure(f"{len(found)} pencere kapatılacak. Onaylıyor musun?", lambda: self.desk.close(found)) if found else None
            case "power":
                asks = {"off": "Bilgisayar kapatılacak. Onaylıyor musun?", "restart": "Bilgisayar yeniden başlatılacak. Onaylıyor musun?", "logout": "Windows oturumu kapatılacak. Onaylıyor musun?"}
                if c.arg in asks:
                    return self._sure(asks[c.arg], lambda: system.power(c.arg))
                system.power(c.arg)
            case "empty_bin":
                if not system.bin_count():
                    return "Geri Dönüşüm Kutusu zaten boş."
                return self._sure("Geri Dönüşüm Kutusu boşaltılacak, içindekiler geri getirilemez. Onaylıyor musun?", system.empty_bin) or "Geri Dönüşüm Kutusu boşaltıldı."
            case "many":
                return self._many(c.parts)
            case "volume":
                said = actions.volume(c.arg)
                if c.arg == "?":
                    return said
            case "media":
                actions.press(c.arg)
            case "scroll":
                actions.leave_own_window()
                actions.scroll(c.arg)
            case "type":
                actions.leave_own_window()
                actions.type_text(c.arg)
            case "erase":
                self.desk.erase()
            case "desktop":
                actions.press("win+d")
            case "close_app":
                return None if not self.desk.close_app(c.arg) else ""
            case "shot":
                actions.press("win+printscreen")
                return "Ekran görüntüsü Resimler klasörüne kaydedildi."
            case "lock":
                actions.user32.LockWorkStation()
            case "close_window":
                self.desk.close_window()
        return ""


class Early:
    """Sözün bittiği kesinleşmeden başlayan çeviri: bitiş sessizliği beklenirken yazı hazır olur."""

    def __init__(self, stt, audio):
        self._out = []
        self._thread = threading.Thread(target=self._run, args=(stt, audio), daemon=True)
        self._thread.start()

    def _run(self, stt, audio):
        try:
            self._out.append(stt(audio))
        except Exception:
            pass  # söz bitince yeniden çevrilir

    def ok(self) -> bool:
        self._thread.join()
        return bool(self._out)

    def text(self):
        return self._out[0]


def loudness(frame) -> float:
    return min(1.0, float(np.sqrt(np.mean((frame / 32768.0) ** 2))) * 12)


class Lesson:
    """Süren ses tanıtma. ready: model hazır, cümle okunabilir."""

    def __init__(self):
        self.voices, self.ready, self.since = voiceprint.Enrolment(), False, 0.0
        self.listener = Listener(ListenerConfig(end_silence=1.0))  # okurken verilen kısa ara cümleyi bölmesin

    def begin(self):
        self.listener.listen_now(patient=True)
        self.ready, self.since = True, time.monotonic()


class Assistant:
    """Ses ve yazıyla gelen komutları tek sıradan yürütür. `emit(tür, veri)` arayüze haber verir."""

    brain = None
    early = None  # söylenmekte olan sözün önden çevirisi
    muted = False  # iş ya da dinleme sürerken mikrofon kullanıcı tarafından susturuldu
    show_part = staticmethod(lambda part: None)  # arayüz varsa ayarların bölümünü açar
    can_paint = False  # ekran katmanı varsa arayüz açar

    def __init__(self, device=None, log=store.log, emit=lambda kind, data=None: None):
        self.log, self.device = log, device
        self.changed = threading.Event()  # durum değişti: beklemedeki ses döngüsü hemen baksın

        def tell(kind, data=None):
            emit(kind, dil.say(data) if kind in ("reply", "notice", "question", "aside") else data)
            self.changed.set()
        self.emit = tell
        self.used = self.heard_at = time.monotonic()  # son kullanım; duyulan son söz
        self.resting = False  # uzun süredir kullanılmıyor: model bağlantısı kapalı
        self.loading = False  # ses modeli geri yükleniyor
        self.ears = self.stt = None
        self.stream = None  # açık mikrofon
        self.listener = Listener(ListenerConfig())
        self.lock = threading.RLock()  # listener birden çok iş parçacığından kullanılıyor
        self.cancel = threading.Event()
        self.jobs: queue.Queue = queue.Queue()
        self.answers: queue.Queue = queue.Queue()  # sözü yazıya çeviren işlev, True/False ya da None
        self.confirming = False
        self.ready = False
        self.teaching = False  # karşılamanın ilk sayfaları: gösterge gizli, kısayol ve "Hey Dexstant" henüz etkisiz
        self.practising = False  # karşılamanın deneme sayfası: her şey gerçekten çalışır, yapılan adım sayfaya bildirilir
        self.mic_on = True  # "Hey Dexstant" beklensin mi
        self.overheard: queue.Queue = queue.Queue(maxsize=2)  # (ses, kesin bize mi söylendi)
        self.clock = threading.Event()  # zamanlanmış işler değişti: sıradakine yeniden bakılsın
        self.steer = Steer()
        self.keep_next = ""  # iş sürerken "bunu kayıtlı işlerime ekle" dendi: iş bitince kaydedilir
        self.by_voice = False
        self.session = False  # "Hey Dexstant", mikrofon ya da kısayolla açılır; kullanıcı durdurana kadar açık kalır
        self.hidden = []  # dinlerken indirilen sohbet penceresi
        self.downloading = None
        self.stop_download = threading.Event()
        self.testing = 0.0  # mikrofon denemesi bu ana kadar sürer
        self.reopen = self.relist = False  # mikrofon değişti; mikrofon listesi yenilensin
        self.relisted = threading.Event()
        self.speaking = False  # sesli yanıt okunuyor: kendi sesini duyup komut sanmasın diye mikrofon dinlenmez
        self.mouth = threading.Lock()  # aynı anda tek söz
        self.hush = threading.Event()  # denenen ses sussun
        self.voice_percent = None  # yerel ses modeli iniyorsa yüzdesi
        self.stop_voice_download = threading.Event()
        self.gpu_percent = None  # ekran kartı dosyaları iniyorsa yüzdesi; 100: yükleniyor
        self.stop_gpu = threading.Event()
        self.voice_trouble = ""  # son söylenen neden: her cevapta yinelenmesin
        self.person = None  # kayıtlı ses; varsa ve ayar açıksa yalnızca o dinlenir
        self.enrolling = None  # sesini tanıtıyor: duyulan sözler komut değildir
        self.stop_enrolling = threading.Event()
        self.unsure = False  # ses tanıma çalışmadı, bir kez söylendi

    PAUSE = {"short": 0.5, "normal": 0.7, "long": 1.3}
    SENSE = {"low": 0.7, "normal": 0.5, "high": 0.3}

    DEAF = 3.0  # açık mikrofondan bu kadar saniye hiç ses verisi gelmezse aygıt gitmiş demektir

    PATIENT = 60  # sesini tanıtırken bu kadar saniye konuşulmazsa bırakılır

    REST = 600  # bu kadar saniye kullanılmazsa ağır parçalar bellekten bırakılır

    def awake(self, voice=False):
        """Kullanıcı geldi (pencere, kısayol, söz): bırakılan parçalar o komutunu bitirmeden geri yüklenir."""
        self.used = time.monotonic()
        if self.resting:
            self.resting = False
            self.jobs.put(("awake", None))
        if voice:
            self._ready_voice()

    def _ready_voice(self):
        self.heard_at = time.monotonic()
        if getattr(self.stt, "resting", False) and not self.loading:
            self.loading = True

            def load():
                try:
                    if self._picky():
                        voiceprint.awake()
                    self.stt.awake()
                finally:
                    self.loading = False
            threading.Thread(target=load, daemon=True).start()

    def _rest_if_unused(self):
        now = time.monotonic()
        if self.listener.busy or self.session or self.listener.recording or self.teaching or self.practising or self.downloading or self.enrolling:
            self.used = now
            return
        dropped = False
        if not self.resting and now - self.used > self.REST:
            self.resting = dropped = True
            self.jobs.put(("rest", None))
        if now - max(self.used, self.heard_at) > self.REST and getattr(self.stt, "resting", True) is False:
            self.stt.rest()
            voiceprint.rest()
            dropped = True
        if now - self.used > self.REST and not self.speaking:
            dropped = local_voice.rest() or dropped
        if dropped:
            windows.trim()

    def _link(self, brain, kind):
        """Yapay zekâ programının bağlantısını kapatır ya da yeniden açar; komut gelirse zaten kendisi açar."""
        try:
            if brain.model and kind == "awake":
                brain.model.warm_up()
            elif brain.model and self.resting and not self.listener.busy:
                brain.model.close()
                if brain.stand:
                    brain.stand[2].close()
        except (ModelError, OSError) as e:
            self.log(f"  bağlantı: {e}")

    def apply_sound(self):
        """Ayarlar > Ses."""
        s = accounts.sound()
        chime.loud = s["chime"]
        self.listener.cfg.end_silence, self.listener.cfg.speech_threshold = self.PAUSE[s["pause"]], self.SENSE[s["sense"]]
        if self.ears and not isinstance(self.device, int) and self.ears.device != s["mic"]:
            self.ears.device, self.reopen = s["mic"], True

    def set_sound(self, name, value):
        accounts.set_sound(name, value)
        self.apply_sound()
        if name == "chime":
            chime.play()  # seçilen düzey hemen duyulsun

    def microphones(self) -> list[str]:
        """Takılı mikrofonlar. Dinleme sürmüyorsa liste yenilenir, bunun için mikrofon bir an kapanıp açılır."""
        if not self.ears:
            return []
        if not self.session and not self.listener.busy and not self.speaking:
            self.relisted.clear()
            self.relist = True
            self.changed.set()
            self.relisted.wait(2)
        from .audio import microphones
        return microphones()

    def test_mic(self, on: bool):
        """Mikrofon denemesi: 10 saniye boyunca ses düzeyi arayüze gider, ses kaydedilmez."""
        self.testing = time.monotonic() + 10 if on else 0.0
        self.changed.set()

    def _load_voice(self) -> bool:
        try:
            s = accounts.sound()
            textfilter.set_wake(s["phrase"])
            self.mic_on = s["wake"] and bool(textfilter.wake_phrase)
            self.emit("mic", self.mic_on)
            if self.device is None:
                self.device = s["mic"]
            from .audio import Ears
            from .stt import Transcriber
            ears, self.stt = Ears(self.device), Transcriber()
            self.person = voiceprint.load()
            if self._picky():
                self._same(np.zeros(8000, np.int16))  # ilk söz beklemesin; dosya eksikse baştan anlaşılsın
            self.ears = ears  # en son: dinleme ancak hepsi hazırken başlasın
            self.apply_sound()
            self.log(f"Ses hazır ({self.stt.device}).")
        except Exception as e:
            self.ears = None
            self.log(f"Ses kullanılamıyor: {type(e).__name__}: {e}")
        return self.ears is not None

    def _prepare_voice(self):
        ok = self._load_voice()
        if ok:
            threading.Thread(target=self._wake_loop, daemon=True).start()
            self.log(f'Hazır. "{textfilter.wake_phrase}" de ya da ses düğmesine tıkla.' if textfilter.wake_phrase else "Hazır. Ses düğmesine tıkla ya da kısayola bas.")
        self.emit("voice", ok)
        windows.trim()  # yüklerken kullanılan sayfalar geri verilir

    def _wake_loop(self):
        """Duyulan sözler bu bilgisayarda çevrilir. Beklerken "Hey Dexstant" ile başlamayan hemen unutulur, kaydedilmez, gönderilmez.
        Sesle başlatılan iş sürerken ise duyulan her söz işi yönlendirebilir."""
        while True:
            audio, sure, voice = self.overheard.get()
            try:
                self._overhear(audio, sure, voice)
            except Exception as e:  # tek bir söz yüzünden "Hey Dexstant" susmasın
                self.log(f"  söz işlenemedi: {type(e).__name__}: {e}")

    # --- ses tanıma ---

    def _picky(self) -> bool:
        """Yalnızca kayıtlı kişi mi dinleniyor?"""
        return self.person is not None and accounts.sound()["only_me"]

    def _same(self, voice) -> bool:
        try:
            return voiceprint.same(voice, self.person)
        except Exception as e:  # model dosyası silinmiş ya da bozulmuş: Dexstant sahibine de sağır kalmasın, ama bunu söylesin
            self.log(f"Ses tanıma çalışmadı: {type(e).__name__}: {e}")
            if not self.unsure:
                self.unsure = True
                self.emit("notice", "Ses tanıma çalışmadı, şu an herkesin sesi dinleniyor. Ayarlar'dan sesini yeniden tanıt.")
            return True

    def _known(self, voice) -> bool:
        """Sözü söyleyen dinlenecek biri mi? Yazıya çevirmeden önce bakılır: yabancının sözü metne bile dönmez."""
        return voice is None or not self._picky() or self._same(voice)

    def _unclear(self, voice) -> bool:
        """"Dur" gibi, kimin söylediği anlaşılamayacak kadar kısa söz: yalnızca durdurma sözüyse sayılır."""
        return len(voice) < 0.7 * RATE

    @staticmethod
    def _stops(text) -> bool:
        c = parse(after_wake(text) or text) if text else None
        return bool(c and c.kind in ("sleep", "cancel"))

    def person_changed(self):
        self.person, self.unsure = voiceprint.load(), False

    def enrol(self, on: bool):
        """Sesini tanıtmayı başlatır ya da bırakır. Gelişmeler "enrol" haberiyle arayüze gider."""
        if not on:
            self.stop_enrolling.set()
            self._enrol_over("off")
            return
        with self.lock:
            if self.enrolling or not self.ears or self.listener.busy:
                return
            self.enrolling = Lesson()
        self._end()
        self.stop_enrolling.clear()
        threading.Thread(target=self._enrol, args=(self.enrolling,), daemon=True).start()

    def _enrol(self, lesson):
        try:
            if not voiceprint.pull(lambda p: self.emit("enrol", {"state": "download", "percent": p}), self.stop_enrolling):
                return self._enrol_over("off", lesson)
            voiceprint.awake()
        except Exception as e:
            self.log(f"Ses tanıma hazırlanamadı: {type(e).__name__}: {e}")
            if not isinstance(e, ModelError):  # dosya bozuk: sonraki denemede yeniden insin
                voiceprint.model_file().unlink(missing_ok=True)
            return self._enrol_over("failed", lesson, dil.say(str(e) if isinstance(e, ModelError) else "Ses tanıma bu bilgisayarda çalışmadı."))
        with self.lock:
            if self.enrolling is lesson:
                lesson.begin()
                self.emit("enrol", {"state": "read", "step": 0, "problem": ""})
        self.changed.set()

    def _enrol_over(self, state, lesson=None, why=""):
        with self.lock:
            if not self.enrolling or lesson and self.enrolling is not lesson:
                return
            self.enrolling = None
            self.listener._reset()
        self.emit("enrol", {"state": state, "why": why})

    def _enrol_hears(self, lesson, frame, score):
        """Tanıtma sürerken gelen mikrofon karesi."""
        event = lesson.listener.feed(frame, score)
        self.emit("enrol_level", {"level": loudness(frame), "speech": score >= lesson.listener.cfg.speech_threshold})
        if isinstance(event, Utterance):
            problem = lesson.voices.add(event.voice)
            lesson.begin()
            if lesson.voices.done:
                lesson.voices.save(self.ears.device if isinstance(self.ears.device, str) else None)
                accounts.set_sound("only_me", True)
                self.person_changed()
                return self._enrol_over("done", lesson)
            self.emit("enrol", {"state": "read", "step": len(lesson.voices.traces), "problem": problem})
        elif time.monotonic() - lesson.since > self.PATIENT and not lesson.listener._started:  # kullanıcı gitti: mikrofon açık kalmasın
            self._enrol_over("off", lesson)

    def _overhear(self, audio, sure, voice=None):
        if self.muted:
            self._resume()
            return
        working = sure or self._steerable()
        if (working or self.mic_on) and not self._known(voice):
            if working and self._unclear(voice) and self._stops(text := self.stt(audio)):
                return self._redirect(text, sure)
            if sure:
                self._resume()  # duraklatılan işi yabancının sözü bekletmesin
            if self.practising:
                self.emit("stranger")
            return
        if sure or self._steerable():
            try:
                text = self.stt(audio)
            except Exception as e:
                self.log(f"  söz çevrilemedi: {type(e).__name__}")
                text = None
            self._redirect(text, sure)
            return
        if not self.mic_on:
            return
        try:
            rest = self.stt.wake(audio)
        except Exception as e:
            self.log(f"  uyandırma denetlenemedi: {type(e).__name__}")
            return
        if rest is None:
            if self.practising and (heard := getattr(self.stt, "heard", "")):
                self.emit("unheard", heard[:60])  # yalnızca deneme sayfasında gösterilir, saklanmaz
            return
        if self.teaching:
            return
        self._lesson("wake")
        if self.confirming:
            self.stop()
        elif self.listener.busy:
            self._redirect(rest, True) if len(rest) > 1 else self._interrupt()
        elif len(rest) > 1:
            self._begin()
            self._enqueue("spoken", rest)  # tek nefeste: "Hey Dexstant, saat kaç"
        else:
            with self.lock:
                if not self.listener.busy and not self.listener.recording:
                    self._begin()
                    self.listener.woke()
                    self.on_event(Woke())

    def _lesson(self, name):
        if self.practising:
            self.emit("lesson", name)

    def practise(self, on: bool):
        """Karşılamanın deneme sayfası açılınca gerçek dinleme kullanılabilir olur, sayfadan çıkınca açık kalan dinleme kapanır."""
        if self.practising:  # ilk sayfada başlamış hesap bağlama ise sürsün
            self.stop()
            self._end()
        self.teaching, self.practising = not on, on
        self.emit("quiet", not on)

    def graduate(self):
        """Karşılama bitti: günlük kullanım başlar."""
        self.practise(True)
        self.practising = False

    def _steerable(self) -> bool:
        """Sesle başlatılan iş sürüyor: "Hey Dexstant" demeden de yönlendirilebilir."""
        return self.session and self.listener.busy and not self.confirming

    def _interrupt(self):
        """İş sürerken yalnızca "Hey Dexstant" dendi: iş bekler, sıradaki söz dinlenir."""
        with self.lock:
            if not self.listener.busy or self.confirming or self.listener.recording:
                return
            self.steer.pause()
            self.by_voice = True
            self.emit("job", {"voice": True})
            self.emit("session", True)
            self.listener.woke(patient=False)  # konuşulmazsa iş sürsün
            self.on_event(Woke())

    def _resume(self):
        """Duraklatılan iş sürer."""
        with self.lock:
            if self.steer.paused:
                self.steer.resume()
                self.emit("session", self.session)
                if self.listener.busy:
                    self.emit("state", "thinking")

    def _redirect(self, text, sure):
        """İş sürerken söylenen söz: durdurma sözüyse durdurur, değilse süren işe iletir."""
        rest = after_wake(text) if text else None
        if rest is not None:
            text, sure = rest, True
        with self.lock:
            if text and self.listener.busy and not self.cancel.is_set():
                c = parse(text)
                if c and c.kind in ("sleep", "cancel"):
                    self._lesson("stop")
                    self.stop()
                elif (want := saved.wants(text)) and not want[0]:
                    self.keep_next = text
                else:
                    self.log(f"» (iş sürerken) {text}")
                    self.steer.say(text, sure)
                    if sure:  # yeni yön verildi: yazmayı ya da fareyi bırakmış demektir
                        self.resume_job()
                self._resume()
                if not self.cancel.is_set():
                    self.emit("heard", text)
                return
            self._resume()
            if text and (sure or self.session) and not self.listener.busy:  # iş tam o sırada bitti
                self._enqueue("spoken", text)

    def _begin(self):
        """Dinlemeyi açar: sohbet penceresi iner, yalnızca üstteki gösterge kalır."""
        if not self.session:
            self._unmute()
            self.awake(voice=True)
            self.session = True
            v = accounts.voice()
            if v["on"] and v["engine"] == "local" and v["local"]:  # ilk cevap beklemesin
                threading.Thread(target=local_voice.warm, daemon=True).start()
            self.emit("session", True)
            self.hidden = [] if self.practising else windows.hide_own()

    def _end(self):
        """Dinlemeyi kapatır, sohbet penceresini yerine getirir. Süren iş kendi biter."""
        with self.lock:
            if not self.session:
                return
            self.session = False
            self._unmute()
            self.emit("session", False)
            if not self.listener.busy:
                self.listener.set_busy(False)
                self.emit("state", "idle")
        self.log("Dinleme kapandı.")
        windows.bring_back(self.hidden)

    def _rest(self):
        """İş bitti: dinleme açıksa sıradaki sözü bekler, değilse boşa çıkar."""
        with self.lock:
            stopped = self.cancel.is_set()
            if self.steer.paused and self.listener.recording and not stopped and not self.session:
                self.session, self.hidden = True, []  # yazılı iş sürerken "Hey Dexstant" dendi, söz bitmeden iş sonlandı
            left = [t for t, sure in self.steer.take() if not stopped and (sure or self.session)]
            self.steer = Steer()
            self.emit("session", self.session)
            if self.session:
                self.listener.busy = False
                self.listener.woke()  # o sırada başlamış sözün başı kaybolmaz
            else:
                self.listener.set_busy(False)
                self._unmute()
            self.emit("state", "listening" if self.session else "idle")
            if left:
                self._enqueue("spoken", ". ".join(left))

    # --- dışarıdan çağrılanlar (arayüz ve ses) ---

    def _enqueue(self, kind, data=None) -> bool:
        with self.lock:
            if not self.ready or self.listener.busy:
                return False
            self.cancel.clear()
            self.listener.set_busy(True)
        self.awake()
        self.jobs.put((kind, data))
        return True

    def submit(self, text: str):
        return self._enqueue("text", text)

    def connect(self, provider="chatgpt", model=None, key=None):
        return self._enqueue("connect", (provider, model, key))

    def download(self, model: str):
        """Yerel modeli arka planda indirir, bitince ona geçer. İndirirken komut verilebilir."""
        if self.downloading:
            return
        self.downloading = model
        self.stop_download.clear()
        threading.Thread(target=self._download, args=(model,), daemon=True).start()

    def _download(self, model):
        try:
            self.emit("pull", {"model": model, "percent": 0})
            done = local_models.pull(model, lambda p: self.emit("pull", {"model": model, "percent": p}), self.stop_download)
            while done and not self.stop_download.is_set() and not self.connect("ollama", model):
                time.sleep(0.2)  # süren komut bitsin
        except ModelError as e:
            self.emit("notice", str(e))
        finally:
            self.downloading = None
            self.emit("pull", None)

    def answer(self, yes: bool):
        if self.confirming:
            self.answers.put(bool(yes))

    def clear_marks(self):
        """Ekrandaki çizim ve yazıları modele sormadan siler; süren iş durmaz."""
        self.emit("paint", {"kind": "erase"})
        if self.brain:
            self.brain.desk.marks = False

    def stop(self):
        if self.listener.busy and not self.cancel.is_set():
            self.log("Durduruldu.")
            self.cancel.set()
            self.answers.put(None)

    def hotkey(self):
        """Kısayol."""
        self.toggle()
        if self.session:
            self._lesson("hotkey")

    def toggle(self):
        """Dinlemeyi açar; açıksa kapatır, süren işi de durdurur."""
        if self.teaching or self.enrolling:
            return
        if self.listener.busy or self.session:
            self.stop()
            self._end()
        elif self.ears:
            self.talk()
        else:
            self.emit("notice", "Ses henüz hazır değil. Birkaç saniye sonra yeniden dene.")

    def mute(self):
        """Üstteki mikrofon düğmesi: iş ya da dinleme sürerken mikrofonu gerçekten kapatır, yeniden basınca açar. İş durmaz."""
        with self.lock:
            if not self.session and not self.listener.busy:
                return
            if self.muted:
                self._unmute()
                if self.confirming:
                    self.listener.listen_now()
                elif self.session and not self.listener.busy:
                    self.listener.woke()
                return
            self.muted, self.early = True, None
            self.listener._reset()
            self.emit("muted", True)
            self._resume()
        if self.confirming:
            windows.show_own()  # sesle cevaplanamaz, düğmeler görünsün

    def _unmute(self):
        if self.muted:
            self.muted = False
            self.emit("muted", False)

    def talk(self):
        """Düğmeyle konuşma: uyandırma sözü beklemeden dinlemeyi açar, açıksa kapatır."""
        if self.teaching or self.enrolling:
            return
        if self.session:
            return self._end()
        with self.lock:
            if not self.ready or not self.ears or self.listener.busy:
                return
            self._begin()
            self.listener.listen_now(patient=True)
            self.on_event(Woke())

    def set_mic(self, on: bool):
        self.mic_on = bool(on)
        if not on:
            self._resume()
            self._end()
        self.emit("mic", self.mic_on)

    # --- işçi ---

    def _speak(self, text, stop=lambda: False) -> str:
        """Metni okur, bitene ya da susturulana kadar bekler. Olmazsa nedenini döndürür."""
        v = accounts.voice()
        local = v["engine"] == "local"
        key = None if local else accounts.load_key("elevenlabs")
        voice = v["local_id"] if local else v["id"]
        if not (v["local"] if local else key and voice):
            return ""
        with self.mouth:
            with self.lock:
                was, self.speaking = self.listener.recording, True
                self.listener._reset()  # yarım duyulan söz bu sesle birleşmesin
                self.listener.recording = was
            try:
                if speech.say(dil.say(text), key, voice, dil.current, stop):
                    time.sleep(0.15)  # hoparlörde kalan son ses de duyulmasın
                return ""
            except ModelError as e:
                self.log(f"  sesli yanıt: {e}")
                return str(e)
            finally:
                self.speaking = False

    def _answer_aloud(self, text, stop=lambda: False):
        """Sesle verilen komutun cevabını okur. Okuyamazsa iş aksamaz, nedeni sohbete bir kez yazılır."""
        if not self.by_voice or not accounts.voice()["on"] or self.cancel.is_set() or self.steer.paused:  # son durumda kullanıcı konuşuyor
            return
        self.hush.set()
        why = self._speak(text, lambda: self.cancel.is_set() or stop())
        if why and why != self.voice_trouble:
            self.emit("aside", why)
        if not self.cancel.is_set():
            self.voice_trouble = why

    def try_voice(self) -> str:
        """Ayarlardaki "Dene": seçili sesle bir cümle okur, okurken yeniden basılırsa susar."""
        if self.speaking or self.listener.busy:
            self.hush.set()
            return ""
        self.hush.clear()
        return self._speak("Merhaba, cevaplarınızı bu sesle okuyacağım.", self.hush.is_set)

    def download_voice(self):
        """Yerel ses modelini arka planda indirir, bitince onu kullanır."""
        if self.voice_percent is not None:
            return
        self.voice_percent = 0
        self.stop_voice_download.clear()

        def step(percent):
            self.voice_percent = percent
            self.emit("voice_pull", percent)

        def run():
            done = False
            try:
                step(0)
                if done := local_voice.pull(step, self.stop_voice_download):
                    accounts.set_voice("engine", "local")
                    accounts.set_voice("on", True)
                    self.voice_trouble = ""
            except ModelError as e:
                self.emit("notice", str(e))
            finally:
                self.voice_percent = None
                self.emit("voice_pull", None)
            try:
                if done and local_voice.slow():
                    self.emit("notice", "Yerel ses modeli bu bilgisayarda yavaş çalışıyor, sesli yanıtlar gecikebilir. Daha hızlısı için Ayarlar'dan ElevenLabs'i kullanabilirsin.")
            except ModelError as e:
                self.emit("notice", str(e))
        threading.Thread(target=run, daemon=True).start()

    def gpu_state(self) -> dict:
        """Ayarlar > Ses: ekran kartı var ama kullanılmıyorsa indirme önerilir."""
        from . import gpu
        from .stt import has_large
        offer = self.gpu_percent is None and getattr(self.stt, "device", "") == "cpu" and gpu.card() and not gpu.usable(has_large())
        return {"offer": offer, "percent": self.gpu_percent, "size": round(gpu.TOTAL / 1e9, 1)}

    def download_gpu(self):
        """Ekran kartı dosyalarını arka planda indirir, bitince dinlemeyi yeniden başlatmadan karta geçirir."""
        if self.gpu_percent is not None or not self.stt:
            return
        self.gpu_percent = 0
        self.stop_gpu.clear()

        def step(percent):
            self.gpu_percent = percent
            self.emit("gpu", percent)

        def run():
            from . import gpu
            from .stt import Transcriber, has_large
            try:
                step(0)
                if gpu.pull(step, self.stop_gpu, has_large()):
                    step(100)
                    new = Transcriber()
                    if new.device == "cuda":
                        self.stt = new
                        self.emit("notice", "Konuşmanız artık ekran kartında yazıya çevriliyor.")
                    else:
                        self.emit("notice", "Ekran kartı kullanılamadı, dinleme işlemcide sürüyor. NVIDIA sürücünü güncellemeyi dene.")
            except ModelError as e:
                self.emit("notice", str(e))
            except Exception as e:
                self.log(f"Ekran kartı: {type(e).__name__}: {e}")
                self.emit("notice", "Ekran kartı kullanılamadı, dinleme işlemcide sürüyor. NVIDIA sürücünü güncellemeyi dene.")
            finally:
                self.gpu_percent = None
                self.emit("gpu", None)
        threading.Thread(target=run, daemon=True).start()

    def _confirm(self, question: str) -> bool:
        self.log(f"  onay: {question}")
        while not self.answers.empty():
            self.answers.get_nowait()
        self.confirming = True
        try:
            if not self.by_voice or self.muted:  # sesli işte soru üstteki göstergede çıkar, sesle cevaplanır
                windows.show_own()  # odağı almadan
            self.emit("question", question)
            self.emit("state", "confirm")
            self._answer_aloud(question + ("" if self.muted else " Evet ya da hayır de."), lambda: not self.answers.empty())
            if self.cancel.is_set():
                return False
            if self.ears and not self.muted and (self.mic_on or self.by_voice):
                with self.lock:
                    self.listener.listen_now()
            answer = self.answers.get(timeout=30)
        except queue.Empty:
            answer = None
        finally:
            self.confirming = False
            with self.lock:
                self.listener.set_busy(True)
                self.steer.resume()
            self.emit("state", "thinking")
        if answer is None or isinstance(answer, bool):
            yes = bool(answer)
        else:
            text = answer()
            self.log(f"  cevap: {text}")
            yes = is_yes(text)
        return yes and not self.cancel.is_set()

    def _do(self, brain, kind, data):
        self.emit("state", "thinking")
        self.by_voice = kind in ("audio", "spoken")
        self.emit("job", {"voice": self.by_voice})
        if kind == "connect":
            why = []
            provider, model, key = data
            before = accounts.known()
            ok = accounts.connect(provider, model, tell=why.append, key=key or "", cancel=self.cancel)
            if ok:
                brain.drop_stand(forget=True)
                if brain.model:
                    brain.model.close()
                brain.model = None
                brain.warm_up()
            self._emit_account()
            if not ok or not self.teaching and provider not in before:  # modeller arasında geçerken kutunun yanındaki ad yeter
                self.emit("notice", f"{accounts.label()} bağlandı ve kullanıma hazır." if ok else why[0] if why else "Giriş tamamlanmadı.")
            return
        if kind == "timed":
            return self._do_timed(brain, data)
        start = time.perf_counter()
        text = data() if kind == "audio" else data
        if kind == "audio" and text and (rest := after_wake(text)) is not None:
            text = rest or None  # dinlerken de "Hey Dexstant" diyebilir
            self._lesson("wake")
        heard = time.perf_counter()
        if text is None:
            self.log("  (anlaşılmadı, geçildi)")
            return
        self.log(f"» {text}")
        self.emit("heard", text)
        if self.cancel.is_set():
            return
        if self.by_voice and (c := parse(text)) and c.kind == "sleep":
            self._lesson("stop")
            return self._end()
        brain.open_mic, brain.steer = self.by_voice, self.steer
        brain.thought = 0.0
        self.keep_next = ""
        brain.worked, brain.steps, brain.asked_model, brain.failed = None, [], False, False
        reply = brain.handle(text)
        self._record(brain, text, reply)
        if self.keep_next and not self.cancel.is_set():
            reply = " ".join(filter(None, (dil.say(reply), dil.say(brain.handle(self.keep_next)))))
        self.log(f"  yazıya çevirme {heard - start:.2f} sn, iş {time.perf_counter() - heard:.2f} sn")
        if reply:
            self.log(f"« {reply}")
            if not self.by_voice:  # sesli işte cevap üstteki göstergede de görünür
                windows.show_own(restore=False)
            self.emit("reply", reply)
        if brain.thought:
            self.emit("took", {"thought": round(brain.thought, 1)})
        if reply:
            self._answer_aloud(reply)

    def _record(self, brain, goal, reply):
        """İş geçmişine yazar. Sohbet, yalnızca cevaplanan soru ve modelsiz yapılan anlık komut iş sayılmaz; asistana söylenmemiş söz de."""
        stopped = self.cancel.is_set()
        if not (brain.background or brain.asked_model and brain.steps) or brain.worked is None and not stopped:
            return
        used = brain.using() if brain.asked_model else {}
        self._history(goal, "stopped" if stopped else "fail" if brain.failed or brain.worked is False else "ok", "" if stopped else dil.say(reply), brain.steps, "", accounts.model_title(**used) if used else "", brain.background)

    def _history(self, *a):
        try:
            history.add(*a)
        except (OSError, ValueError) as e:  # geçmiş yazılamadı diye iş yapılmamış sayılmaz
            self.log(f"  geçmiş: {e}")
        self.emit("history")

    def resume_job(self):
        """"Devam et": kullanıcının faresini, klavyesini bekleyen iş hemen sürer."""
        if hand.current:
            hand.current.resume()

    def repeat(self, item_id) -> bool:
        """Geçmişteki işi yeniden yapar; arka planda yapıldıysa yine arka planda."""
        job = history.get(item_id)
        if not job:
            return False
        goal = job["goal"]
        if job.get("background") and not wants_background(goal)[0]:
            goal = f"{'arka planda' if dil.current == 'tr' else dil.say('arka planda')} {goal}"
        return self.submit(goal)

    def watch_clock(self):
        """Zamanı gelen işleri başlatır."""
        schedule.tidy()
        while True:
            self.clock.wait(schedule.wait())
            self.clock.clear()
            try:
                self.check_clock()
            except Exception as e:  # okunamayan liste döngüyü durdurmasın
                self.log(f"  zamanlama: {type(e).__name__}: {e}")
                time.sleep(5)

    def check_clock(self, now=None):
        """Zamanı gelenlerden ilkini sıraya koyar. Başka iş sürüyor, kullanıcı konuşuyor ya da ekran kilitliyse az sonra yeniden bakılır."""
        for job in schedule.due(now):
            remind = schedule.REMIND.fullmatch(job["goal"])
            if remind and self.ready and self.listener.busy and not self.listener.recording and not schedule.late(job, now):  # süren iş dakikalarca sürebilir, hatırlatma beklemez
                schedule.started(job["id"], now)
                schedule.finished(job["id"], True, remind[1].strip())
                self._remind(remind[1].strip())
                self._history(job["goal"], "ok", "", (), "remind")
                self.emit("timed")
            elif schedule.late(job, now):
                schedule.started(job["id"], now)
                schedule.finished(job["id"], False, "Zamanı geldiğinde bilgisayar ya da Dexstant kapalıydı.")
                self._history(job["goal"], "fail", "Zamanı geldiğinde bilgisayar ya da Dexstant kapalıydı.", (), "timed")
                notify(dil.say("Zamanlanmış iş kaçırıldı"), job["goal"], dil.say("Zamanı geldiğinde bilgisayar ya da Dexstant kapalıydı."))
                self.emit("timed")
            elif self.teaching or self.practising or self.enrolling or self.listener.recording or windows.locked() and not remind:
                return time.sleep(1)
            elif self._enqueue("timed", job):
                schedule.started(job["id"], now)
                return
            else:
                return time.sleep(1)

    def run_now(self, job_id) -> bool:
        """Ayarlardaki "Şimdi yap": sıradaki zamanı değişmez."""
        job = next((j for j in schedule.jobs() if j["id"] == job_id), None)
        return bool(job) and self._enqueue("timed", job)

    def _do_timed(self, brain, job):
        name, note = " ".join(job["goal"].split()), ""
        self.log(f"» (zamanı geldi) {name}")
        self.emit("timed_job", {"name": name, "state": "start"})
        self.emit("timed")
        brain.steer, brain.thought, brain.asked_model, self.keep_next = self.steer, 0.0, False, ""
        brain.worked, brain.failed, brain.steps = None, False, []
        background = not job.get("screen")
        if job.get("screen") and self.cancel.wait(3):  # imleç alınmadan önce kullanıcı görsün, isterse durdursun
            ok, reply = False, dil.say("İptal ettim.")
        else:
            ok, reply = brain.do_timed(job)
        stopped = self.cancel.is_set()
        ok = ok and not stopped
        schedule.finished(job["id"], ok, "İptal ettim." if stopped else textfilter.plain(reply))
        used = brain.using() if brain.asked_model else {}
        remind = schedule.REMIND.fullmatch(job["goal"])
        self._history(job["goal"], "stopped" if stopped else "ok" if ok else "fail", "" if stopped or remind else reply, () if remind else brain.steps, "remind" if remind else "timed", accounts.model_title(**used) if used else "", background)
        self.log(f"« {reply}")
        self.emit("timed_job", {"name": name, "state": "done" if ok else "fail"})
        self.emit("timed")
        if reply:
            self.emit("reply", reply)
        if not stopped:
            if schedule.REMIND.fullmatch(job["goal"]):
                return self._remind(reply)
            title = "Zamanlanmış iş tamamlandı" if ok else "Zamanlanmış iş tamamlanamadı"
            notify(dil.say(title), f"{name[:80]}\n{textfilter.plain(reply or dil.say('Yapıldı.'))}", brain._model_note())

    def _remind(self, text):
        notify(dil.say("Hatırlatma"), textfilter.plain(text), silent=True)
        chime.alarm()

    def _emit_account(self):
        self.emit("account", accounts.label())
        self._emit_model()

    def _emit_model(self):
        """Modelin tam adı ve kalan istek internetten gelebilir; komutları bekletmesin."""
        threading.Thread(target=lambda: self.emit("model", accounts.model_now(self.brain.using() if self.brain else None)), daemon=True).start()

    def _worker(self, started):
        brain = self.brain = Brain(self._confirm, self.cancel, self.log, on_step=lambda kind, text, state: self.emit("step", {"kind": kind, "text": text, "state": state}),
                      paint=(lambda d: self.emit("paint", d)) if self.can_paint else None)
        brain.on_saved, brain.on_switch = lambda: self.emit("jobs"), self._emit_model
        brain.on_show = self.show_part
        brain.on_memory, brain.on_plan = lambda: self.emit("memory"), lambda: (self.emit("timed"), self.clock.set())
        brain.on_job = lambda name, state: self.emit("saved_job", {"name": name, "state": state})
        self._emit_account()
        for models in (accounts.gemini_models, accounts.claude_models):
            threading.Thread(target=models, args=(True,), daemon=True).start()  # menü açılınca liste hazır olsun
        threading.Thread(target=self._prepare_voice, daemon=True).start()  # yazarak kullanım sesi, ses de modelin bağlanmasını beklemesin
        self.ready = True
        self.emit("state", "idle")
        started.set()
        try:
            brain.warm_up()
        except (ModelError, OSError) as e:
            self.log(f"Uyarı: {e} Şimdilik yalnızca anlık komutlar çalışır.")
        while True:
            kind, data = self.jobs.get()
            if kind in ("rest", "awake"):
                self._link(brain, kind)
                continue
            try:
                self._do(brain, kind, data)
                if kind != "connect" and accounts.load().get("provider") == "openrouter":
                    self._emit_model()  # kalan ücretsiz istek azaldı
            except Exception as e:
                self.log(f"  hata: {type(e).__name__}: {e}")
                self.emit("reply", f"Bir hata oldu: {e}")
            finally:
                self._rest()

    # --- ses döngüsü ---

    def on_event(self, event):
        if isinstance(event, Woke):
            self.log("Dinliyorum…")
            self.emit("state", "listening")
            chime.play()
        elif isinstance(event, Timeout):
            if self.confirming:
                self.listener.listen_now()  # susmak hayır demek değildir: soru, süresi dolana kadar düğmeyi ya da sözü bekler
            elif self.steer.paused:
                self._resume()
            elif self.session:
                self._end()  # çağrıldı ama komut gelmedi
            else:
                self.emit("state", "idle")
        elif isinstance(event, Overheard):
            self._hear(event, False)
        elif isinstance(event, Draft):
            if getattr(self.stt, "device", "") == "cuda":  # işlemcide boşa çeviri bilgisayarı yorar
                self.early = Early(self.stt, event.audio)
        elif isinstance(event, Utterance):
            early, self.early = self.early if event.drafted else None, None
            said = lambda: early.text() if early and early.ok() else self.stt(event.audio)
            if not self._known(event.voice):
                if self._unclear(event.voice) and not self.confirming and not self.steer.paused:
                    self._enqueue("audio", lambda: text if self._stops(text := said()) else None)
                    return
                self.log("  (başka bir ses, geçildi)")
                if self.steer.paused and not self.confirming:
                    self._resume()  # duraklatılan işi yabancının sözü bekletmesin
                else:  # soru ya da dinleme sürüyor: sıradaki söz beklenir
                    self.listener.listen_now(patient=self.session and not self.confirming)
                    if not self.confirming:
                        self.emit("stranger")
                return
            if self.confirming:
                self.answers.put(said)
            elif self.steer.paused:
                self._hear(event, True)
            else:
                self._enqueue("audio", said)

    def _hear(self, event, sure):
        try:
            self.overheard.put_nowait((event.audio, sure, event.voice))
        except queue.Full:
            self._resume()

    def _pause(self):
        """Mikrofon kapalıyken bekler: iş sürerken Esc sık denetlenir, boştayken yalnızca bir değişiklik olunca uyanır."""
        self.changed.wait(0.05 if self.listener.busy else 1)
        self.changed.clear()

    def _listen(self):
        while True:
            try:
                self._listening()
            except Exception as e:  # kendiliğinden yeniden başlar; yoksa Dexstant sağır kalırdı
                self.log(f"Dinleme kesildi: {type(e).__name__}: {e}")
                self._shut()
                time.sleep(1)

    def _shut(self):
        """Açık mikrofonu bırakır."""
        stream, self.stream = self.stream, None
        try:
            if stream:
                stream.close()
        except Exception as e:  # aygıt çıkarılmış olabilir
            self.log(f"Mikrofon kapatılamadı: {e}")

    def _listening(self):
        tested, looked, fed = False, time.monotonic(), 0.0
        while True:
            if self.listener.busy and actions.esc_down():
                self.stop()
            if time.monotonic() - looked > 5:
                looked = time.monotonic()
                self._rest_if_unused()
            if not self.ears:
                self._pause()
                continue
            testing = time.monotonic() < self.testing
            if tested and not testing:
                self.emit("mic_level", None)
            tested = testing
            wanted = not self.muted and (self.mic_on or self.session or self.listener.recording) or testing or bool(self.enrolling and self.enrolling.ready)
            if self.reopen or self.relist:
                if self.stream:
                    self._shut()
                    self.ears.reset()
                if self.relist:
                    from .audio import refresh
                    try:
                        refresh()
                    except Exception as e:
                        self.log(f"Mikrofonlar yenilenemedi: {e}")
                    self.relisted.set()
                self.reopen = self.relist = False
            if wanted != (self.stream is not None):  # gerekmiyorsa mikrofon gerçekten bırakılır
                if self.stream:
                    self._shut()
                    while not self.ears.frames.empty():
                        self.ears.frames.get_nowait()
                    self.ears.reset()
                else:
                    try:
                        self.stream = self.ears.stream()
                        self.stream.start()
                        fed = time.monotonic()
                    except Exception as e:
                        self._shut()
                        self.log(f"Mikrofon açılamadı: {e}")
                        self.testing = 0.0
                        self.emit("notice", "Mikrofon açılamadı. Windows gizlilik ayarlarını denetle.")
                        self.set_mic(False)
            if not self.stream:
                self._pause()
                continue
            try:
                frame = self.ears.frames.get(timeout=0.2)
            except queue.Empty:
                if time.monotonic() - fed > self.DEAF and not self.speaking:  # "Dinliyorum" yazarken duymuyor olmasın
                    self.log("Mikrofondan ses gelmiyor, yeniden açılıyor.")
                    self.relist = True
                continue
            fed = time.monotonic()
            if self.speaking:
                continue
            score = self.ears.score(frame)
            if lesson := self.enrolling:
                try:
                    if lesson.ready:
                        self._enrol_hears(lesson, frame, score)
                except Exception as e:
                    self.log(f"Ses tanıtılamadı: {type(e).__name__}: {e}")
                    self._enrol_over("failed", lesson, dil.say("Ses tanıma bu bilgisayarda çalışmadı."))
                continue
            if testing:
                self.emit("mic_level", {"level": loudness(frame), "speech": score >= self.listener.cfg.speech_threshold})
            with self.lock:
                if self.muted:
                    continue
                event = self.listener.feed(frame, score, overhear=self.mic_on or self._steerable())
                if self.listener._started:
                    self._ready_voice()
                if event:
                    self.on_event(event)
                if self.listener.recording and not self.confirming:
                    self.emit("level", loudness(frame))

    def run(self):
        started = threading.Event()
        threading.Thread(target=self._worker, args=(started,), daemon=True).start()
        while not started.wait(0.2):
            pass
        self._listen()
