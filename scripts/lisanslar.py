"""Exe'ye giren paketlerin lisans metinlerini THIRD-PARTY-NOTICES.txt dosyasında toplar. exe_yap.ps1 derleme ortamında çalıştırır."""
import importlib.metadata as meta
import re
import sys
from pathlib import Path

BUILD_ONLY = {"altgraph", "pefile", "pyinstaller-hooks-contrib", "pywin32-ctypes", "setuptools", "av", "pip"}  # exe'ye girmez
MIT = """Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE."""
WITHOUT_TEXT = {  # paketinde lisans metni olmayanlar
    "ctranslate2": "MIT License (https://github.com/OpenNMT/CTranslate2)\n\n" + MIT,
    "proxy_tools": "MIT License (https://pypi.org/project/proxy_tools)\n\n" + MIT,
    "tokenizers": "Apache License 2.0 (https://github.com/huggingface/tokenizers). The full text is under hf-xet.",
}
ICONS = """Some model logos were drawn from these icon sets. The logos themselves are trademarks of their owners.

Simple Icons (https://simpleicons.org): CC0 1.0 Universal

Lobe Icons (https://github.com/lobehub/lobe-icons): MIT License
Copyright (c) 2023 LobeHub

""" + MIT


def main(out: Path):
    parts = [("Icons", ICONS), ("Python", (Path(sys.base_prefix) / "LICENSE.txt").read_text(encoding="utf-8", errors="replace"))]
    for d in sorted(meta.distributions(), key=lambda d: d.metadata["Name"].lower()):
        name = d.metadata["Name"]
        if name.lower() in BUILD_ONLY:
            continue
        files = [f for f in d.files or [] if re.search(r"licen[cs]e|copying|notice", f.name, re.I) and f.suffix.lower() in ("", ".txt", ".md", ".rst", ".apache", ".bsd", ".mit")]
        text = "\n\n".join(p.read_text(encoding="utf-8", errors="replace").strip() for f in files if (p := Path(d.locate_file(f))).is_file()) or WITHOUT_TEXT.get(name)
        if not text:
            raise SystemExit(f"Lisans metni bulunamadı: {name}")
        parts.append((f"{name} {d.version}", text))
    head = "Dexstant.exe contains the software below. Each part is under its own license.\n"
    out.write_text(head + "".join(f"\n{'=' * 78}\n{title}\n{'=' * 78}\n\n{text.strip()}\n" for title, text in parts), encoding="utf-8", newline="\n")
    print(f"{out.name}: {len(parts)} bölüm")


main(Path(sys.argv[1]))
