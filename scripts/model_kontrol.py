"""Bağlı hesabı (ya da verilen hesabı) dener ve adım süresini ölçer. Hiçbir şeye tıklamaz; hesabından birkaç küçük istek harcar."""
import sys
import time

from dexstant.agent import SYSTEM
from dexstant import accounts
from dexstant.steps import ModelError

sys.stdout.reconfigure(encoding="utf-8")
SCREEN = 'Ekran:\nPencere: "Not Defteri"\n[1] MenuItem "Dosya"\n[2] Edit "Metin düzenleyici"\n[3] Button "Kaydet"\n[4] Button "İptal"'
CASES = [("Kaydet düğmesine tıkla", "click"), ("Buraya merhaba yaz", "type_text"), ("Türkiye'nin başkenti neresi?", "done"),
         ("Spotify'ı aç ve caz çal", "open_app"),
         ("masaüstüne enes adında bir txt dosyası oluştur", "create_file")]
m = accounts.make(*sys.argv[1:3]) if len(sys.argv) > 1 else accounts.current()
bad = 0
try:
    t = time.perf_counter()
    m.warm_up()
    print(f"{m.model}: bağlandı {time.perf_counter() - t:.1f} sn")
    for goal, want in CASES:
        t = time.perf_counter()
        name, args = m([{"content": SYSTEM}, {"content": f"Hedef: {goal}\n\nYapılanlar:\n(henüz yok)\n\n{SCREEN}"}])
        bad += name != want
        print(f"{'OK ' if name == want else 'HATA'} {goal} → {name} {args} | {time.perf_counter() - t:.2f} sn")
except ModelError as e:
    bad += 1
    print(f"HATA {m.model}: {e}")
finally:
    m.close()
sys.exit(bool(bad))
