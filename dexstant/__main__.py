import argparse
import os
import sys
import threading


from . import accounts


def main():
    for name in ("stdout", "stderr"):
        if s := getattr(sys, name):
            s.reconfigure(encoding="utf-8", errors="replace")
        else:  # pencereli exe'de terminal yoktur; boş bırakılırsa pywebview yerine eski Windows kodlamalı bir çıktı koyuyor ve emojide hata veriyor
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8", errors="replace"))
    clicked = len(sys.argv) > 1 and sys.argv[1].lower().startswith("dexstant:")  # bildirime tıklandı
    if clicked:
        del sys.argv[1:]  # adres dışarıdan da çağrılabilir: içindeki hiçbir şey seçenek sayılmaz, yalnızca sohbet açılır
        from .tray import already_running
        if already_running(chat=True):
            return
    p = argparse.ArgumentParser(prog="dexstant", description="Türkçe konuşarak Windows'u kullan.")
    p.add_argument("--text", help="mikrofon yerine bu komutu bir kez çalıştır")
    p.add_argument("--mic", type=int, help="mikrofon numarası (--list-mics ile bak)")
    p.add_argument("--list-mics", action="store_true", help="mikrofonları listele")
    p.add_argument("--terminal", action="store_true", help="pencere açmadan terminalde çalış")
    p.add_argument("--connect", nargs="?", const="", choices=["", *(p for p in accounts.PROVIDERS if p not in accounts.CLOSED)], metavar="HESAP",
                   help="ChatGPT hesabını bağla; Claude Code girişiyle Claude için: claude_code; API anahtarı kullanmak isteyenler için: openai, claude, gemini")
    p.add_argument("--model", help="--connect ile: varsayılan yerine kullanılacak model")
    p.add_argument("--surum", action="store_true", help="sürümü yaz ve çık")
    p.add_argument("--guncellendi", action="store_true", help=argparse.SUPPRESS)  # güncellemenin açtığı yeni exe
    p.add_argument("--sessiz", action="store_true", help="pencereyi açmadan başla (Windows açılışında böyle başlar)")
    a = p.parse_args()
    if a.surum:
        from . import __version__, ui  # noqa: F401  ui: güncelleme, inen exe'nin bütün parçalarının yüklendiğini böyle anlar
        print(__version__)
        return
    accounts.load_language()
    if a.connect is not None:
        sys.exit(not accounts.connect(a.connect or None, a.model))
    if a.list_mics:
        import sounddevice as sd
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"]:
                print(i, d["name"])
        return
    if a.text:
        from .app import Brain
        from .safety import is_yes
        print(Brain(lambda q: is_yes(input(q + " (evet/hayır) ")), threading.Event()).handle(a.text) or "Tamam.")
        return
    if not a.terminal:
        from .ui import run
        run(a.mic, quiet=a.sessiz, updated=a.guncellendi)
        return
    if not accounts.load() and sys.stdin and sys.stdin.isatty():
        accounts.connect()
    from .app import Assistant
    print("Yükleniyor…")
    try:
        Assistant(a.mic).run()
    except KeyboardInterrupt:
        print("Görüşürüz.")


if __name__ == "__main__":
    main()
