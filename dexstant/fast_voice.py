"""Ses modelinin ekran kartına hazır (int8) kopyası. Asıl dosya her açılışta yeniden dönüştürülüyordu: 12 sn yerine 4 sn, sonuç aynı.

Dosya biçimi CTranslate2 model.bin sürüm 6; sayılar kitaplığın kendi int8 dönüşümüyle (satır başına ölçek) aynıdır. Kopya kullanılamazsa asıl model yüklenir."""
import mmap
import os
import shutil
import struct
import time
from pathlib import Path

import numpy as np

STORE = Path(os.environ.get("LOCALAPPDATA", "")) / "Dexstant" / "ses"
ROOM = 5 << 30  # diskte en az bu kadar boş yer yoksa kopya yapılmaz (kopya yaklaşık 0,8 GB)
_TYPES = {0: np.float32, 1: np.int8, 2: np.int16, 3: np.int32, 4: np.float16}
_CODES = {np.dtype(t): code for code, t in _TYPES.items()}


def _folder(source: Path) -> Path:
    s = (source / "model.bin").stat()
    return STORE / f"{source.name[:12]}-{s.st_size}"  # asıl model yenilenirse kopya da yenilenir


def ready(source: str) -> str | None:
    """Hazır kopyanın klasörü; yoksa None."""
    try:
        folder = _folder(Path(source))
        return str(folder) if (folder / "model.bin").is_file() else None
    except OSError:
        return None


def drop(source: str):
    shutil.rmtree(_folder(Path(source)), ignore_errors=True)


def make(source: str, rest=0.01) -> bool:
    """Kopyayı bir kez hazırlar. rest: bilgisayarı yormasın diye parçalar arasında beklenen süre, sn."""
    source = Path(source)
    try:
        folder, part = _folder(source), STORE / "yarim"
        if (folder / "model.bin").is_file():
            return True
        STORE.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(STORE).free < ROOM:
            return False
        shutil.rmtree(part, ignore_errors=True)
        part.mkdir()
        _convert(source / "model.bin", part / "model.bin", rest)
        for f in source.iterdir():
            if f.name != "model.bin":
                shutil.copy(f, part)
        for old in STORE.iterdir():  # eski sürümün kopyası yer tutmasın
            if old != part:
                shutil.rmtree(old, ignore_errors=True)
        part.rename(folder)  # yarım kalan dosya hiç kullanılmaz
        return True
    except (OSError, ValueError, struct.error, UnicodeDecodeError, KeyError):
        shutil.rmtree(STORE / "yarim", ignore_errors=True)
        return False


def _convert(source: Path, target: Path, rest: float):
    with open(source, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data, open(target, "wb") as out:
        at = 0

        def number(kind):
            nonlocal at
            value = struct.unpack_from("<" + kind, data, at)[0]
            at += struct.calcsize("<" + kind)
            return value

        def text():
            nonlocal at
            size = number("H")
            at += size
            return data[at - size:at - 1].decode()

        def put_text(s):
            raw = s.encode() + b"\0"
            out.write(struct.pack("<H", len(raw)) + raw)

        def put(name, value):
            put_text(name)
            out.write(struct.pack(f"<B{value.ndim}IBI", value.ndim, *value.shape, _CODES[value.dtype], value.nbytes) + value.tobytes())

        version, spec, revision, count = number("I"), text(), number("I"), number("I")
        if version != 6 or spec != "WhisperSpec":
            raise ValueError(version, spec)
        out.write(struct.pack("<I", version))
        put_text(spec)
        out.write(struct.pack("<I", revision))
        counted, written = out.tell(), 0
        out.write(struct.pack("<I", 0))
        for _ in range(count):
            name = text()
            shape = [number("I") for _ in range(number("B"))]
            kind, size = number("B"), number("I")
            value = np.frombuffer(data[at:at + size], _TYPES[kind]).reshape(shape)
            at += size
            if name.endswith("weight") and value.ndim == 2 and value.dtype in (np.float16, np.float32):
                full = value.astype(np.float32)
                peak = np.abs(full).max(axis=1)
                peak[peak == 0] = 127
                scale = (127 / peak).astype(np.float32)
                put(name, np.rint(full * scale[:, None]).astype(np.int8))
                put(name + "_scale", scale)
                written += 2
                time.sleep(rest)
            else:
                put(name, value)
                written += 1
        same = [(text(), text()) for _ in range(number("I"))]
        if at != len(data):
            raise ValueError(at)
        same += [(a + "_scale", b + "_scale") for a, b in same if a.endswith("weight")]
        out.write(struct.pack("<I", len(same)))
        for pair in same:
            for name in pair:
                put_text(name)
        out.seek(counted)
        out.write(struct.pack("<I", written))
