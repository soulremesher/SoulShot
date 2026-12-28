"""Run inside Houdini's Python Source Editor. Select this SoulShot folder if asked."""
import json
from pathlib import Path
import sys
import hou


def install():
    major = hou.applicationVersion()[0]
    if major not in (21, 22, 23):
        raise RuntimeError(f"This build targets Houdini 22 (detected Houdini {major}).")
    candidate = Path(globals().get("__file__", "")).resolve().parent
    if not (candidate / "python_panels" / "soulshot.pypanel").is_file():
        if not hou.isUIAvailable():
            raise RuntimeError("Run install.py from the SoulShot folder when UI is unavailable.")
        from PySide6 import QtWidgets
        directory = QtWidgets.QFileDialog.getExistingDirectory(
            hou.qt.mainWindow(), "Select the extracted SoulShot folder")
        if not directory:
            return
        candidate = Path(directory)
    if not ((candidate / "python3.13libs" / "soulshot" / "ui.py").is_file()
            and (candidate / "python_panels" / "soulshot.pypanel").is_file()):
        raise ValueError("Select the SoulShot folder containing python3.13libs and python_panels.")
    package = Path(hou.homeHoudiniDirectory()) / "packages" / "soul_shot.json"
    payload = {"env": [{"SOULSHOT_ROOT": candidate.as_posix()}], "path": "$SOULSHOT_ROOT"}
    package.parent.mkdir(parents=True, exist_ok=True)
    if package.exists():
        try:
            existing = json.loads(package.read_text(encoding="utf-8-sig"))
        except (ValueError, OSError):
            existing = None
        if existing != payload and hou.isUIAvailable():
            if hou.ui.displayMessage("Update the existing Soul Shot installation path?",
                                     buttons=("Update", "Cancel"), close_choice=1) != 0:
                return
    temporary = package.with_suffix(".json.tmp")
    try:
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary.replace(package)
    finally:
        if temporary.exists():
            try:
                temporary.unlink()
            except OSError:
                pass
    modules = str(candidate / "python3.13libs")
    if modules not in sys.path:
        sys.path.insert(0, modules)
    hou.pypanel.installFile(str(candidate / "python_panels" / "soulshot.pypanel"))
    from soulshot.houdini import install as callbacks
    callbacks()
    if hou.isUIAvailable():
        from soulshot.shortcuts import install as install_shortcuts
        from soulshot.hud import install as install_hud
        install_shortcuts()
        install_hud()
        hou.ui.displayMessage("Soul Shot installed.\nOpen a pane tab: Python Panel -> Soul Shot.\n"
                              "Restart Houdini before submitting background TOP jobs.")


install()
