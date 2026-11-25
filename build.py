"""
Buduje Pulse.exe (PyInstaller), a na Windowsie od razu instalator PulseSetup.exe (Inno Setup).
    pip install -r requirements.txt pyinstaller
    python build.py
"""
import os
import shutil
import subprocess
import sys

import PyInstaller.__main__

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
sep = os.pathsep  # ";" na Windowsie, ":" na Linuxie

PyInstaller.__main__.run([
    "pulse.py", "--name", "Pulse", "--noconfirm", "--windowed", "--clean",
    "--icon", os.path.join("assets", "pulse.ico"),
    "--add-data", f"static{sep}static",
    "--add-data", f"assets{sep}assets",
    "--hidden-import", "app", "--hidden-import", "discord_rpc",
    "--collect-submodules", "mutagen",
    "--distpath", "dist", "--workpath", "build",
])

if sys.platform == "win32":
    iscc = shutil.which("iscc") or next((p for p in (
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        r"C:\Program Files\Inno Setup 6\ISCC.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"),
    ) if os.path.exists(p)), None)
    if iscc:
        subprocess.check_call([iscc, os.path.join("packaging", "windows", "pulse.iss")])
        print("\n✅ Instalator gotowy w folderze dist\\")
    else:
        print("\n⚠ Nie znalazłem Inno Setup – zainstaluj: winget install JRSoftware.InnoSetup"
              "\n  (sam program jest w dist\\Pulse\\Pulse.exe)")
