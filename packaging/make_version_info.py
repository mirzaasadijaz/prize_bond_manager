"""Write packaging/version_info.txt (the version shown in the .exe's Properties -> Details) from
app/__init__.py, so the two can never disagree.  Run by the build scripts before PyInstaller."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
version = re.search(r'__version__ = "([\d.]+)"', (ROOT / "app" / "__init__.py").read_text()).group(1)
parts = (version.split(".") + ["0"] * 4)[:4]
numbers = ", ".join(str(int(p)) for p in parts)
TEMPLATE = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({numbers}), prodvers=({numbers}), mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('ProductName', 'Prize Bond Manager'),
      StringStruct('FileDescription', 'Prize Bond Manager - desktop data management'),
      StringStruct('FileVersion', '{version}'),
      StringStruct('ProductVersion', '{version}'),
      StringStruct('OriginalFilename', 'PrizeBondManager.exe'),
      StringStruct('InternalName', 'PrizeBondManager')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
(ROOT / "packaging" / "version_info.txt").write_text(TEMPLATE, encoding="utf-8")
print(version)
sys.exit(0)
