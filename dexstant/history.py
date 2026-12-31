"""İş geçmişi: Dexstant ne zaman ne yaptı, sonucu neydi. Yalnızca bu bilgisayarda durur."""
import datetime
import json
import os
import uuid
from pathlib import Path

from . import saved

MOST, KEPT = 300, datetime.timedelta(days=30)
_lock = saved._lock
_ISO = "%Y-%m-%dT%H:%M:%S"


def _path() -> Path:
    return Path(os.environ["APPDATA"]) / "Dexstant" / "gecmis.json"


def items() -> list[dict]:
    """En yenisi önde."""
    with _lock:
        try:
            found = json.loads(_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [j for j in found if isinstance(j, dict) and {"id", "time", "goal", "state"} <= set(j)] if isinstance(found, list) else []


def add(goal: str, state: str, reply="", steps=(), kind="", model="", background=False, now=None):
    """state: ok, fail, stopped. kind: "" (yazıldı ya da söylendi), timed, remind.

    Zamanlanmış bir iş her yapılışında yeni satır açmaz: son sonucu kalır, count kaç kez yapıldığını sayar."""
    goal = str(goal or "").strip()[:2000]
    if not goal:
        return
    now = now or datetime.datetime.now()
    old = (now - KEPT).strftime(_ISO)
    entry = {"id": uuid.uuid4().hex[:8], "time": now.strftime(_ISO), "goal": goal, "state": state, "reply": str(reply or "")[:4000], "steps": [str(s)[:200] for s in steps][:60],
             "kind": kind, "model": model, "background": bool(background)}
    with _lock:
        rest = [j for j in items() if j["time"] > old]
        if kind:
            same = [j for j in rest if j.get("kind") == kind and j["goal"] == goal]
            entry["count"] = sum(j.get("count", int(j["state"] == "ok")) for j in same) + (state == "ok")
            rest = [j for j in rest if j not in same]
        saved._write([entry, *rest][:MOST], _path())


def get(item_id) -> dict | None:
    return next((j for j in items() if j["id"] == item_id), None)


def delete(item_id):
    with _lock:
        saved._write([j for j in items() if j["id"] != item_id], _path())


def clear():
    with _lock:
        _path().unlink(missing_ok=True)
