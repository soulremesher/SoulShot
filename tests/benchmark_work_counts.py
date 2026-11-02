import sys,json,time
from pathlib import Path
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch
root=Path(sys.argv[1]).resolve()
sys.path[:0]=[str(root/'python3.13libs'),str(root/'tests')]
import test_adapters
from test_flat_graph import FlatGraphTests,Node,Parm
from soulshot import houdini as h,aovs,settings_houdini as sh
from soulshot.model import Shot
from PySide6 import QtCore
fixture=FlatGraphTests();fixture.setUp()
try:
 r=fixture.create()
 for i in range(2,9):h.add_shot(r,Shot(name=f'Shot_{i:02d}_A'))
 p=h.load(r);p.active=p.shots[0].id;h.save(r,p);target=p.shots[0]
 n=h.tagged(r,'render_native:'+target.id)
 callbacks={};pending=[];events=SimpleNamespace(ParmTupleChanged='parm',FlagChanged='flag')
 with patch.object(h.hou,'nodeEventType',events,create=True),patch.object(Node,'addEventCallback',lambda node,types,cb:callbacks.setdefault(node.sessionId(),[]).append((types,cb)),create=True),patch.object(QtCore.QTimer,'singleShot',side_effect=lambda ms,fn:pending.append(fn)):
  aovs.watch(r);h.activate.reset_mock()
  with patch.object(h,'update_shot',wraps=h.update_shot) as update:
   for _ in range(20):
    for types,callback in callbacks[n.sessionId()]:
     if events.FlagChanged in types:callback(node=n,event_type=events.FlagChanged)
    while pending:pending.pop(0)()
   flags=dict(shot_updates=update.call_count,activation_requests=h.activate.call_count)
 h.activate.reset_mock();start=time.perf_counter()
 with patch.object(sh,'snapshot',wraps=sh.snapshot) as snapshot:
  for i in range(20):h.update_shot(r,replace(h.load(r).shot(target.id),overrides={'karma.samples':96 if i%2 else 128}))
  quality=dict(native_snapshots=snapshot.call_count,activation_requests=h.activate.call_count,seconds=round(time.perf_counter()-start,4))
 writes=[];original=Parm.set
 def record(parm,value,**kwargs):
  if parm.owner==n:writes.append(parm.name())
  return original(parm,value,**kwargs)
 with patch.object(Parm,'set',record):
  for _ in range(20):h.update_output_parameters(r,h.load(r).shot(target.id))
 print(json.dumps(dict(package=str(root),fixture_shots=8,selection_events_20=flags,quality_edits_20=quality,unchanged_render_sync_20=dict(karma_parameter_writes=len(writes)))))
finally:fixture.doCleanups()
