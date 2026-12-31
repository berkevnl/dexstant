"""Modelsiz, anında çalışan komutlar. Emin değilse None döner ve iş modele gider."""
import re
from dataclasses import dataclass, field

from . import dil, diller, words
from .file_commands import FileCommand, parse_file
from .textfilter import lower_tr


@dataclass(frozen=True)
class Command:
    kind: str
    arg: str = ""
    parts: tuple = ()  # many: sırayla yapılacak komutlar
    said: tuple = field(default=(), compare=False)  # many: her parçanın tek başına da çalışan sözü


SITES = {
    "youtube": "https://www.youtube.com", "google": "https://www.google.com", "gmail": "https://mail.google.com",
    **dict.fromkeys(("google takvim", "takvimim", "takvimimi", "google calendar", "google agenda", "google kalender"), "https://calendar.google.com"),
    **dict.fromkeys(("maillerim", "maillerimi", "e-postalarım", "e-postalarımı"), "https://mail.google.com"),
    **dict.fromkeys(("google drive", "drive"), "https://drive.google.com"), **dict.fromkeys(("google haritalar", "google maps", "haritalar"), "https://www.google.com/maps"),
    "github": "https://github.com", "chatgpt": "https://chatgpt.com", "claude": "https://claude.ai",
}

_POLITE = r"(?:\s+(?:lütfen|bakalım|hadi))*"
_RULES = [
    (r"(?:artık |tamam )?(?:dinlemeyi (?:bırak|durdur|kapat|kes|bitir)|(?:beni )?dinleme(?: artık)?)|dur", "sleep", ""),
    (r"(?:iptal(?: et)?|boş ?ver|vazgeç(?:tim)?|yok bir şey)", "cancel", ""),
    (r"saat kaç(?: oldu)?", "time", ""),
    (r"(?:bugün )?(?:günlerden ne|ayın kaçı|tarih ne)(?: bugün)?", "date", ""),
    (r"sesi (?:tamamen )?kapat|sessize al", "volume", "mute"),
    (r"sesi (?:biraz )?(?:aç|yükselt|artır|arttır)", "volume", "+10"),
    (r"sesi (?:biraz )?(?:kıs|kız|azalt|düşür)", "volume", "-10"),
    (r"(?:müziği|şarkıyı|videoyu) (?:durdur|duraklat|devam ettir|başlat|oynat)|duraklat|devam et", "media", "playpause"),
    (r"sonraki(?: şarkı(?:ya)?| parça(?:ya)?)(?: geç)?|şarkıyı (?:geç|değiştir)", "media", "next"),
    (r"önceki(?: şarkı(?:ya)?| parça(?:ya)?)(?: geç| dön)?", "media", "prev"),
    (r"(?:sayfayı )?aşağı(?:ya)? (?:kaydır|in)", "scroll", "down"),
    (r"(?:sayfayı )?yukarı(?:ya)? (?:kaydır|çık)", "scroll", "up"),
    (r"(?:bu )?pencereyi kapat|bunu kapat", "close_window", ""),
    (r"(?:ekranı|ekrandakileri|(?:ekrandaki )?(?:çizim|yazı|işaret)(?:i|yı|leri|ları|lerini|larını)|çizdi(?:ğini|klerini)|yazdı(?:ğını|klarını)|işaretlediklerini)(?: geri)? (?:temizle|sil|kaldır)", "erase", ""),
    (r"ekran görüntüsü al", "shot", ""),
    (r"(?:bilgisayarı|ekranı) kilitle", "lock", ""),
    (r"masaüstünü (?:göster|aç)|masaüstüne (?:dön|git)", "desktop", ""),
]


_RULES_EN = [
    (r"stop(?: listening)?|(?:ok |okay )?that's all", "sleep", ""),
    (r"cancel(?: that| it)?|never ?mind|forget it", "cancel", ""),
    (r"what time is it|what's the time", "time", ""),
    (r"what(?:'s| is) (?:the|today's) date(?: today)?|what day is it(?: today)?", "date", ""),
    (r"mute(?: the (?:sound|volume))?|turn off the sound", "volume", "mute"),
    (r"(?:turn (?:the |it )?(?:volume |sound )?up|(?:turn up|raise|increase) the (?:volume|sound)|louder|volume up)(?: a (?:bit|little))?", "volume", "+10"),
    (r"(?:turn (?:the |it )?(?:volume |sound )?down|(?:turn down|lower|decrease) the (?:volume|sound)|quieter|volume down)(?: a (?:bit|little))?", "volume", "-10"),
    (r"(?:pause|resume|play)(?: the (?:music|song|video))?", "media", "playpause"),
    (r"(?:next|skip)(?: the| this)?(?: song| track)?", "media", "next"),
    (r"previous(?: song| track)?", "media", "prev"),
    (r"scroll down", "scroll", "down"), (r"scroll up", "scroll", "up"),
    (r"close (?:this|the)(?: window)?", "close_window", ""),
    (r"(?:clear|erase|remove|delete) (?:the |your |all )*(?:drawings?|marks?|screen)", "erase", ""),
    (r"take a screenshot", "shot", ""), (r"lock (?:the |my )?(?:computer|screen|pc)", "lock", ""),
    (r"(?:show|go to) (?:the |my )?desktop", "desktop", ""),
]


_HAVE = r"(?:(?:y?[ae]bil[ıi]r|[aeıiuü]?r) ?m[ıi]s[ıi]n|(?:y?[ae]bil[ıi]r|[aeıiuü]?r) ?m[uü]s[uü]n|s[ae]n[ae]|[ıiuü]ver(?:ir m[ıi]s[ıi]n)?|m[ae]n[ıi] isti?yorum)"
_VERBS = "aç|kapat|bırak|başlat|çalıştır|durdur|göster|kaydır|kıs|ara|arat|küçült|büyüt|geç|geçir|yap|getir|al|yenile|kopyala|yapıştır|seç|dön|bas|yasla|kilitle|artır|arttır|azalt|yükselt|düşür|çık|boşalt|temizle|yazdır|gir|ekle|indir|yakınlaştır|uzaklaştır"


def _quick(s: str, raw: str, language: str) -> Command | None:
    """words.RULES'taki sözler. s: küçük harfli, nezaket sözleri atılmış."""
    if answer := words.calc(raw):
        return Command("calc", answer)
    if (m := re.fullmatch(words.PRESS[language], s)) and (combo := words.keys(m[1])):
        return Command("keys", combo)
    dotted = re.sub(r" (?:nokta|dot|punto|point|punkt|ponto) (?=\w)", ".", s).replace("ı", "i") if language != "tr" else re.sub(r" nokta (?=\w)", ".", re.sub(r"^(\S+)", lambda w: w[1].replace("ı", "i"), s))
    for pattern, kind, arg in sorted(words.RULES[language], key=lambda r: r[2].endswith("name")):  # adı serbest olanlar en son
        m = re.fullmatch(pattern, dotted if kind == "url" else s)
        if not m:
            continue
        g = m.groupdict()
        pick = lambda key: (g.get(key) or g.get(key + "2") or "").strip()
        if arg.endswith("{}"):
            return Command(kind, arg.format(min(100, int(m[1]))))
        if kind == "url":
            return Command("site", "https://" + m["url"].replace("ı", "i"))
        if kind in ("find", "maps"):
            return Command("maps" if kind == "maps" else "youtube" if pick("site") == "youtube" else "search", pick("q"))
        if arg == "topic":
            page = words.topic(pick("topic"))
            if page is None:
                continue
            return Command(kind, page)
        if arg.endswith("name"):
            name = re.sub(r"'\w{1,4}$", "", pick("name"))
            if kind == "web":
                if name in SITES:
                    return Command("site", SITES[name])
                if not words.site(name):
                    continue
                return Command("open", name)
            if not name or len(name.split()) > 3 or words.POINTS.fullmatch(name) or re.search(rf"\b(?:{words.AND[language]})\b", name):
                continue
            return Command(kind, arg.replace("name", name))
        return Command(kind, arg)
    return None


# Birlikte istenebilen işler: hiçbiri öncekinin açtığı pencereyi beklemez
_TOGETHER = {"open", "site", "search", "youtube", "maps", "volume", "brightness", "settings", "run", "close_app", "close_every", "hotkey", "desktop", "media", "shot", "lock", "time", "date", "battery", "calc"}


def _many(raw: str, language: str) -> Command | None:
    """"Chrome ve Spotify'ı aç", "müziği durdur ve ekranı kilitle". Bütün parçalar kesin değilse None: işin tamamı modele gider."""
    pieces = [p.strip() for p in re.split(rf"\s+(?:{words.AND[language]})\s+|\s*,\s*(?:(?:{words.AND[language]})\s+)?", raw, flags=re.I) if p]
    if not 2 <= len(pieces) <= 5 or not all(pieces):
        return None
    if language == "tr":
        verb = re.search(rf"\b(aç|kapat|başlat|çalıştır|küçült|büyüt)(?:{_HAVE})?$", lower_tr(pieces[-1]))
        shared = lambda p: f"{p} {verb[1]}" if verb and not re.search(rf"\b(?:{_VERBS})$", lower_tr(p)) else ""
    else:
        first = pieces[0].split()[0]
        shared = lambda p: f"{first} {p}" if len(p.split()) == 1 else ""
    parts, said = [], []
    for piece in pieces:
        c = _one(piece, language)
        if not c and shared(piece):
            piece = shared(piece)
            c = _one(piece, language)
        if not c or not (c.kind in _TOGETHER or c.kind == "file" and (c.op.startswith("create") or c.op == "open_place")):
            return None
        parts.append(c)
        said.append(piece)
    kinds = [c.kind for c in parts]
    if "lock" in kinds[:-1] or "media" in kinds and {"open", "site", "youtube"} & set(kinds):  # yeni açılan program tuşu henüz duymaz
        return None
    return Command("many", ", ".join(c.arg for c in parts), tuple(parts), tuple(said))


def _parse_en(raw: str) -> Command | None:
    m = re.fullmatch(r"type (?:this|the following)\s*[:,]\s*(.+)", raw, re.I | re.S)
    if m:
        return Command("type", m[1])
    s = re.sub(r"\s+", " ", raw.lower().replace(",", ""))
    s = re.sub(r"^(?:please |(?:can|could|would|will) you (?:please )?)+", "", s)
    s = re.sub(r"(?: please| for me| now)+$", "", s)
    for pattern, kind, arg in _RULES_EN:
        if re.fullmatch(pattern, s):
            return Command(kind, arg)
    if c := _quick(s, raw, "en"):
        return c
    m = re.fullmatch(r"(?:set |turn )?(?:the )?(?:volume|sound) (?:to |at )?(\d{1,3}) ?(?:%|percent)?", s)
    if m:
        return Command("volume", str(min(100, int(m[1]))))
    m = re.fullmatch(r"search (google|youtube|the web)? ?for (.+)", s) or re.fullmatch(r"(google) (.+)", s)
    if m:
        return Command("youtube" if m[1] == "youtube" else "search", m[2])
    m = re.fullmatch(r"(?:close|quit)(?: the)? (.+?)(?: app| window)?", s)
    if m and len(m[1].split()) <= 3 and not re.search(r"\b(?:and|then|all|tabs?|this|that|it)\b", m[1]):
        return Command("close_app", m[1])
    m = re.fullmatch(r"(?:open|launch|start)(?: up)?(?: the)? (.+?)(?: app)?", s)
    if m and len(m[1].split()) <= 3 and not re.search(r"\b(?:and|then|on|in|from|my|with|a|new)\b", m[1]):
        return Command("site", SITES[m[1]]) if m[1] in SITES else Command("open", m[1])
    return None


def parse_other(raw: str, said: dict, language: str) -> Command | None:
    """Türkçe ve İngilizce dışındaki diller: kalıplar diller.COMMANDS'ta. Dosya işleri modele gider."""
    if m := re.fullmatch(said["type"], raw, re.I | re.S):
        return Command("type", m[1])
    s = re.sub(said["polite"], "", re.sub(r"\s+", " ", raw.lower().replace(",", "")))
    for pattern, kind, arg in said["rules"]:
        if re.fullmatch(pattern, s):
            return Command(kind, arg)
    if c := _quick(s, raw, language):
        return c
    if m := re.fullmatch(said["volume"], s):
        return Command("volume", str(min(100, int(next(filter(None, m.groups()))))))
    for pattern in said["search"]:
        if m := re.fullmatch(pattern, s):
            return Command("youtube" if m["site"] == "youtube" else "search", m["q"])
    for kind, patterns in (("close_app", said["close"]), ("open", said["open"])):
        for pattern in patterns:
            if (m := re.fullmatch(pattern, s)) and len(m["name"].split()) <= 3 and not re.search(rf"\b(?:{said['unsure']})\b|\.\w{{2,5}}$", m["name"]):
                return Command("site", SITES[m["name"]]) if kind == "open" and m["name"] in SITES else Command(kind, m["name"])
    return None


def parse(text: str) -> Command | FileCommand | None:
    raw = text.strip().strip(".!?…¿¡ \u00a0")
    raw = re.sub(r"[’`´]", "'", raw)
    c = _one(raw, dil.current) or _many(raw, dil.current)
    if c and c.kind in ("open", "close_app", "close_every", "close_all", "window", "focus", "many", "power") and words.TIMED.search(lower_tr(raw)):
        return None  # "her gün Chrome aç", "10 dakika sonra sesi kapat": şimdi yapılmaz, model zamanlar
    return c


def _one(raw: str, language: str) -> Command | FileCommand | None:
    if language in diller.COMMANDS:
        return parse_other(raw, diller.COMMANDS[language], language)
    if language == "en":
        c = _parse_en(raw)
        return c if c and c.kind != "open" else parse_file(raw, english=True) or c

    m = re.fullmatch(r"(?:şunu|şunları) yaz\s*[:,]?\s*(.+)", raw, re.I | re.S)
    if m:
        return Command("type", m[1])

    s = re.sub(r"\s+", " ", lower_tr(raw).replace(",", "")).replace("masa üst", "masaüst")
    s = re.sub(_POLITE + "$", "", re.sub(r"^(?:(?:lütfen|hadi|şimdi|hemen|bana|bi zahmet|bir zahmet|tamam|peki) )+", "", s))
    s = re.sub(rf"\b({_VERBS})(?:{_HAVE}| ?m[ıiuü]s[ıiuü]n)$", r"\1", s)
    s = re.sub(r"\b(?:gider|gidebilir) misin$", "git", s)

    for pattern, kind, arg in _RULES:
        if re.fullmatch(pattern, s):
            return Command(kind, arg)

    m = re.fullmatch(r"sesi (?:yüzde |%)(\d{1,3})(?:'?\w{1,3})?(?: (?:yap|getir|ayarla))?", s)
    if m:
        return Command("volume", str(min(100, int(m[1]))))

    m = re.fullmatch(r"(google|internet|youtube)'?(?:da|de|ta|te) (.+?) ara", s)
    if m:
        return Command("youtube" if m[1] == "youtube" else "search", m[2])

    if (c := _quick(s, raw, "tr")) and c.kind == "own":
        return c
    if c := parse_file(raw):
        return c
    if c := _quick(s, raw, "tr"):
        return c

    m = re.fullmatch(r"(.+?)(?: (?:uygulamasını|programını|penceresini))? kapat", s) or re.fullmatch(r"(.+?)'?[dt][ae]n çık", s)
    if m and len(m[1].split()) <= 3 and not re.search(r"\b(?:ve|sonra)\b", m[1]) and not words.POINTS.fullmatch(m[1]):
        return Command("close_app", re.sub(r"'\w{1,4}$", "", m[1]))

    m = re.fullmatch(r"(.+?)(?: (?:uygulamasını|programını))? (?:aç|başlat|çalıştır)", s)
    if m and len(m[1].split()) <= 3 and not re.search(r"\b(?:ve|sonra|sonra da)\b|(?:dan|den|tan|ten|da|de)\b", m[1]) and not words.POINTS.fullmatch(m[1]):
        name = re.sub(r"'\w{1,4}$", "", m[1])
        if name in SITES:
            return Command("site", SITES[name])
        return Command("open", name)
    return None


_BACKGROUND = re.compile(r"\s*\barka ?plan(?:da|dan|a)?\b(?: olarak)?,?\s*")


def wants_background(text: str) -> tuple[bool, str]:
    """"Arka planda" denmiş mi? Denmişse o söz çıkarılmış komutu da verir."""
    if dil.current != "tr":
        m = re.search(rf",?\s*\b(?:{diller.COMMANDS[dil.current]['background'] if dil.current in diller.COMMANDS else 'in the background'})\b,?\s*", text, re.I)
        return (True, (text[:m.start()] + " " + text[m.end():]).strip()) if m else (False, text)
    low = lower_tr(text)
    m = _BACKGROUND.search(low)
    if not m or len(low) != len(text) or re.search(r"arka ?planı|arka ?planda (?:ne|kaç|hangi|çalışan|açık)\b", low):
        return False, text
    return True, (text[:m.start()] + " " + text[m.end():]).strip()
