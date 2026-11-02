"""Register lightweight callbacks; do not cook or modify a scene at startup."""
import hou
if hou.isUIAvailable():
    from soulshot.houdini import install
    install()

    from soulshot.shortcuts import install as install_shortcuts
    install_shortcuts()
