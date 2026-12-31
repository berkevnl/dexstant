"""Riskli adımları kod düzeyinde yakalar; karar modele bırakılmaz."""
import re

from . import dil, diller
from .textfilter import lower_tr

_RISKY = re.compile(
    r"\b(?:gönder\w*|yolla\w*|sil|silin\w*|sili\w*|kaldır\w*|satın\w*|sipariş\w*|öde|öde(?:me|yin|n)\w*|onayla\w*|paylaş\w*|yayınla\w*|"
    r"yükle\w*|kur|kurulum\w*|biçimlendir\w*|sıfırla\w*|boşalt\w*|abone\w*|kapat|"
    r"send|delete|remove|erase|buy|purchase|order|pay|checkout|confirm|submit|post|publish|share|install|uninstall|"
    r"format|reset|transfer|subscribe|close|"
    # İspanyolca, Fransızca, Almanca, Portekizce: düğmeler uygulamanın diline değil programın diline göredir, hep denetlenir
    r"env[ií][ae]\w*|enviar|elimin\w*|borra\w*|comprar?|pagar?|pedir|confirma\w*|publicar?|compart\w*|instalar?|desinstala\w*|restablecer|suscri\w*|transferir|cerrar|vaciar|"
    r"envoy\w*|supprim\w*|effac\w*|achet\w*|pay(?:er|ez)|command(?:er|ez)|confirm(?:er|ez)|publi(?:er|ez)|partag\w*|install(?:er|ez)|désinstall\w*|réinitialis\w*|abonn\w*|fermer|vider|"
    r"senden|absenden|abschicken|lösch\w*|entfern\w*|kauf\w*|bestell\w*|\w*bezahl\w*|zahlungspflichtig|bestätig\w*|veröffentlich\w*|teilen|installier\w*|deinstallier\w*|formatier\w*|zurücksetzen|abonnier\w*|überweis\w*|schließen|leeren|"
    r"exclui\w*|apaga\w*|remov\w*|compartilh\w*|redefinir|assinar|fechar|esvaziar)\b"
)
_SAVE = re.compile(r"\b(?:kaydet|save|guardar|enregistrer|speichern|salvar)\b")
_SEARCH = re.compile(r"\b(?:ara|arama\w*|search|adres\w*|address|url|busca\w*|direcci[oó]n|recherch\w*|adresse|such\w*|pesquis\w*|endereço)\b")
_FREE_KEYS = {"tab", "shift+tab", "esc", "up", "down", "left", "right", "home", "end", "pageup", "pagedown",
              "ctrl+a", "ctrl+c", "ctrl+f", "ctrl+l", "ctrl+t"}


def needs_confirmation(action: str, info: dict) -> str | None:
    """Onay gerekiyorsa sorulacak soruyu döndürür."""
    if action in ("click", "double_click", "right_click", "drag", "solve_path", "sudoku", "play"):
        name = (info.get("name") or "").strip()
        if not name:
            return "Adı olmayan bir yere tıklayacağım. Onaylıyor musun?"
        # Büyük I hem Türkçe ı hem İngilizce i olabilir, ikisine de bakılır
        risky = lambda words: words.search(lower_tr(name)) or words.search(name.lower())
        if risky(_RISKY) or info.get("calendar") and risky(_SAVE):  # takvime kaydetmek davetlilere de gidebilir
            return f"{name[:60]} {'öğesini sürükleyeceğim' if action in ('drag', 'solve_path') else 'düğmesine tıklayacağım'}. Onaylıyor musun?"
    if action == "delete_file":
        return f"{info.get('name', '')[:60]} silinecek. Onaylıyor musun?"
    if action == "press_key":
        key = info.get("key", "")
        if key == "enter" and _SEARCH.search(lower_tr(info.get("last_field") or "")):
            return None
        if any(k not in _FREE_KEYS for k in key.split()):
            return f"{'Pencereyi öne alıp ' if info.get('background') else ''}{key} tuşuna basacağım. Onaylıyor musun?"
    return None


def is_yes(text: str | None) -> bool:
    if dil.current in diller.COMMANDS:
        said, words = re.findall(r"[\w'-]+", (text or "").lower().replace("’", "'")), diller.COMMANDS[dil.current]
        return bool(said) and said[0] in words["yes"].split() and not set(said) & set(words["no"].split())
    if dil.current == "en":
        words = re.findall(r"[\w']+", (text or "").lower())
        return bool(words) and words[0] in {"yes", "yeah", "yep", "ok", "okay", "sure", "confirm"} and not set(words) & {"no", "not", "don't", "but", "wait", "stop"}
    words = re.findall(r"\w+", lower_tr(text or ""))
    if not words or words[0] not in {"evet", "onaylıyorum", "onayla", "tamam", "olur"}:
        return False
    return not set(words) & {"hayır", "yok", "değil", "deme", "yapma", "ama", "bekle", "dur", "olmaz", "sakın", "gönderme", "silme"}
