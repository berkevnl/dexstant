"""Sesi NVIDIA ekran kartında yazıya çevirmek için gerekenler: NVIDIA'nın cuBLAS dosyaları ve büyük Whisper modeli.

Exe'ye konmazlar (yaklaşık 2,2 GB); kullanıcı Ayarlar > Ses'ten isterse bir kez iner. O zamana kadar işlemcideki küçük model dinler.
"""
import functools
import importlib.util
import os
import shutil
import threading
import zipfile
from pathlib import Path

from .steps import ModelError

HOME = Path(os.environ.get("LOCALAPPDATA", "")) / "Dexstant"
LIBS = HOME / "cuda"
WHEEL = "https://files.pythonhosted.org/packages/20/e2/fc9a0e985249d873150276d5afb02e39a66817fedbf1a385724393e505ed/nvidia_cublas_cu12-12.9.2.10-py3-none-win_amd64.whl"  # NVIDIA'nın PyPI'daki kendi paketi, uv.lock ile aynı sürüm
WHEEL_SIZE, WHEEL_DIGEST = 553162896, "623f43027d40d44ceadf0043f002bd25cf353e8f13ce90b9a87057019f560661"
DLLS = ("cublas64_12.dll", "cublasLt64_12.dll")
REVISION = "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf"  # sürüm sabit
SOURCE = f"https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo/resolve/{REVISION}/"
MODEL = HOME / "ses-modeli" / REVISION
FILES = {  # ad: (boyut, sha256)
    "model.bin": (1617884929, "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da"),
    "config.json": (2263, None), "preprocessor_config.json": (340, None), "tokenizer.json": (2710337, None), "vocabulary.json": (1068114, None),
}
TOTAL = WHEEL_SIZE + sum(size for size, _ in FILES.values())
ROOM = TOTAL + 2e9  # açılan dosyalar ve hazır kopya da yer ister


@functools.cache
def card() -> bool:
    """CUDA çalıştırabilen bir ekran kartı ve sürücüsü var mı?"""
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def packaged() -> list[Path]:
    """Kaynaktan `--extra cuda` ile kurulduysa NVIDIA dosyalarının klasörleri."""
    spec = importlib.util.find_spec("nvidia")
    return [d for base in (spec.submodule_search_locations if spec else []) for d in Path(base).glob("*/bin")]


def libs() -> list[Path]:
    return packaged() or ([LIBS] if all((LIBS / n).is_file() for n in DLLS) else [])


def _whole(name) -> bool:
    try:
        return (MODEL / name).stat().st_size == FILES[name][0]
    except OSError:
        return False


def model() -> str | None:
    """Dexstant'ın indirdiği modelin klasörü; yoksa None."""
    return str(MODEL) if all(map(_whole, FILES)) else None


def usable(has_model: bool) -> bool:
    """Ekran kartı şimdi kullanılabilir mi? Kaynaktan kuran büyük modeli de istemiş sayılır; exe'de kullanıcıya sorulmadan inmez."""
    return card() and bool(libs()) and (has_model or bool(packaged()))


def pull(progress, cancel: threading.Event, has_model=False) -> bool:
    """Eksik dosyaları indirir; progress(0-99). Yarıda kalan indirme kaldığı yerden sürer. İptal edilirse False."""
    from .local_voice import get
    wheel = HOME / "cublas.whl"
    jobs = ([] if libs() else [(WHEEL, wheel, WHEEL_SIZE, WHEEL_DIGEST)]) + ([] if has_model else [(SOURCE + n, MODEL / n, *FILES[n]) for n in FILES if not _whole(n)])
    total, done, last = sum(j[2] for j in jobs), 0, -1

    def tell(have):
        nonlocal last
        percent = min(99, int((done + have) / total * 100))
        if percent > last:
            last = percent
            progress(percent)
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        if jobs and shutil.disk_usage(HOME).free < ROOM:
            raise ModelError(f"Diskte yer yetmiyor. En az {ROOM / 1e9:.1f} GB boş alan gerekiyor.")
        for url, path, size, digest in jobs:
            if not get(url, path, size, digest, cancel, tell):
                return False
            if path == wheel:
                _unpack(wheel)
            done += size
    except (OSError, zipfile.BadZipFile, KeyError) as e:
        raise ModelError("Ekran kartı dosyaları kurulamadı. Yeniden dene.") from e
    return not cancel.is_set()


def _unpack(wheel: Path):
    """Paketten yalnızca gereken iki dosyayı çıkarır, sonra paketi siler. Yarım dosya hiçbir zaman asıl adını almaz."""
    LIBS.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(wheel) as z:
        for name in DLLS:
            part = LIBS / (name + ".part")
            with z.open(f"nvidia/cublas/bin/{name}") as src, open(part, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            os.replace(part, LIBS / name)
    wheel.unlink()
