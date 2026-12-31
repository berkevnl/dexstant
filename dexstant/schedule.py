"""Zamanlanmış işler: bir kez ya da düzenli olarak, zamanı gelince kendiliğinden yapılan işler. Yalnızca bu bilgisayarda durur."""
import calendar
import datetime
import json
import os
import re
import uuid
from pathlib import Path

from . import saved
from .textfilter import lower_tr

KINDS = ("once", "daily", "weekly", "monthly", "every")
LATE = datetime.timedelta(minutes=60)  # bilgisayar kapalıyken zamanı geçen iş bu süre içinde açılırsa yine yapılır
KEPT = datetime.timedelta(days=7)  # yapılamamış geçici iş listede bu kadar kalır; yapılan hemen kalkar
REMIND = re.compile(r"\s*(?:hatırlat(?:ma)?|remind(?:er)?|recordar|recordatorio|rappel|erinnerung|lembrete)\s*:\s*(.+)", re.I | re.S)
_lock = saved._lock
SCREEN = re.compile(r"\bekran|\bimle[cç]|\bfare|görünür|\bscreen|\bcursor|\bmouse|pantalla|ratón|écran|souris|bildschirm|\bmaus|\btela\b", re.I)  # kullanıcı işin gözünün önünde yapılmasını istedi
_ISO = "%Y-%m-%dT%H:%M:%S"
# Kullanıcı gerçekten zamandan söz etmiş mi? Ekrandaki bir yazı iş zamanlatamasın diye bakılır
HINT = re.compile(r"\d|\b(?:her|yarın|bugün|haftaya|akşam|sabah|öğle|gece|gün|hafta|ay|saat|dakika|zaman|rutin|düzenli|sonra|bir|iki|üç|dört|beş|altı|yedi|sekiz|dokuz|on\b|pazar|salı|çarşamba|perşembe|cuma|hatırlat|"
                  r"every|daily|tomorrow|today|tonight|morning|evening|noon|night|week|month|hour|minute|schedule|remind|later|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
                  r"cada|mañana|hoy|tarde|noche|día|semana|mes|hora|minuto|recuérda|recorda|lunes|martes|miércoles|jueves|viernes|sábado|domingo|"
                  r"chaque|tous|demain|aujourd|matin|soir|midi|jour|semaine|mois|heure|minute|rappel|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|"
                  r"jede|täglich|morgen|heute|abend|mittag|nacht|tag|woche|monat|stunde|uhr|erinner|montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag|"
                  r"todo|amanhã|hoje|manhã|noite|dia|mês|lembr|segunda|terça|quarta|quinta|sexta)", re.I)


def _path() -> Path:
    return Path(os.environ["APPDATA"]) / "Dexstant" / "zamanli.json"


def _read() -> list[dict]:
    try:
        found = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [j for j in found if isinstance(j, dict) and {"id", "goal", "kind", "next"} <= set(j)] if isinstance(found, list) else []


def _iso(when) -> str | None:
    return when.strftime(_ISO) if when else None


def _when(text) -> datetime.datetime | None:
    try:
        return datetime.datetime.strptime(str(text), _ISO)
    except ValueError:
        return None


def jobs() -> list[dict]:
    """Sıradaki en önde; yapılmış ve kapatılmış olanlar sonda."""
    with _lock:
        return sorted(_read(), key=lambda j: (not (j.get("on") and j["next"]), j["next"] or "", j.get("last") or ""))


def next_time(job: dict, after: datetime.datetime) -> datetime.datetime | None:
    """after'dan sonraki ilk zaman; geçici işin zamanı geçtiyse None."""
    if job["kind"] == "every":
        return after + datetime.timedelta(minutes=job["minutes"])
    clock = datetime.time.fromisoformat(job["time"])
    if job["kind"] == "once":
        when = datetime.datetime.combine(datetime.date.fromisoformat(job["date"]), clock)
        return when if when > after else None
    for ahead in range(63):
        day = after.date() + datetime.timedelta(days=ahead)
        fits = (job["kind"] == "daily" or job["kind"] == "weekly" and day.isoweekday() in job["days"]
                or job["kind"] == "monthly" and day.day == min(job["day"], calendar.monthrange(day.year, day.month)[1]))  # 31'i olmayan ayda son gün
        if fits and (when := datetime.datetime.combine(day, clock)) > after:
            return when
    return None


def _clean(raw: dict) -> dict | str:
    """Sayfadan ya da modelden gelen iş; olmuyorsa nedeni: empty, time, days."""
    goal = "\n".join(" ".join(x.split()) for x in str(raw.get("goal") or "").splitlines() if x.strip())[:saved.LONGEST["goal"]]
    if not goal:
        return "empty"
    kind = raw.get("kind")
    if kind not in KINDS:
        return "time"
    job = {"goal": goal, "kind": kind, "screen": raw.get("screen") is True}
    try:
        if kind == "every":
            job["minutes"] = int(raw["minutes"])
            if not 5 <= job["minutes"] <= 7 * 24 * 60:
                return "time"
            return job
        job["time"] = datetime.time.fromisoformat(str(raw["time"]).zfill(5)).strftime("%H:%M")
        if kind == "once":
            job["date"] = datetime.date.fromisoformat(str(raw["date"])).isoformat()
        if kind == "weekly":
            job["days"] = sorted({int(d) for d in raw.get("days") or [] if 1 <= int(d) <= 7})
            if not job["days"]:
                return "days"
        if kind == "monthly":
            job["day"] = int(raw["day"])
            if not 1 <= job["day"] <= 31:
                return "time"
    except (KeyError, TypeError, ValueError):
        return "time"
    return job


def save(raw: dict, now=None) -> tuple[str, dict | None]:
    """Yeni iş ekler ya da id'si verileni değiştirir. (sorun, iş); sorun boşsa kaydedilmiştir. past: zamanı geçmiş, gone: silinmiş."""
    now = now or datetime.datetime.now()
    job = _clean(raw)
    if isinstance(job, str):
        return job, None
    when = next_time(job, now)
    if not when:
        return "past", None
    with _lock:
        found = _read()
        old = next((j for j in found if j["id"] == raw.get("id")), None)
        if raw.get("id") and not old:
            return "gone", None
        if job["kind"] == "once":
            old = old and {"id": old["id"]}  # yeni zaman verildi, eski sonuç silinir
        job |= {"id": old["id"] if old else uuid.uuid4().hex[:8], "on": True, "next": _iso(when), "last": old.get("last") if old else None, "ok": old.get("ok") if old else None, "result": old.get("result", "") if old else ""}
        saved._write([job if j is old else j for j in found] if old else [*found, job], _path())
    return "", job


def _change(job_id, change) -> dict | None:
    with _lock:
        found = _read()
        job = next((j for j in found if j["id"] == job_id), None)
        if job:
            change(job)
            saved._write(found, _path())
        return job


def delete(job_id):
    with _lock:
        saved._write([j for j in _read() if j["id"] != job_id], _path())


def switch(job_id, on: bool, now=None) -> str:
    """Rutini durdurur ya da sürdürür. Zamanı geçmiş geçici iş açılamaz: past."""
    now, problem = now or datetime.datetime.now(), []

    def change(job):
        when = next_time(job, now) if on else None
        if on and not when:
            problem.append("past")
        job["on"], job["next"] = bool(when), _iso(when)
    return (problem[0] if problem else "") if _change(job_id, change) else "gone"


def due(now=None) -> list[dict]:
    now = now or datetime.datetime.now()
    return [j for j in jobs() if j.get("on") and (when := _when(j["next"])) and when <= now]


def wait(now=None) -> float:
    """Sıradaki işe kaç saniye var; bilgisayar uyuyup uyanabildiği için en çok 20."""
    now = now or datetime.datetime.now()
    left = [(when - now).total_seconds() for j in jobs() if j.get("on") and (when := _when(j["next"]))]
    return max(0.5, min([20.0, *left]))


def late(job, now=None) -> bool:
    return job["kind"] != "every" and (now or datetime.datetime.now()) - _when(job["next"]) > LATE


def started(job_id, now=None):
    """Sıradaki zamanı iş başlamadan yazılır: yarıda kapanan uygulama aynı işi yeniden başlatmaz."""
    now = now or datetime.datetime.now()

    def change(job):
        when = None if job["kind"] == "once" else next_time(job, now)
        job["on"], job["next"], job["last"], job["ok"], job["result"] = bool(when), _iso(when), _iso(now), None, ""
    return _change(job_id, change)


def finished(job_id, ok: bool, result: str):
    """Yapılan geçici iş listeden kalkar; yapılamayan, yeniden zamanlanabilsin diye kalır."""
    job = _change(job_id, lambda job: job.update(ok=ok, result=str(result or "")[:500]))
    if job and ok and job["kind"] == "once" and not job["on"]:
        delete(job_id)


def tidy(now=None):
    """Açılışta: yapılmış ve bir haftadan eski geçici işleri kaldırır, uygulama kapanınca yarıda kalanı yapılamadı sayar."""
    now = now or datetime.datetime.now()
    with _lock:
        found = _read()
        over = [j for j in found if j["kind"] == "once" and not j.get("on")]
        for j in over:
            j["ok"] = bool(j.get("ok"))
        kept = [j for j in found if j not in over or not j["ok"] and not ((when := _when(j.get("last"))) and now - when > KEPT)]
        if over:
            saved._write(kept, _path())


def from_model(when: str, goal: str) -> dict:
    """Modelin yazdığı zaman: "once 2026-12-27 09:00", "daily 09:00", "weekly 1,3 09:00", "monthly 15 09:00", "every 30"; sonunda " screen" olabilir."""
    parts = lower_tr(when).replace("ı", "i").split()
    screen = parts[-1:] == ["screen"]
    parts = parts[:-1] if screen else parts
    kind, rest = (parts[0], parts[1:]) if parts else ("", [])
    job = {"goal": goal, "kind": kind, "screen": screen}
    if kind == "every" and rest:
        return {**job, "minutes": rest[0]}
    if rest:
        job["time"] = rest[-1]
    if len(rest) == 2:
        job |= {"once": {"date": rest[0]}, "weekly": {"days": [d for d in rest[0].split(",") if d.isdigit()]}, "monthly": {"day": rest[0]}}.get(kind, {})
    return job


def shown(job) -> str:
    when = _when(job["next"])
    return f"{when:%d.%m.%Y %H:%M}" if when else ""
