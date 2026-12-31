"""Tek dosyalık exe'nin başlangıcı (scripts/exe_yap.ps1 kullanır)."""
import ctypes
import sys
import types

ctypes.windll.kernel32.SetDllDirectoryW(None)  # açılan programlar exe'nin geçici klasöründeki dosyaları yüklemesin

sys.modules["av"] = types.ModuleType("av")  # ses dosyası çözücü (78 MB): ses doğrudan mikrofondan geldiği için hiç kullanılmaz, exe'ye konmaz

from dexstant.__main__ import main

main()
