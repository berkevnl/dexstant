"""Bütün yapay zekâ hesaplarının uyduğu ortak kalıp: bir cevap = bir adım."""
import json
import unicodedata

# Adım → metnin gideceği alan
TEXT_ARG = {"type_text": "text", "press_key": "key", "scroll": "direction", "open_app": "name", "web_search": "query", "open_url": "url", "done": "message"}
THEN = ("click", "double_click", "type_text", "press_key", "done")  # önden sıralanabilenler
FILE_STEPS = ("delete_file", "open_file", "rename_file", "move_file", "copy_file", "create_folder")  # imleçsiz, doğrudan yapılır
POINTER = ("click", "double_click", "right_click", "hover")  # öğe numarasıyla ya da görüntüdeki noktayla
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["action", "id", "points", "name", "folder", "text", "color", "then"],
    "properties": {
        "action": {"type": "string", "enum": [*POINTER, "drag", "solve_path", "sudoku", "play", *TEXT_ARG, "create_file", *FILE_STEPS, "use_window", "look", "minimize_others", "wait", "draw", "write", "erase", "save_job", "schedule_job", "remember"]},
        "id": {"type": ["integer", "null"], "description": "click, double_click, right_click, hover, type_text: öğe numarası; "
               "öğe listede yoksa null ver ve points kullan. type_text'te null: imlecin durduğu yere yazar. use_window: pencere numarası"},
        "points": {"type": ["array", "null"], "description": "Son görüntüdeki noktalar; ölçüsü mesajda yazar. Tıklamalarda tek nokta. drag: basılı tutularak sırayla geçilecek "
                   "bütün noktalar; ilki basılan, sonuncusu bırakılan yer. draw: kalemin geçeceği noktalar; kalemi kaldırıp yeni çizgiye başlamak için araya x=-1,y=-1 koy; "
                   "ok için baş ve uç, daire ve kutu için karşılıklı iki köşe. solve_path: iki nokta, ızgaranın sol üst ve sağ alt hücresinin tam ortası; sudoku: aynı iki nokta. play: tıklanacak yerler, sırayla. write: yazının sol üst köşesi", "items": {"type": "object", "additionalProperties": False, "required": ["x", "y"],
                   "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}}}},
        "name": {"type": ["string", "null"], "description": "create_file: dosya adı, örneğin liste.txt; delete_file, open_file, rename_file, move_file, copy_file, create_folder: dosyanın ya da klasörün tam adı; points ile tıklama ve sürüklemede: o noktadaki şeyin üzerinde yazan yazı ya da kısa tarifi; draw: kalem, ok, daire ya da kutu; save_job: kullanıcının işe verdiği ad, vermediyse null; schedule_job: yalnızca zaman, şu biçimlerden biri: once 2026-12-27 09:00, daily 09:00, weekly 1,3,5 09:00 (1 pazartesi, 7 pazar), monthly 15 09:00, every 30 (dakika, en az 5); kullanıcı işin ekranında, imleçle yapılmasını istediyse sonuna boşlukla screen ekle; look: bütün ekranı görmek için ekran, seçili pencere için null; scroll: ekrana gelmesi istenen yazı (başlık, bölüm, düğme, ürün adı), yalnızca biraz kaydırmak için null; diğerlerinde null"},
        "folder": {"type": ["string", "null"], "enum": ["desktop", "downloads", "documents", "pictures", "music", "videos", None], "description": "create_file, create_folder: nereye; diğer dosya adımlarında: dosya nerede, bilinmiyorsa null"},
        "text": {"type": ["string", "null"], "description": "type_text: yazılacak metin; press_key: enter, tab, esc, ctrl+l; art arda tuşlar boşlukla: right right down; "
                 "solve_path: ızgara, her satır ayrı satırda, hücreler boşlukla ayrılmış, boş hücre nokta: '1 . 4\\n. . 2\\n3 . .'; sudoku: görünen rakamlar aynı biçimde; play: sırayla tıklamalar ve tuşlar, her click sıradaki noktaya tıklar: 'click 5 click 3 right 7'; scroll: up/down; open_app: uygulama adı; web_search: aranacak söz; open_url: açılacak tam adres, https:// ile; create_file: dosyanın içeriği, boş olabilir; rename_file: yeni ad; move_file, copy_file: hedef, desktop/downloads/documents/pictures/music/videos ya da bir klasörün adı; write: ekrana yazılacak kısa yazı; draw: istenirse yanına kısa etiket; save_job: son yapılan iş kaydedilecekse null, kullanıcı işin ne olduğunu şimdi tarif ettiyse o tarif; schedule_job: zamanı gelince yapılacak iş, zaman sözleri olmadan, kullanıcının ağzından tam bir istek olarak; yalnızca hatırlatmaysa Hatırlat: ile başlayan kısa söz; remember: hatırlanacak tercih, tek cümle; done: kullanıcıya kısa cevap"},
        "color": {"type": ["string", "null"], "description": "draw ve write: kullanıcının istediği renk, #RRGGBB olarak; renk söylenmediyse ve diğer adımlarda null"},
        "then": {"type": "array", "description": "Bu adımdan sonra ekrana bakmadan da kesin olan adımlar, sırayla, en çok 4; yoksa boş liste. id'ler şu anki listeden",
                 "items": {"type": "object", "additionalProperties": False, "required": ["action", "id", "text"], "properties": {
                     "action": {"type": "string", "enum": ["click", "double_click", "type_text", "press_key", "done"]},
                     "id": {"type": ["integer", "null"]}, "text": {"type": ["string", "null"], "description": "type_text, press_key ve done için"}}}},
    },
}


class ModelError(Exception):
    """Kullanıcıya gösterilebilecek bağlantı hatası. code: sunucunun hata kodu, varsa. busy: hak dolmadı, sunucu kısa süreliğine yoğun."""

    def __init__(self, text, code=None, busy=False):
        super().__init__(text)
        self.code, self.busy = code, busy


class OwnTool(ModelError):
    """Model, adım seçmek yerine kendi aracını (terminal, arama) kullanmaya kalktı."""


SEARCHING = "İnternette arıyor"
REMIND = ("\n\nKendi araçların (terminal, dosya, internet araması) kapalı, onları çağırma. Cevabın yalnızca sıradaki adımı anlatan JSON nesnesi olsun: "
          "internette aramak için web_search, sayfa için open_url, dosya için open_file, bildiğin ya da hesapladığın cevap için done.")


def remind(web=False) -> str:
    return REMIND.replace("(terminal, dosya, internet araması)", "(terminal, dosya)").replace("internette aramak için web_search", "sonucu kullanıcıya tarayıcıda göstermek için web_search") if web else REMIND


class NoPicture(ModelError):
    """Sunucu şu an görüntülü istek almıyor; aynı istek görüntüsüz geçebilir."""


def clean_text(text) -> str:
    """Modelin sızdırdığı işaretleri atar: özel kullanım ve denetim karakterleri; harfe bağlı olmayan birleşik işaretten sonrası da modelin iç notudur."""
    text = "".join(c for c in str(text) if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Co", "Cn", "Cs"))
    for i, c in enumerate(text):
        if unicodedata.category(c) == "Mn" and c not in "\ufe0e\ufe0f" and (i == 0 or not unicodedata.category(text[i - 1]).startswith(("L", "M"))):
            return text[:i].rstrip()
    return text


def _flat(d: dict) -> dict:
    """Bazı modeller adımı kimi zaman iç içe yazıyor: {"action": {"type": "done"}, "text": "…"}. Düz biçime çevirir."""
    inner = d["action"] if "action" in d else None
    if not isinstance(inner, dict):
        return d
    return {**d, **inner, "action": next((inner[k] for k in ("action", "type", "name") if isinstance(inner.get(k), str)), None)}


def to_call(reply: str) -> tuple[str, dict]:
    try:
        d = _flat(json.loads(reply[reply.find("{"):reply.rfind("}") + 1]))
        name = d["action"]
        if not isinstance(name, str):
            return "geçersiz", {}
        if isinstance(d.get("then"), list):
            d["then"] = [_flat(s) for s in d["then"] if isinstance(s, dict)]
        for part in (d, *(s for s in d.get("then") or [] if isinstance(s, dict))):
            if isinstance(part.get("text"), str):
                part["text"] = clean_text(part["text"])
    except (ValueError, KeyError, TypeError):
        return "geçersiz", {}
    name, args = _call(name, d)
    then = [_call(s["action"], s) for s in (d.get("then") or [])[:4] if isinstance(s, dict) and s.get("action") in THEN] if isinstance(d.get("then"), list) else []
    return name, {**args, "then": then} if then else args


def _call(name, d) -> tuple[str, dict]:
    args = {"id": d["id"]} if name in ("type_text", "use_window") and d.get("id") is not None else {}
    if name == "create_file":
        return name, {"name": d.get("name") or "", "folder": d.get("folder") or "desktop", "text": d.get("text") or ""}
    if name == "remember":
        return name, {"text": d.get("text") or ""}
    if name in ("save_job", "schedule_job"):
        return name, {"name": d.get("name") or "", "text": d.get("text") or ""}
    if name in FILE_STEPS:
        return name, {"name": d.get("name") or "", "folder": d.get("folder") or "", "text": d.get("text") or ""}
    if name in (*POINTER, "drag", "solve_path", "sudoku", "play", "draw", "write"):
        if d.get("id") is not None and name in POINTER:
            return name, {"id": d["id"]}
        try:
            return name, {"points": [(int(p["x"]), int(p["y"])) for p in d.get("points") or []], "name": d.get("name") or "",
                          **({"text": d.get("text") or ""} if name in ("solve_path", "sudoku", "play") else {"text": d.get("text") or "", "color": d.get("color") or ""} if name in ("draw", "write") else {})}
        except (KeyError, TypeError, ValueError):
            return "geçersiz", {}
    if name in ("look", "scroll") and d.get("name"):
        args["name"] = d["name"]
    text = d.get("text")
    if name in ("open_app", "open_url", "web_search") and not text:  # küçük modeller adı name alanına yazabiliyor
        text = d.get("name")
    if name in TEXT_ARG and text is not None:
        args[TEXT_ARG[name]] = text
    return name, args
