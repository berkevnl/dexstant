"""Kayıtlı işler: kullanıcının bir sözle yeniden yaptırdığı işler. Yalnızca bu bilgisayarda, ayarların yanında durur."""
import json
import os
import re
import threading
import unicodedata
import uuid
from difflib import SequenceMatcher
from pathlib import Path

from . import dil, store
from .commands import parse, wants_background
from .textfilter import lower_tr

_lock = threading.RLock()
LONGEST = {"phrase": 120, "goal": 1000, "step": 200}

# "Bunu kayıtlı işlerime ekle" ve benzerleri: söz sırası ve ekler serbesttir, ama kayıt isteğine ait olmayan kelime kalmamalıdır.
# Kelimeler _fold edilmiş biçimdedir (küçük harf, işaretsiz). mark: addan sonra (tr) ya da önce gelen söz.
_WORDS = {
    "tr": {"this": r"bu|bunu|bunlari|sunu|su|son|az|once|onceki|demin|deminki|yaptigin\w*|yaptigimiz\w*", "kept": r"kayitli\w*|kaydedilen\w*|kaydedilmis\w*|kayitlar\w*", "job": r"is|isi|isim|isimi|isime|isler\w*|gorev\w*|komut(?!an)\w*|islem\w*|yaptigin\w*|yaptigimiz\w*",
           "save": r"ekle(?:r|yin|yiver|sene|yelim|yebilir|meni|menizi)?|kaydet(?:in|sene|elim|meni|menizi)?|kayded(?:er|in|iver|elim|ebilir)|koy|koyar|at|atar|sakla|saklar|gecir|gecirir|et|eder|edin|ediver",
           "fill": r"da|de|benim|lutfen|hemen|simdi|sen|bana|bir|mi|misin|misiniz|istiyorum|isterim|olur|tamam|hadi|peki|simdiki|tum|listesine|listeme|listesi|listemin|listeye|arasina|icine|icerisine|sekmesine|kategorisine|ayarlar|ayarlardaki|uygulamadaki|dexstant.*|kayit|dahil|olan|kismina|bolumune|yerine|olarak",
           "mark": r"adiyla|ismiyle|adinda|isminde|adli|olarak|diye", "and": "ve|sonra|ardindan"},
    "en": {"this": "this|that|it|last|what|you|just|did", "kept": "saved|stored", "job": "jobs?|tasks?|commands?|routines?", "save": "add|save|put|store|keep",
           "fill": "to|in|into|as|my|the|a|among|with|list|please|can|could|would|you|ok|okay|now|i|want|also|for|me", "mark": "as|called|named", "and": "and|then"},
    "es": {"this": "(?:anade|agrega|guarda|pon)l[oa]|esto|eso|esta|este|lo|ultima|ultimo", "kept": "guardad[ao]s?", "job": "tareas?|trabajos?|ordenes|orden", "save": "anade(?:lo|la)?|agrega(?:lo|la)?|guarda(?:lo|la)?|pon(?:lo|la)?|anadir|agregar|guardar",
           "fill": "a|en|mis|mi|las|la|los|el|lista|de|por|favor|puedes|podrias|ahora|tambien|entre", "mark": "como|llamada", "and": "y|luego"},
    "fr": {"this": "ca|ceci|cela|cette|ce|le|la|derniere", "kept": "enregistrees?|enregistres?|sauvegardees?", "job": "taches?|travaux|commandes?", "save": "ajoute[rz]?|enregistre[rz]?|mets|mettez|sauvegarde[rz]?",
           "fill": "a|dans|mes|ma|les|la|aux|parmi|liste|des|s'il|s’il|te|vous|plait|peux|tu|pouvez|maintenant|aussi|sous|le|nom|de", "mark": "comme|nom", "and": "et|puis"},
    "de": {"this": "das|dies|diese|dieses|es|letzte", "kept": r"gespeichert\w*", "job": "aufgaben?|jobs?|befehle?n?", "save": "fuge?|speichere?|speichern|nimm|hinzufugen|setze?|pack",
           "fill": "zu|in|unter|bei|auf|meinen|meine|meiner|den|die|der|liste|hinzu|bitte|kannst|konntest|du|jetzt|auch|mal", "mark": "als|namens", "and": "und|dann"},
    "pt": {"this": "isso|isto|o|esta|essa|este|esse|ultima", "kept": "salv[ao]s?|guardad[ao]s?", "job": "tarefas?|trabalhos?|comandos?", "save": "adicion[ea]r?|salv[ea]r?|guard[ea]r?|coloqu?[ea]|bot[ae]|ponha",
           "fill": "a|as|nas|na|em|minhas|minha|lista|de|por|favor|pode|poderia|agora|tambem|entre", "mark": "como|chamada", "and": "e|depois"},
}
_RUN = {"tr": r"(?: işini| işimi)? (?:yap|başlat|çalıştır)$", "en": r"^(?:run|start|do) (?:my )?", "es": r"^(?:ejecuta|inicia|haz) ", "fr": r"^(?:lance|exécute|fais) ",
        "de": r"^(?:starte|mach) ", "pt": r"^(?:execut[ea]|inici[ea]|faça) "}


def _path() -> Path:
    return Path(os.environ["APPDATA"]) / "Dexstant" / "isler.json"


def jobs() -> list[dict]:
    """[{id, phrase, goal, steps}], eklenme sırasıyla."""
    with _lock:
        try:
            found = json.loads(_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [j for j in found if isinstance(j, dict) and {"id", "phrase", "goal", "steps"} <= set(j)] if isinstance(found, list) else []


def _write(found: list, path=None):
    path = path or _path()
    if path.exists():
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except ValueError:  # okunamayan listenin üstüne yazılmaz
            path.replace(path.with_suffix(".bozuk"))
    store.write(path, json.dumps(found, ensure_ascii=False, indent=1))


def _key(text: str) -> str:
    """Büyük harf, noktalama ve ı/i gibi yazım farkları önemsizdir; başka hiçbir fark değildir: "Ayşe'ye yaz" ile "Ali'ye yaz" karışmamalı."""
    return re.sub(r"\W+", "", lower_tr(text)).translate(str.maketrans("ıîâûşçğ", "iiauscg"))


def _clean(phrase, goal, steps) -> tuple[str, str, list[str]]:
    lines = lambda t: [" ".join(x.split()) for x in str(t or "").splitlines() if x.strip()]
    return (" ".join(str(phrase or "").split()).strip(" .!?,;:\"“”")[:LONGEST["phrase"]], "\n".join(lines(goal))[:LONGEST["goal"]],
            [s[:LONGEST["step"]] for s in (lines(steps) if isinstance(steps, str) else lines("\n".join(map(str, steps or []))))][:40])


def _problem(phrase, goal, found, own=None) -> str:
    if not _key(phrase) or not goal:
        return "empty"
    c = parse(phrase)
    if c and c.kind in ("sleep", "cancel") or wants(phrase):
        return "command"
    return "taken" if any(_key(j["phrase"]) == _key(phrase) and j["id"] != own for j in found) else ""


def add(phrase, goal, steps=()) -> str:
    """Listeye ekler; aynı söz ve aynı iş zaten varsa adımlarını yeniler. Olmuyorsa nedenini döndürür: empty, command, taken."""
    phrase, goal, steps = _clean(phrase, goal, steps)
    with _lock:
        found = jobs()
        same = next((j for j in found if _key(j["phrase"]) == _key(phrase) and _key(j["goal"]) == _key(goal)), None)
        problem = _problem(phrase, goal, found, same and same["id"])
        if not problem:
            if same:
                same["steps"] = steps
            else:
                found.append({"id": uuid.uuid4().hex[:8], "phrase": phrase, "goal": goal, "steps": steps})
            _write(found)
        return problem


def update(job_id, phrase, goal, steps) -> str:
    phrase, goal, steps = _clean(phrase, goal, steps)
    with _lock:
        found = jobs()
        job = next((j for j in found if j["id"] == job_id), None)
        problem = _problem(phrase, goal, found, job_id) if job else "gone"
        if not problem:
            job.update(phrase=phrase, goal=goal, steps=steps)
            _write(found)
        return problem


def delete(job_id):
    with _lock:
        _write([j for j in jobs() if j["id"] != job_id])


def find(text: str) -> dict | None:
    """Söz kayıtlı bir işin komutu mu? "Sabah düzeni" de "sabah düzenini çalıştır" gibi "sabah düzeni çalıştır" da olur."""
    said = lower_tr(text.strip().strip(".!?…¿¡ "))
    keys = {_key(said), _key(re.sub(_RUN[dil.current], "", said))} - {""}
    return next((j for j in jobs() if _key(j["phrase"]) in keys), None)


def _fold(word: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", lower_tr(word)) if not unicodedata.combining(c)).replace("ı", "i")


def _kinds(word: str, words: dict) -> set:
    """Kelimenin kayıt isteğindeki görevleri; ait değilse boş."""
    found = {k for k in ("this", "kept", "job", "save", "fill") if re.fullmatch(words[k], word)}
    if not found and words is _WORDS["tr"] and len(word) >= 6:  # yanlış duyulan "kayıtlı işlerime"
        found = {k for k, right in (("kept", "kayitli"), ("job", "islerime")) if SequenceMatcher(None, word, right).ratio() >= 0.8}
    return found


def _request(tokens: list, words: dict, text: str) -> str | None:
    """Sözün sonu bir kayıt isteğiyse ondan önce söylenen iş (yoksa boş), değilse None."""
    at, seen = len(tokens), set()
    while at and (kinds := _kinds(tokens[at - 1][0], words)):
        seen |= kinds
        at -= 1
    if "save" not in seen or not ("kept" in seen and "job" in seen or "this" in seen and seen & {"kept", "job"}):
        return None
    if words is not _WORDS["tr"] and "job" not in seen:  # "saved" ile "save" aynı kökten: iş sözü şart
        return None
    if not at:
        return ""
    end = tokens[at - 1][2]
    joined = re.fullmatch(words["and"], tokens[at - 1][0])
    if at < len(tokens) and not joined and not re.search(r"[,.;!?]", text[end:tokens[at][1]]) and "this" not in _kinds(tokens[at][0], words):
        return None  # "süt almayı işlerime ekle" kayıt isteği değildir
    return text[:tokens[at - 1][1] if joined else end].strip(" ,.;")


def wants(text: str) -> tuple[str, str] | None:
    """"Bunu kayıtlı işlerime ekle" ya da benzeri denmişse (önce yapılacak iş, verilen ad); ikisi de boş olabilir."""
    text = text.strip().strip(".!?…¿¡ ")
    words = _WORDS[dil.current]
    name = ""
    if dil.current == "tr" and (m := re.search(r"[\s,.;]+(?:adı|ismi)(?: da)?\s+(.+?)\s+olsun$", text, re.I)):  # "..., adı sabah düzeni olsun"
        text, name = text[:m.start()], m[1]
    tokens = [(_fold(m[0]), *m.span()) for m in re.finditer(r"\w+(?:['’]\w+)*", text)]
    clean = lambda t: t.strip(" ,.\"“”'")
    for i in [i for i, t in enumerate(tokens) if re.fullmatch(words["mark"], t[0])][::-1]:
        if name:
            break
        if dil.current == "tr":  # ad, işaretten önceki "bunu" ya da "işlerime" sözünden sonra başlar
            k = i
            while k and not (kinds := _kinds(tokens[k - 1][0], words)) & {"this", "kept", "save"} and not ("job" in kinds and tokens[k - 1][0] not in ("is", "gorev", "komut")):
                k -= 1
            rest = tokens[:k] + tokens[i + 1:]
        else:
            last = len(tokens)
            while dil.current == "de" and last > i + 1 and tokens[last - 1][0] in ("hinzu", "auf"):
                last -= 1
            k, rest = i + 1, tokens[:i]
            if k >= last:
                continue
            first = _request(rest, words, text)
            named = clean(text[tokens[k][1]:tokens[last - 1][2]])
            if first is not None and all(_kinds(t[0], words) for t in tokens[k:last]) and any("job" in _kinds(t[0], words) for t in tokens[k:last]):
                continue  # "save this as a saved job": ad değil
            if first is not None:
                return first, named
            continue
        if k == i:
            continue
        first = _request(rest, words, text)
        if first is not None and tokens[k][1] >= len(first):
            named = clean(text[tokens[k][1]:tokens[i - 1][2]])
            return first, "" if _fold(named) in ("is", "gorev", "komut", "bir is") else named
    first = _request(tokens, words, text)
    return None if first is None else (first, clean(name))


def alike(text: str, other: str) -> bool:
    """text'in sözcüklerinin çoğu other'da geçiyor mu? Ekler farklı olabilir: "haberleri" ile "haberler"."""
    stems = lambda t: [w[:4] for w in re.findall(r"\w{3,}", _fold(t))]
    mine, there = stems(text), set(stems(other))
    return bool(mine) and sum(w in there for w in mine) >= 0.8 * len(mine)


def ready(job: dict) -> bool:
    """Adımların hepsi hazır komut mu? Öyleyse modele "daha önce yapılan yol" diye gösterilmez."""
    return bool(job["steps"]) and all(parse(x) for x in job["steps"])


def instant(job: dict) -> list[str]:
    """Bütün satırları modelsiz yapılabilen iş için o satırlar. Pencere bekleyen (yazma, kaydırma) satır varsa boş: onu model yürütür."""
    lines = job["steps"] or job["goal"].splitlines()
    return lines if all((c := parse(x)) and c.kind not in ("type", "scroll", "close_window", "sleep", "cancel", "keys", "tab", "window", "focus", "own") and not wants_background(x)[0] for x in lines) else []


def guide(job: dict) -> str:
    """Kayıtlı adımların modele anlatılışı."""
    return "" if not job["steps"] else "Bu, kullanıcının kayıtlı işi. Kayıtlı adımları aşağıda; ekran uyuyorsa aynı yolu izle, uymuyorsa hedefe başka yoldan ulaş:\n" + "\n".join(
        f"{i}. {s}" for i, s in enumerate(job["steps"], 1)) + "\n\n"
