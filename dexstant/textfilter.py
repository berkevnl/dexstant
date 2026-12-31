"""Whisper'ın gürültüden uydurduğu metinleri eler."""
import re
from difflib import SequenceMatcher

# Whisper'ın sessizlikte sık ürettiği altyazı kalıpları
_JUNK = re.compile(
    r"altyaz[ıi]|abone ol|izledi[ğg]iniz için|bir sonraki video|thanks? (?:you )?for watching|subscribe to|beğenmeyi unutma|subtítulos (?:realizados|por)|gracias por ver|sous-?titr\w+ (?:réalis|fait|par|st)|merci d.?avoir regardé|untertitel (?:im auftrag|von|der)|danke? (?:fürs|für das) zuschauen|legendas (?:pela|por)|obrigad[oa] por assistir|amaraorg|^teşekkür(ler| ederim)$|^(?:you|thank you(?: very much| so much)?|bye(?: bye)?|gracias|merci|(?:vielen )?dank|danke|obrigad[oa]|tchau)$|^(hı+|ıh+|e+|ı+|hm+|ah|oh)$"
)


def lower_tr(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def plain(text: str) -> str:
    """Biçim işaretleri olmadan: üstteki gösterge ve bildirim tek düz yazı gösterir."""
    text = re.sub(r"^\s*(?:#{1,6}\s+|```.*$)", "", text, flags=re.M)
    text = re.sub(r"^\s*[-*+]\s+", "• ", text, flags=re.M)
    text = re.sub(r"\[([^\]\n]+)\]\(https?:[^\s)]+\)", r"\1", text)
    text = re.sub(r"(\*\*|__)(?=\S)([^\n]*?\S)\1", r"\2", text)
    text = re.sub(r"(?<![\w*])\*(?=[^\s*])([^*\n]*[^\s*])\*(?![\w*])|(?<![\w_])_(?=[^\s_])([^_\n]*[^\s_])_(?![\w_])", lambda m: m[1] or m[2], text)
    return re.sub(r"`([^`\n]+)`", r"\1", text).strip()


def sound(text: str) -> str:
    """Kulağa benzer gelen harfler birleşir: "Sputifli" ile "Spotify" neredeyse aynı olur."""
    t = re.sub(r"[^\w]", "", lower_tr(text))
    t = re.sub(r"ph", "f", re.sub(r"sh|ş", "s", re.sub(r"ch|ç|j", "c", t))).translate(str.maketrans("oöüwqkyığ", "uuuvccii ".replace(" ", "g")))
    return re.sub(r"(.)\1+", r"\1", t)


def likelier(plain: str, hinted: str) -> str:
    """İpucu listesiyle yapılan çeviri, yalnızca listesiz çeviriyle kulağa benziyorsa kullanılır. Liste tek başına gürültüden "sesi kıs" uydurabiliyor."""
    a, b = sound(plain), sound(hinted)
    return hinted if a and b and len(b) <= 2 * len(a) + 4 and SequenceMatcher(None, a, b).ratio() >= 0.6 else plain


def accept(text: str, no_speech: float, logprob: float) -> str | None:
    text = text.strip()
    bare = re.sub(r"[^\w\s]", "", lower_tr(text)).strip()
    if len(bare) < 2 or no_speech > 0.6 or logprob < -1.0 or _JUNK.search(bare):
        return None
    return text


wake_phrase = ""  # kullanıcının açılışta ya da ayarlarda yazdığı seslenme sözü; boşken seslenerek açılmaz
_CALL = r"hey|hei|ey|hay|hé|eh|ei|hej|oye"


def _key(text: str) -> str:
    return sound(re.sub(r"th\b", "t", lower_tr(text)).replace("x", "ks"))


def _name(phrase: str) -> tuple[bool, str]:
    """Söz "hey" ile mi başlıyor ve geriye kalan ad."""
    m = re.match(rf"(?:{_CALL})\b\W*", lower_tr(phrase.strip()))
    return bool(m), phrase.strip()[m.end():] if m else phrase.strip()


def wake_problem(phrase: str) -> str:
    """Seslenme sözü olamayacaksa nedeni: "bad" harf dışı ya da çok uzun, "short" günlük konuşmada kendiliğinden açılacak kadar kısa."""
    call, name = _name(phrase)
    if not re.fullmatch(r"[^\W\d_]+(?:[ '’-]+[^\W\d_]+){0,3}", phrase.strip()) or len(phrase.strip()) > 30:
        return "bad"
    return "short" if len(_key(name)) < (3 if call else 5) else ""


def set_wake(phrase: str | None):
    global wake_phrase
    wake_phrase = phrase.strip() if phrase and not wake_problem(phrase) else ""


def after_wake(text: str) -> str | None:
    """Söz seslenme sözüyle başlıyorsa gerisini (yalnızca o söylendiyse boş metin), başlamıyorsa None döndürür."""
    if not wake_phrase:
        return None
    call, name = _name(wake_phrase)
    want, best, end = _key(name), 0.0, 0
    hey = re.match(rf"\W*(?:{_CALL})(?:\b\W*{'|' if call else ''})", lower_tr(text))  # "Heydex" gibi bitişik de yazılabiliyor
    if call and not hey:
        return None
    start = hey.end() if hey else 0
    for i, word in enumerate(re.finditer(r"[\w'’]+", text[start:])):
        if i > len(name.split()):
            break
        said = _key(text[start:start + word.end()])
        if i == len(name.split()) and (said[:2] != want[:2] or len(said) > len(want) + 1):  # ad ikiye bölünmüş yazılabilir, ama başka söz sayılmaz
            break
        ratio = SequenceMatcher(None, want, said).ratio()
        if ratio > best:
            best, end = ratio, start + word.end()
    return re.sub(r"^\W+", "", text[end:]).strip() if best >= (0.8 if len(want) > 5 else 1) else None  # kısa adda bir harf başka söz demektir: Stan, stand
