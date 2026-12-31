# Tek dosyalık Dexstant.exe üretir: .\scripts\exe_yap.ps1 [-Hedef klasör]
# Ayrı bir ortam kullanır, projenin kendi ortamına dokunmaz.
param([string]$Hedef = [Environment]::GetFolderPath('Desktop'))
$ErrorActionPreference = 'Stop'
$kok = Split-Path $PSScriptRoot
$is = Join-Path $env:LOCALAPPDATA 'Dexstant\exe-yapim'
$py = "$is\env\Scripts\python.exe"
if (-not (Test-Path $py)) { uv venv -q --python 3.12 "$is\env" }
uv pip install -q --python $py pyinstaller -r "$kok\pyproject.toml"
& $py "$kok\scripts\lisanslar.py" "$kok\THIRD-PARTY-NOTICES.txt"
if ($LASTEXITCODE) { throw 'Lisans metinleri toplanamadı.' }

# Dosya özelliklerinde görünen ad ve sürüm
$surum = [regex]::Match((Get-Content "$kok\dexstant\__init__.py" -Raw), '__version__ = "([\d.]+)"').Groups[1].Value
if (-not $surum) { throw 'Sürüm okunamadı.' }
$dortlu = ((($surum -split '\.') + 0, 0, 0)[0..3]) -join ', '
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($dortlu), prodvers=($dortlu), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'Dexstant contributors'), StringStruct('FileDescription', 'Dexstant'), StringStruct('FileVersion', '$surum'),
    StringStruct('LegalCopyright', 'MIT License'), StringStruct('OriginalFilename', 'Dexstant.exe'), StringStruct('ProductName', 'Dexstant'),
    StringStruct('ProductVersion', '$surum')])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])
"@ | Set-Content "$is\surum.txt" -Encoding utf8

& $py -m PyInstaller --noconfirm --onefile --windowed --name Dexstant --icon "$kok\dexstant\arayuz\logo.ico" `
  --add-data "$kok\dexstant\arayuz;dexstant\arayuz" --add-data "$kok\THIRD-PARTY-NOTICES.txt;." --add-data "$kok\LICENSE;." --version-file "$is\surum.txt" --paths $kok --collect-data faster_whisper --copy-metadata pythonnet `
  --exclude-module tkinter --exclude-module nvidia --exclude-module av --log-level WARN `
  --distpath $Hedef --workpath "$is\ara" --specpath $is "$kok\scripts\exe_giris.py"
if ($LASTEXITCODE) { throw 'Derleme tamamlanamadı.' }

# Ekran kartı dosyaları exe'ye konmaz (yaklaşık 700 MB); kullanıcı isterse uygulama indirir (dexstant/gpu.py)
Get-Item "$Hedef\Dexstant.exe" | Select-Object FullName, Length
