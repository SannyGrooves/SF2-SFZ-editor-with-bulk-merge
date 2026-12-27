# PyInstaller recipe shared by all three systems. Run it through build.py.
# Result: dist/SF-Forge/ (Windows, Linux) or dist/SF Forge.app (macOS), each holding the
# editor and the sfforge command line tool.
import os
import re
import sys
from importlib.metadata import distribution

HERE = SPECPATH
ROOT = os.path.dirname(HERE)
ASSETS = os.path.join(HERE, "assets")
with open(os.path.join(ROOT, "sfforge", "__init__.py"), encoding="utf-8") as f:
    VERSION = re.search(r'__version__ = "([^"]+)"', f.read()).group(1)

WIN, MAC = sys.platform == "win32", sys.platform == "darwin"
GUI_NAME = "SF Forge" if WIN or MAC else "sf-forge"
ICON = os.path.join(ASSETS, "sfforge.icns" if MAC else "sfforge.ico")

datas = [(os.path.join(HERE, "THIRD-PARTY-NOTICES.txt"), "."),
         (os.path.join(HERE, "licenses"), "licenses"),
         (os.path.join(ASSETS, "sfforge.png"), ".")]
for package in ("numpy", "soundfile", "cffi"):
    dist = distribution(package)
    for f in dist.files or []:
        if ".dist-info" in f.parts[0] and re.search("licen|copying", f.name, re.I):
            sub = [p for p in f.parts[1:-1] if p != "licenses"]
            datas.append((str(dist.locate_file(f)), "/".join(["licenses", package, *sub])))
opts = dict(pathex=[ROOT], datas=datas, excludes=["tkinter", "PIL", "pytest"])
gui = Analysis([os.path.join(HERE, "launch_gui.py")], **opts)
cli = Analysis([os.path.join(HERE, "launch_cli.py")], **opts)

# Parts Qt drags in that SF Forge never uses. The GTK theme would also mix the build machine's
# GTK with the user's; without it Qt uses the desktop's own file dialog through its portal.
UNUSED = re.compile(r"Qt6?(Quick|Qml|Pdf|VirtualKeyboard)|qpdf|qtvirtualkeyboard|qgtk3|libg[td]k-3", re.I)


def needed(entry):
    # Look at every folder in the path, not just the file name: on macOS each Qt part is a
    # QtXyz.framework folder. A half-removed framework makes the app's signature invalid.
    return not any(UNUSED.search(part) for part in re.split(r"[\\/]", entry[0]))


for analysis in (gui, cli):
    analysis.binaries = [b for b in analysis.binaries if needed(b)]
    analysis.datas = [d for d in analysis.datas if needed(d)]

version_info = None
if WIN:
    from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                     VarFileInfo, VarStruct, VSVersionInfo)
    nums = tuple(([int(x) for x in re.findall(r"\d+", VERSION)] + [0] * 4)[:4])
    version_info = VSVersionInfo(
        ffi=FixedFileInfo(filevers=nums, prodvers=nums),
        kids=[StringFileInfo([StringTable("040904B0", [
            StringStruct("FileDescription", "SF Forge"), StringStruct("ProductName", "SF Forge"),
            StringStruct("FileVersion", VERSION), StringStruct("ProductVersion", VERSION)])]),
            VarFileInfo([VarStruct("Translation", [0x409, 1200])])])


def exe(analysis, name, console):
    return EXE(PYZ(analysis.pure), analysis.scripts, [], exclude_binaries=True, name=name, console=console,
               icon=ICON if WIN or MAC else None, version=version_info, upx=False)


coll = COLLECT(exe(gui, GUI_NAME, False), gui.binaries, gui.datas,
               exe(cli, "sfforge", True), cli.binaries, cli.datas, name="SF-Forge", upx=False)

if MAC:
    BUNDLE(coll, name="SF Forge.app", icon=ICON, bundle_identifier="io.github.sannygrooves.sfforge",
           version=VERSION, info_plist={
               "CFBundleExecutable": GUI_NAME,
               "CFBundleDisplayName": "SF Forge",
               "LSBackgroundOnly": False,
               "LSMinimumSystemVersion": "12.0",
               "NSHighResolutionCapable": True,
               "CFBundleDocumentTypes": [{
                   "CFBundleTypeName": "SoundFont",
                   "CFBundleTypeExtensions": ["sf2", "sf3", "sfz"],
                   "CFBundleTypeRole": "Editor",
                   "LSHandlerRank": "Alternate",
               }],
           })
