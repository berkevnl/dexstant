"""Yazının dosyaya, modele ve günlüğe güvenle geçmesi. Pencere adlarında ve model cevaplarında yarım emoji gibi kodlanamayan karakterler çıkabiliyor."""
import json
import threading
import time
from pathlib import Path

lock = threading.RLock()


def write(path: Path, text: str):
    """Önce yanına yazar, sonra yerine koyar: yarıda kalan yazma eldekini bozmaz. Kodlanamayan karakter ? olur."""
    with lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        new = path.with_suffix(".yeni")
        new.write_text(text, encoding="utf-8", errors="replace")
        for last in (False, False, False, True):
            try:
                return new.replace(path)
            except PermissionError:  # başka bir program (ör. virüs koruması) dosyayı o an okuyor olabilir
                if last:
                    raise
                time.sleep(0.05)


def body(data) -> bytes:
    """İstek gövdesi."""
    return json.dumps(data, ensure_ascii=False).encode("utf-8", "replace")


def log(text=""):
    """Günlük satırı. Yazılamaması (eski kodlamalı ya da kapanmış terminal) süren işi etkilemez."""
    try:
        print(text)
    except (OSError, ValueError):
        pass
