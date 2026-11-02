"""Comparable work counts against a supplied package; not native host timings."""
import os,sys,json
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
root=Path(sys.argv[1]).resolve()
sys.path[:0]=[str(root/'python3.13libs'),str(root/'tests')]
import test_adapters
from test_flat_graph import FlatGraphTests
from PySide6 import QtCore,QtGui,QtWidgets
from soulshot import houdini as h,compositor,ui_style
from soulshot.model import Shot
from soulshot.ui import Panel,ShotDialog
app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
fixture=FlatGraphTests();fixture.setUp()
try:
    scene=fixture.create()
    for i in range(2,9):h.add_shot(scene,Shot(name=f'Shot_{i:02d}_A'))
    shot=h.load(scene).shots[0]
    with patch.object(h,'managed_nodes',wraps=h.managed_nodes) as scan,patch.object(h,'load',wraps=h.load) as clone:
        for _ in range(20):h.update_output_parameters(scene,shot)
        output={'role_traversals':scan.call_count,'editable_project_clones':clone.call_count}
    reader=h.tagged(scene,'comp_input:'+shot.id)
    with patch.object(reader,'parms',wraps=reader.parms) as inventory:
        for _ in range(20):compositor.optional_control(reader,('still',))
        cop={'full_parameter_inventories':inventory.call_count}
    panel=Panel();editor=ShotDialog(panel,scene,shot)
    with patch.object(h,'load',wraps=h.load) as clone:
        for i in range(20):editor.duration.setValue(101+i)
        timing={'editable_project_clones':clone.call_count}
    # Native resource calls are counted through the module reference.
    with patch.object(ui_style.theme,'color',wraps=ui_style.theme.color) as color:
        for _ in range(100):ui_style.colors(panel)
        painting={'resource_queries':color.call_count}
    print(json.dumps({'output_sync_20':output,'cop_optional_control_20':cop,'duration_changes_20':timing,'paint_color_reads_100':painting},sort_keys=True))
    editor.close();panel.close()
finally:fixture.doCleanups()
