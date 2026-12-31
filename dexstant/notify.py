"""Windows bildirimi. Ek paket istemez; Windows'un kendi PowerShell'iyle gönderir."""
import os
import re
import shutil
import subprocess
import sys
import winreg
from pathlib import Path

APP_ID = "Dexstant"  # görev çubuğu
TOAST_ID = "Dexstant.Bildirim"  # Windows "Dexstant" kimliğinde logoyu boş göstermeye takılabiliyor; bildirimin kimliği bu yüzden ayrı
LINK = "dexstant"  # bildirime tıklanınca Windows bu adresi, o da Dexstant'ı açar; açık olan Dexstant sohbeti öne getirir
LOGO = Path(__file__).parent / "arayuz" / "logo.png"
# Metin komuta yapıştırılmaz, ortam değişkeniyle geçer: içindeki işaretler komut sayılmasın
_SCRIPT = """
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$null = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$x = [Windows.Data.Xml.Dom.XmlDocument]::new()
$x.LoadXml('<toast activationType="protocol" launch="dexstant:sohbet"><visual><binding template="ToastGeneric"><text/><text/><text placement="attribution"/></binding></visual>' + $env:DEXSTANT_SOUND + '</toast>')
$t = $x.GetElementsByTagName('text')
$null = $t.Item(0).AppendChild($x.CreateTextNode($env:DEXSTANT_TITLE))
$null = $t.Item(1).AppendChild($x.CreateTextNode($env:DEXSTANT_TEXT))
$null = $t.Item(2).AppendChild($x.CreateTextNode($env:DEXSTANT_NOTE))
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:DEXSTANT_ID).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""


def _logo() -> Path:
    """Logonun kalıcı kopyası: tek dosyalık exe'nin kendi klasörü her açılışta değişir ve kapanınca silinir."""
    kept = Path(os.environ["LOCALAPPDATA"]) / "Dexstant" / "logo.png"
    if not kept.exists() or kept.read_bytes() != LOGO.read_bytes():
        kept.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(LOGO, kept)
    return kept


def _command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" "%1"'
    return f'"{Path(sys.executable).with_name("pythonw.exe")}" "{Path(__file__).parent.parent / "scripts" / "exe_giris.py"}" "%1"'


def _link():
    """Bildirime tıklamayı bu Dexstant'a bağlar; exe taşınırsa bir sonraki bildirimde yenilenir."""
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{LINK}") as k:
        winreg.SetValueEx(k, None, 0, winreg.REG_SZ, "URL:Dexstant")
        winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{LINK}\shell\open\command") as k:
        winreg.SetValueEx(k, None, 0, winreg.REG_SZ, _command())


def notify(title: str, text: str, note: str = "", silent=False):
    """Üstte logo ve uygulama adı, altında başlık, metin ve küçük not. Beklemeden döner; gönderilemezse iş etkilenmez."""
    title, text, note = (re.sub(r"[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]", "", t) for t in (title, text, note))  # bunlarla bildirim hiç çıkmıyor
    try:
        logo = _logo()
        _link()
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{TOAST_ID}") as k:
            winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, "Dexstant")  # bildirimde görünen ad
            winreg.SetValueEx(k, "IconUri", 0, winreg.REG_SZ, str(logo))
        return subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", _SCRIPT], creationflags=subprocess.CREATE_NO_WINDOW,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                env={**os.environ, "DEXSTANT_ID": TOAST_ID, "DEXSTANT_TITLE": title[:100], "DEXSTANT_TEXT": text[:300], "DEXSTANT_NOTE": note[:100], "DEXSTANT_SOUND": '<audio silent="true"/>' if silent else ""})
    except (OSError, ValueError):
        return None
