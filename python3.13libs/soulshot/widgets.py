"""Small Houdini-native widget adapters with standalone Qt fallbacks."""
import hou
from PySide6 import QtWidgets


def combo_box():
    constructor=getattr(getattr(hou,'qt',None),'ComboBox',None)
    widget=constructor() if constructor is not None else QtWidgets.QComboBox()
    widget.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,QtWidgets.QSizePolicy.Policy.Fixed)
    return widget


ComboBoxBase=getattr(getattr(hou,'qt',None),'ComboBox',QtWidgets.QComboBox)
