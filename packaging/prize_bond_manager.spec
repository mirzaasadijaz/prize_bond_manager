# PyInstaller spec for Prize Bond Manager (one-folder build, windowed).
#
#   pip install -r requirements.txt -r packaging/requirements-build.txt
#   python packaging/make_version_info.py      # writes packaging/version_info.txt
#   pyinstaller --noconfirm --clean packaging/prize_bond_manager.spec
#
# Result: dist/PrizeBondManager/PrizeBondManager(.exe) plus its _internal folder.
# The bundle holds the program and its libraries only: no data file, no backups, no tests, no
# sample data (the release zip adds sample_data/ next to the .exe on purpose).  Data is kept in
# %LOCALAPPDATA%\PrizeBondManager (see app/config.py: data_dir).
# The local API (--serve) needs fastapi/uvicorn, which are NOT installed for the build, so the
# .exe stays smaller; --serve in the .exe explains that and the API is used from source instead.
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent          # noqa: F821 - SPECPATH is set by PyInstaller

block_cipher = None

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[],
    # imported inside functions or by name at run time
    hiddenimports=["dateutil.parser", "openpyxl", "docx", "pypdf"],
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "reportlab", "httpx", "fastapi", "uvicorn", "starlette",
              "matplotlib", "IPython",
              # Qt modules the program does not use (smaller download)
              "PyQt6.QtWebEngineCore", "PyQt6.QtWebEngineWidgets", "PyQt6.QtQml",
              "PyQt6.QtQuick", "PyQt6.QtMultimedia", "PyQt6.QtBluetooth",
              "PyQt6.QtPositioning", "PyQt6.Qt3DCore", "PyQt6.QtPdf"],
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PrizeBondManager",
    console=False,                # a desktop program: no black console window
    disable_windowed_traceback=False,
    upx=False,                    # UPX-packed files are often flagged by antivirus programs
    version=str(ROOT / "packaging" / "version_info.txt"),
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="PrizeBondManager")
