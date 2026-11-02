"""Optional real PySide6 input tests with a fake Houdini scene; no live HOM/render test.
Run with QT_QPA_PLATFORM=offscreen and python3.13libs plus tests on PYTHONPATH.
"""
import os
import sys
import math
from pathlib import Path
from unittest.mock import patch
from dataclasses import replace
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import test_adapters  # installs a minimal hou module for the standalone harness
from test_flat_graph import FlatGraphTests
from soulshot import houdini as h
from soulshot.model import Shot
from PySide6 import QtCore, QtGui, QtWidgets, QtTest
from shiboken6 import isValid
from soulshot import batch
from soulshot.ui import Panel, SceneDialog, ShotDialog
from soulshot.radial import NavigationPie, sector_at

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
app.setStyle('Fusion')
font_path = Path('C:/Windows/Fonts/segoeui.ttf')
if font_path.exists():
    font_id = QtGui.QFontDatabase.addApplicationFont(str(font_path))
    families = QtGui.QFontDatabase.applicationFontFamilies(font_id)
    if families:
        app.setFont(QtGui.QFont(families[0],10))
fixture = FlatGraphTests()
fixture.setUp()
errors = []
sys.excepthook = lambda *args: (errors.append(args),sys.__excepthook__(*args))
try:
    from soulshot.ui import RENDER_COLUMN,COMP_COLUMN,PREVIEW_COLUMN,NOTES_COLUMN,EDIT_COLUMN,RENDER_RANGE_COLUMN
    panel=Panel();panel.resize(1500,650);panel.show();app.processEvents()
    assert not h.projects() and panel.initialize_button.isVisible()
    assert not panel.maintenance.isEnabled() and not panel.delete_project_button.isEnabled()
    panel.characters_page.refresh();panel.linked_assets_page.scan();panel.refresh();app.processEvents()
    assert not errors
    root=fixture.create()
    for number in range(2,7):h.add_shot(root,Shot(name=f'Shot_{number:02d}_A'))
    h.notify.side_effect=panel.refresh
    panel.refresh();app.processEvents()
    assert panel.table.columnCount()==9
    assert [panel.table.headerItem().text(i) for i in range(9)]==['Shot','Frames','Render range','Duration','Notes','Render queue','Comp queue','Preview','Edit']
    assert panel.table.topLevelItemCount()==7 and panel.table.topLevelItem(0) is panel.bulk_row
    assert not panel.bulk_row.flags() & QtCore.Qt.ItemFlag.ItemIsSelectable
    first=panel.table.topLevelItem(1)
    sid=first.data(0,QtCore.Qt.ItemDataRole.UserRole)
    active=h.load(root).active
    assert panel.table.itemWidget(first,EDIT_COLUMN).findChild(QtWidgets.QToolButton,'soulshotEdit').text()=='Edit'
    from soulshot.theme import color
    blue=QtGui.QColor.fromRgbF(*color('camera_anim'))
    for row in range(1,panel.table.topLevelItemCount()):
        item=panel.table.topLevelItem(row)
        cell=panel.table.itemWidget(item,EDIT_COLUMN)
        edit=cell.findChild(QtWidgets.QToolButton,'soulshotEdit')
        assert panel.table.visualItemRect(item).height()==edit.height()+6
        assert edit.geometry().top()>=3
        assert edit.height()>=28
        if item.data(0,QtCore.Qt.ItemDataRole.UserRole)==active:
            assert item.background(0).color()==blue
            assert item.foreground(0).color()==QtGui.QColor('white')
        else:
            assert item.background(0).style()==QtCore.Qt.BrushStyle.NoBrush
            assert item.foreground(0).style()==QtCore.Qt.BrushStyle.NoBrush
        assert blue.name() in edit.styleSheet() and 'color: white' in edit.styleSheet()
    for column,field in ((RENDER_COLUMN,'render_enabled'),(COMP_COLUMN,'comp_enabled'),(PREVIEW_COLUMN,'preview_enabled')):
        panel.bulk_row.setCheckState(column,QtCore.Qt.CheckState.Unchecked);app.processEvents()
        assert not any(getattr(s,field) for s in h.load(root).shots)
        first.setCheckState(column,QtCore.Qt.CheckState.Checked);app.processEvents()
        assert getattr(h.load(root).shot(sid),field)
        assert sum(getattr(s,field) for s in h.load(root).shots)==1
        assert panel.bulk_row.checkState(column)==QtCore.Qt.CheckState.PartiallyChecked
        panel.table.horizontalScrollBar().setValue(panel.table.header().sectionPosition(column));app.processEvents()
        rect=panel.table.visualItemRect(panel.bulk_row)
        x=panel.table.header().sectionViewportPosition(column)+8
        QtTest.QTest.mouseClick(panel.table.viewport(),QtCore.Qt.MouseButton.LeftButton,pos=QtCore.QPoint(x,rect.center().y()))
        app.processEvents()
        assert all(getattr(s,field) for s in h.load(root).shots)
        assert panel.bulk_row.checkState(column)==QtCore.Qt.CheckState.Checked
    assert h.load(root).active==active
    # The new range column opens a dedicated modal editor through the table signal.
    from soulshot.ui import RenderRangeDialog
    shot=h.load(root).shot(sid)
    assert first.text(RENDER_RANGE_COLUMN)==f'{shot.render_range[0]}-{shot.render_range[1]}'
    unchanged=root.userData(h.DATA)
    def cancel_range():
        window=app.activeModalWidget()
        assert isinstance(window,RenderRangeDialog)
        assert window.full_render_range.isChecked() and not window.render_start.isEnabled()
        window.reject()
    QtCore.QTimer.singleShot(0,cancel_range)
    panel.table.itemDoubleClicked.emit(first,RENDER_RANGE_COLUMN)
    assert root.userData(h.DATA)==unchanged
    def save_partial_range():
        window=app.activeModalWidget();assert isinstance(window,RenderRangeDialog)
        window.full_render_range.setChecked(False)
        window.render_start.setValue(1021);window.render_end.setValue(1030)
        window.check_accept()
    with patch.object(h,'activate') as activate:
        panel.row_clicked(first,RENDER_RANGE_COLUMN)
        QtCore.QTimer.singleShot(0,save_partial_range)
        panel.table.itemDoubleClicked.emit(first,RENDER_RANGE_COLUMN)
        activate.assert_not_called()
    assert h.load(root).shot(sid).render_range==(1021,1030)
    assert first.text(RENDER_RANGE_COLUMN)=='1021-1030'
    assert h.tagged(root,'render:'+sid).parmTuple('f').value==(1021,1030,1)
    assert h.tagged(root,'comp_output:'+sid).parmTuple('f').value==(1021,1030,1)
    assert h.load(root).active==active
    assert first.text(1)==f'{shot.start}-{shot.end}'
    def restore_full_range():
        window=app.activeModalWidget();assert isinstance(window,RenderRangeDialog)
        assert not window.full_render_range.isChecked()
        assert window.render_start.value()==1021 and window.render_end.value()==1030
        window.full_render_range.setChecked(True);window.check_accept()
    QtCore.QTimer.singleShot(0,restore_full_range)
    panel.table.itemDoubleClicked.emit(first,RENDER_RANGE_COLUMN)
    assert h.load(root).shot(sid).render_start is None
    assert first.text(RENDER_RANGE_COLUMN)==f'{shot.full_range[0]}-{shot.full_range[1]}'
    with patch.object(QtWidgets.QInputDialog,'getMultiLineText',return_value=('A long note\nwith another line',True)):
        panel.edit_cell(first,NOTES_COLUMN)
    assert h.load(root).shot(sid).description=='A long note\nwith another line'
    assert first.text(NOTES_COLUMN)=='A long note with another line'
    assert first.toolTip(NOTES_COLUMN)=='A long note\nwith another line'
    with patch.object(QtWidgets.QInputDialog,'getMultiLineText',return_value=('discarded',False)):
        panel.edit_cell(first,NOTES_COLUMN)
    assert 'discarded' not in h.load(root).shot(sid).description
    panel.row_clicked(panel.bulk_row,0)
    panel.active.setCurrentIndex(1);app.processEvents()
    assert panel.table.topLevelItem(2).background(0).color()==blue
    assert panel.table.topLevelItem(1).background(0).style()==QtCore.Qt.BrushStyle.NoBrush
    panel.table.setCurrentItem(panel.table.topLevelItem(3))
    panel.row_clicked(panel.table.topLevelItem(3),0);app.processEvents()
    assert panel.table.topLevelItem(3).background(0).color()==blue
    assert panel.table.topLevelItem(2).background(0).style()==QtCore.Qt.BrushStyle.NoBrush
    assert panel.table.currentItem().data(0,QtCore.Qt.ItemDataRole.UserRole)==panel.active.currentData()
    panel.render_mode.setCurrentIndex(1);app.processEvents();assert panel.batch_mode()=='preview'
    panel.render_mode.setCurrentIndex(0);app.processEvents();assert panel.batch_mode()=='both'
    assert not hasattr(panel,'scope') and not hasattr(panel,'mode')
    labels=[w.text() for w in panel.tabs.widget(2).findChildren(QtWidgets.QLabel)]
    assert 'Shots to process' not in labels and 'Processing' not in labels
    # The highlighted row and obsolete saved scope must not restrict the queue.
    project=h.load(root)
    h.set_queue_flags(root,None,'render_enabled',False)
    h.set_queue_flags(root,None,'comp_enabled',False)
    h.set_queue_flags(root,None,'preview_enabled',False)
    h.set_queue_flags(root,[project.shots[0].id],'render_enabled',True)
    h.set_queue_flags(root,[project.shots[1].id],'comp_enabled',True)
    h.set_queue_flags(root,[project.shots[2].id],'preview_enabled',True)
    root.setUserData('soulshot.ui_batch_scope','0')
    panel.refresh()
    assert panel.batch_mode()=='both'
    assert panel.selection()==[project.shots[0].id,project.shots[1].id]
    with patch.object(batch,'rebuild',return_value=object()) as rebuild,patch.object(panel,'show_node'):
        panel.build_queue()
    rebuild.assert_called_once_with(root,None,'both')
    panel.render_mode.setCurrentIndex(1);app.processEvents()
    assert panel.selection()==[project.shots[2].id]
    with patch.object(batch,'rebuild',return_value=object()) as rebuild,patch.object(panel,'show_node'):
        panel.build_queue()
    rebuild.assert_called_once_with(root,None,'preview')
    panel.render_mode.setCurrentIndex(0);app.processEvents()
    queue=object()
    with patch.object(batch,'submit',return_value=queue),patch.object(panel,'show_node'),patch.object(QtWidgets.QMessageBox,'question',return_value=QtWidgets.QMessageBox.StandardButton.Yes):
        panel.submit()
    assert panel.preview_timer.isActive() and panel._final_job is queue
    with patch.object(batch,'progress',return_value=('Final failed: test worker error',False)):
        panel.preview_progress()
    assert panel.message.text()=='Final failed: test worker error'
    assert not panel.preview_timer.isActive() and panel._final_job is None
    assert len({panel.table.columnWidth(c) for c in (RENDER_COLUMN,COMP_COLUMN,PREVIEW_COLUMN)})==1
    from soulshot.ui import AOVDialog
    assert panel.project_aovs.parentWidget()==panel.tabs.widget(0)
    assert not any('AOV' in b.text() for b in panel.shot_controls.findChildren(QtWidgets.QPushButton))
    dialog=AOVDialog(panel,root)
    dialog.fields['albedo'].setChecked(True)
    dialog.primitives.setChecked(True);dialog.materials.setChecked(False)
    dialog.save();app.processEvents()
    assert h.load(root).global_aovs['albedo']
    from soulshot import aovs
    for shot in h.load(root).shots:
        assert h.tagged(root,'render_native:'+shot.id).parm('albedo').eval()==1
        assert aovs.crypto_state(root,shot.id)==(True,False)
    with patch('soulshot.ui.resolutions.installed',return_value=[('HD',1920,1080,1.0)]):
        editor=ShotDialog(panel,root,h.load(root).shots[0])
    assert not any('Cryptomatte' in c.text() for c in editor.findChildren(QtWidgets.QCheckBox))
    assert editor.full_render_range.isChecked()
    assert not editor.render_start.isEnabled()
    editor.duration.setValue(72)
    assert editor.value().render_range==(editor.start.value(),editor.start.value()+71)
    editor.full_render_range.setChecked(False)
    editor.render_start.setValue(editor.start.value()+20)
    editor.render_end.setValue(editor.start.value()+40)
    partial=editor.value();partial.validate()
    assert partial.render_range==(partial.start+20,partial.start+40)
    assert partial.duration==72
    editor.duration.setValue(80)
    assert editor.value().render_range==partial.render_range
    editor.full_render_range.setChecked(True)
    assert editor.value().render_start is None and editor.value().render_end is None
    assert editor.value().render_range==(editor.start.value(),editor.start.value()+79)
    editor.close();dialog.close()
    original=root.userData(h.DATA);legacy=h.load(root);legacy.global_aovs=None;h.save(root,legacy)
    before=root.userData(h.DATA)
    cancelled=AOVDialog(panel,root);cancelled.reject()
    assert root.userData(h.DATA)==before
    root.setUserData(h.DATA,original);panel.refresh();cancelled.close()

    with patch.object(panel.active,'clear',wraps=panel.active.clear) as clear:
        panel.refresh();panel.refresh();app.processEvents();assert not clear.called
    import types
    previous=Path('release_0175/SoulShot/python3.13libs/soulshot/radial.py')
    if previous.exists():
        old=types.ModuleType('soulshot.radial_previous')
        exec(compile(previous.read_text(),str(previous),'exec'),old.__dict__)
        labels=['Layout','Camera & Animation','Lighting','Shading','Rendering','Comp','Batch','Organize']
        before=old.NavigationPie(labels,panel);after=NavigationPie(labels,panel)
        for hovered in (-1,0,3,7):
            before.hovered=after.hovered=hovered;images=[]
            for widget in (before,after):
                img=QtGui.QImage(widget.size(),QtGui.QImage.Format.Format_ARGB32);img.fill(0)
                widget.render(img);images.append(img)
            assert images[0].pixelColor(164,60).alpha()>0
            assert images[0]==images[1]
        after.hovered=-1
        event=QtGui.QMouseEvent(QtCore.QEvent.Type.MouseMove,QtCore.QPointF(164,60),QtCore.Qt.MouseButton.NoButton,QtCore.Qt.MouseButton.NoButton,QtCore.Qt.KeyboardModifier.NoModifier)
        with patch.object(after,'update',wraps=after.update) as update:
            after.mouseMoveEvent(event);after.mouseMoveEvent(event);assert update.call_count==1
        before.close();after.close()

    from soulshot.asset_ui import CharacterDialog
    from soulshot.model import Character
    character=Character('Father','$ASSETS/Father.usd',rig_path='$RIGS/Father.bgeo.sc')
    char_dialog=CharacterDialog(panel,character,root)
    assert char_dialog.path.text()==character.path and char_dialog.rig_path.text()==character.rig_path
    assert char_dialog.value()==character
    char_dialog.rig_path.setText('$RIGS/new.bgeo.sc')
    assert char_dialog.value().rig_path=='$RIGS/new.bgeo.sc'
    assert char_dialog.value().path==character.path
    char_dialog.close()
    from soulshot.asset_ui import AssetFixDialog
    from soulshot import dependencies
    from dataclasses import replace as row_replace
    asset=dependencies.Asset('Set.usd','F:/Assets/Set.usd','F:/Assets/Set.usd','Missing','/stage/Set/filepath1','Houdini parameter',object(),True)
    readonly=row_replace(asset,source='/stage/ReadOnly/file',editable=False,reason='Parameter reference')
    page=panel.linked_assets_page
    page.rows=[asset,readonly];page.display()
    assert isinstance(page.table,QtWidgets.QListWidget)
    assert page.table.count()==2 and page.table.item(0).text()=='Set.usd'
    assert page.fix_button.isEnabled()
    dialog=AssetFixDialog(page,[asset,readonly]);dialog.show();app.processEvents()
    assert dialog.table.columnCount()==6
    dialog.paths[0].selectAll();assert dialog.paths[0].selectedText()==asset.original
    dialog.paths[1].selectAll();assert dialog.paths[1].selectedText()==readonly.original
    assert dialog.paths[1].isReadOnly()
    dialog.paths[0].setText('$ASSETS/Set.usd')
    with patch.object(dependencies,'apply') as apply:
        dialog.save();assert apply.call_args.args[0]==[(asset,'$ASSETS/Set.usd')]
    cancelled=AssetFixDialog(page,[asset]);cancelled.paths[0].setText('discarded')
    with patch.object(dependencies,'apply') as apply:
        cancelled.reject();assert not apply.called
    calls=[]
    def iterator(cancelled=lambda:False):
        calls.append(1);yield asset
    page.invalidate()
    with patch.object(dependencies,'collect_iter',side_effect=iterator),patch.object(page,'inspect') as inspect:
        page.ensure_scanned()
        for _ in range(5):app.processEvents()
        page.ensure_scanned();assert len(calls)==1
        page.scan()
        for _ in range(5):app.processEvents()
        assert len(calls)==2 and inspect.call_count==2
    dialog.close();cancelled.close()

    h.destroy_project(root);panel.refresh();app.processEvents()
    assert not h.projects() and not panel.maintenance.isEnabled() and not panel.table.isEnabled()
    panel.characters_page.refresh();panel.linked_assets_page.scan();app.processEvents()
    assert not errors,errors
    panel.close();app.processEvents()
    print('REAL QT CHECKS PASSED: plain HIP, removed section columns, bulk tri-state and per-shot overrides, editable multiline notes, queue modes and selection, return to plain HIP')
finally:
    fixture.doCleanups()
