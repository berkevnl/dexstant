"""Dosya işlerini sözden anlar. Yalnızca kesin kalıplar: yer, uzantı ya da "dosya/klasör" sözü geçmiyorsa karışmaz, iş modele gider."""
import re
from dataclasses import dataclass

from .textfilter import lower_tr


@dataclass(frozen=True)
class FileCommand:
    op: str  # delete, open, open_place, create_file, create_folder, rename, move, copy, undo
    name: str = ""  # boşsa son dokunulan dosya
    place: str = ""
    to: str = ""  # yeni ad, hedef yer ya da hedef klasör
    what: str = ""  # file, folder
    kind = "file"
    arg = property(lambda self: f"{self.op} {self.name}".strip())


_EXT = r"\.(?:txt|md|csv|pdf|docx?|xlsx?|pptx?|jpe?g|png|gif|webp|svg|mp[34]|wav|mov|mkv|zip|rar|7z|py|js|html?|css|json|exe|lnk|psd|blend|fbx|unity)"
# "ile, sonra, bütün, en son" gibi sözler birden çok iş ya da yorum demektir
_UNSURE = re.compile(r"\b(?:ve|ile|sonra|bütün|tüm|hepsi\w*|her|içindeki\w*|son|en|eski|yeni|dünkü|bugünkü|gereksiz|boş|and|then|all|every|latest|newest|oldest|old|recent|inside|from|yesterday\w*)\b")

_TR = {"desktop": r"masa ?üstü(?:m)?", "downloads": r"indirilen(?:ler)?(?:im)?|indirme(?:ler)?(?:im)?", "documents": r"belgeler(?:im)?|dokümanlar(?:ım)?",
       "pictures": r"resimler(?:im)?|fotoğraflar(?:ım)?", "music": r"müzikler(?:im)?", "videos": r"videolar(?:ım)?"}
_EN = {"desktop": r"desktop", "downloads": r"downloads?", "documents": r"documents", "pictures": r"pictures|photos", "music": r"music", "videos": r"videos"}
_ANY_TR, _ANY_EN = "|".join(_TR.values()), "|".join(_EN.values())
_Q = r"(?:(?:y?[ae]bil[ıi]r|[aeıiuü]?r) ?m[ıi]s[ıi]n|(?:y?[ae]bil[ıi]r|[aeıiuü]?r) ?musun)?"
_FROM = rf"(?:(?P<place>{_ANY_TR})(?: klasörü)?'?n?[dt][ae](?:ki|n)? )"
_TO = rf"(?P<to>{_ANY_TR})(?: klasörü)?'?[ny]?[ae]"
_KIND = r"(?:(?: (?:adlı|isimli|adındaki|ismindeki))?(?: (?P<what>dosyasını|dosyayı|belgesini|klasörünü|klasörü|dosyası)))?"
_NEW = r"(?P<name>.+?) (?:adında|adlı|isimli|isminde)(?: yeni)?(?: bir)?(?: tane)?(?: boş)?(?: metin| txt)? (?P<what>dosya(?:sı)?|belge(?:si)?|klasör)"
_RULES_TR = [
    ("delete", rf"{_FROM}?(?P<name>.+?){_KIND} (?:sil{_Q}|çöpe at{_Q}|çöp kutusuna (?:at|taşı){_Q})"),
    ("create_new", rf"(?:{_TO} |{_FROM})?(?:yeni |boş |bir |tane |metin )*(?P<what>klasör|dosya|metin belgesi|belge) (?:oluştur|yarat|ekle){_Q}"),
    ("create_new", rf"(?:{_TO} |{_FROM})?(?:bir )?yeni (?:bir )?(?P<what>klasör) (?:aç|yap){_Q}"),
    ("create", rf"(?:{_TO} |{_FROM})?{_NEW} (?:oluştur|yap|aç|ekle|yarat){_Q}"),
    ("create", rf"(?:{_TO} |{_FROM})?(?P<name>.+{_EXT})(?: (?P<what>dosyasını|dosyası))? (?:oluştur|yarat){_Q}"),
    ("create", rf"(?:{_TO} |{_FROM})?(?P<name>.+?) (?P<what>klasörünü|klasörü|dosyasını|dosyası) (?:oluştur|yarat){_Q}"),
    ("create", rf"(?:{_TO} |{_FROM})(?P<name>.+{_EXT}) (?:oluştur|yap|ekle){_Q}"),
    ("rename", rf"{_FROM}?(?P<name>.+?)(?: (?P<what>dosyasının|klasörünün))? (?:adını|ismini) (?P<to>.+?)(?: olarak)? (?:yap|değiştir|koy){_Q}"),
    ("copy", rf"{_FROM}?(?P<name>.+?){_KIND} {_TO} kopyala{_Q}"),
    ("copy", rf"{_FROM}?(?P<name>.+?){_KIND} (?P<to>.+?) klasörüne kopyala{_Q}"),
    ("move", rf"{_FROM}?(?P<name>.+?){_KIND} {_TO} (?:taşı|at){_Q}"),
    ("move", rf"{_FROM}?(?P<name>.+?){_KIND} (?P<to>.+?) klasörüne (?:taşı|at){_Q}"),
    ("open_latest", rf"(?:en )?son (?:indirdiğim|indirilen|inen) (?:dosyayı|şeyi) aç{_Q}"),
    ("open_place", rf"(?P<place>{_ANY_TR}) klasörünü (?:aç|göster){_Q}"),
    ("open_place", rf"(?P<place>{_TR['downloads']}|{_TR['documents']})[ıi]? (?:aç|göster){_Q}"),
    ("open", rf"{_FROM}?(?P<name>.+?){_KIND} aç{_Q}"),
]
_F_EN = r"(?: (?P<what>file|folder))?"
_AT_EN = rf"(?: (?:on|in|from) (?:the |my )?(?P<place>{_ANY_EN})(?: folder)?)?"
_RULES_EN = [
    ("delete", rf"(?:delete|remove|trash) (?:the |my )?(?P<name>.+?){_F_EN}{_AT_EN}"),
    ("create", rf"(?:create|make) (?:a |an )?(?:new )?(?:empty )?(?:text )?(?P<what>file|folder) (?:called|named) (?P<name>.+?){_AT_EN}"),
    ("create_new", rf"(?:create|make) (?:a |an )?(?:new )?(?:empty )?(?:text )?(?P<what>file|folder){_AT_EN}"),
    ("create", rf"(?:create|make) (?:a |an )?(?:new )?(?P<name>[^ ]+{_EXT})(?: (?P<what>file))?{_AT_EN}"),
    ("open_latest", r"open (?:the |my )?(?:last|latest|most recent) (?:download|downloaded file|file i downloaded)"),
    ("rename", rf"rename (?:the |my )?(?P<name>.+?){_F_EN}{_AT_EN} (?:to|as) (?P<to>.+)"),
    ("copy", rf"copy (?:the |my )?(?P<name>.+?){_F_EN}{_AT_EN} to (?:the |my )?(?P<to>{_ANY_EN})(?: folder)?"),
    ("copy", rf"copy (?:the |my )?(?P<name>.+?){_F_EN}{_AT_EN} to (?:the |my )?(?P<to>.+?) folder"),
    ("move", rf"move (?:the |my )?(?P<name>.+?){_F_EN}{_AT_EN} to (?:the |my )?(?P<to>{_ANY_EN})(?: folder)?"),
    ("move", rf"move (?:the |my )?(?P<name>.+?){_F_EN}{_AT_EN} to (?:the |my )?(?P<to>.+?) folder"),
    ("open_place", rf"(?:open|show) (?:the |my )?(?P<place>{_ANY_EN}) folder"),
    ("open_place", rf"(?:open|show) (?:the |my )?(?P<place>{_EN['downloads']}|documents)"),
    ("open", rf"open (?:up )?(?:the |my )?(?P<name>.+?){_F_EN}{_AT_EN}"),
]
_LAST_TR = {"delete": rf"(?:onu|bunu|(?:o|bu|şu) dosyayı) sil{_Q}|sil (?:onu|bunu)", "open": rf"(?:onu|(?:o|bu|şu) dosyayı) aç{_Q}|aç onu",
            "undo": r"(?:onu |bunu |silineni |sildiğini |yaptığını )?geri (?:al|getir)|geri al (?:onu|bunu)"}
_LAST_EN = {"delete": r"(?:delete|remove|trash) (?:it|that|this|that file|this file)", "open": r"open (?:it|that|that file|this file)",
            "undo": r"undo(?: (?:that|it))?|restore (?:it|that)|bring (?:it|that) back"}
_FORMAT = re.compile(r"(?<![.\w])(?:word|excel|powerpoint|pdf|python|html|metin|txt|zip|resim|ses|video|proje|kısayol)$")  # bu tür dosyalar boş yazı dosyası olarak oluşturulamaz
_PRONOUN = re.compile(r"(?:o|bu|şu|onu|bunu|şunu|it|this|that|these|those|them)\b")


def _place(text, names) -> str:
    return next((p for p, words in names.items() if text and re.fullmatch(words, text)), "")


def parse_file(raw: str, english=False) -> FileCommand | None:
    text = re.sub(r"\s+", " ", raw).strip()
    text = re.sub(rf" (?:nokta|dot) (?={_EXT[2:]}\b)", ".", text, flags=re.I)  # "selam nokta txt"
    low = text.lower() if english else lower_tr(text)
    if len(low) != len(text):
        text = low
    head = re.match(r"(?:please |(?:can|could|would|will) you (?:please )?)+" if english else r"(?:lütfen |hadi |şimdi |hemen |bana )+", low)
    tail = re.search(r"(?: please| for me)+$" if english else r"(?: lütfen| hadi| bakalım)+$", low)
    a, b = head.end() if head else 0, tail.start() if tail else len(low)
    text, low = text[a:b], low[a:b]
    for op, rule in (_LAST_EN if english else _LAST_TR).items():
        if re.fullmatch(rule, low):
            return FileCommand(op)
    if not english and re.match(r"sil .", low):  # "sil masaüstündeki selam.txt'yi"
        text, low = text[4:] + " sil", low[4:] + " sil"
    names = _EN if english else _TR
    for op, rule in _RULES_EN if english else _RULES_TR:
        m = re.fullmatch(rule, low)
        if not m:
            continue
        g = m.groupdict()
        cut = lambda key: text[m.start(key):m.end(key)].strip(" \"“”") if g.get(key) else ""
        place, what = _place(g.get("place"), names), g.get("what") or ""
        what = "folder" if what.startswith(("klasör", "folder")) else "file" if what else ""
        if op in ("open_place", "open_latest"):
            return FileCommand(op, place=place or "downloads")
        if op == "create_new":  # ad verilmedi: Windows'taki gibi "Yeni klasör"
            return FileCommand("create_" + what, "", place or _place(g.get("to"), names))
        name = cut("name")
        ext = re.search(rf"{_EXT}(?:'\w{{1,5}}| [yn]?[ıiuü])?$", g["name"])
        to = _place(g.get("to"), names) or cut("to")
        if op == "create":
            place = place or to
            return None if _UNSURE.search(g["name"]) or _FORMAT.search(g["name"]) or _PRONOUN.match(g["name"]) else FileCommand("create_" + what if what else "create_file", name, place)
        if not (place or what or ext) or _UNSURE.search(g["name"]) or _PRONOUN.match(g["name"]) or len(name.split()) > 7:
            return None
        if op == "rename":
            name, to = re.sub(r"'[nıiuü]{1,3}$", "", name), re.sub(r"'\w{1,3}$", "", to)
        return FileCommand(op, name, place, to, what)
    return None


def mentioned(text: str) -> bool:
    """Söz bir dosya işine benziyor mu? Benziyorsa model işe ekran görüntüsüyle değil dosya adlarıyla başlar."""
    low = lower_tr(text)
    return bool(re.search(rf"\b(?:dosya|klasör|belgelerim|indirilen|files?\b|folders?\b|downloads?\b|archivos?\b|carpeta|descargas\b|fichier|dossiers?\b|téléchargements\b|dateien?\b|ordner|arquivos?\b|pastas?\b)|{_EXT}\b", low)) and not re.search(r"\b(?:tıkla|ekranda|pencere|sekme|click|screen|window|tab\b|clic|klick|pantalla|ventana|pestaña|écran|fenêtre|onglet|bildschirm|fenster|tela\b|janela|aba\b)", low)
