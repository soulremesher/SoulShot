"""Register lightweight callbacks; do not cook or modify a scene at startup."""
import hou
if hou.isUIAvailable():
    try:
        from soulshot.houdini import install
        install()

        def _install_ui_hooks():
            try:
                from PySide6 import QtWidgets
                if QtWidgets.QApplication.instance() is None:
                    return
                try:
                    hou.ui.removeEventLoopCallback(_install_ui_hooks)
                except Exception:
                    pass
                from soulshot.shortcuts import install as install_shortcuts
                from soulshot.hud import install as install_hud
                install_shortcuts()
                install_hud()
            except Exception as exc:
                print(f'SoulShot startup UI hook warning: {exc}')

        from PySide6 import QtWidgets
        if QtWidgets.QApplication.instance() is not None:
            _install_ui_hooks()
        elif hasattr(hou, 'ui') and hasattr(hou.ui, 'addEventLoopCallback'):
            hou.ui.addEventLoopCallback(_install_ui_hooks)
    except Exception as exc:
        print(f'SoulShot startup warning: {exc}')
