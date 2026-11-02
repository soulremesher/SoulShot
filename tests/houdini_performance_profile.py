"""Optional main-thread native profiler, never installed or run automatically.

In Houdini's Python Source Editor, exec this file, then call start(20).
While profiling, select Karma, adjust AOVs, switch shots, or use the panel.
Does not edit nodes, parameters, metadata, selection or rendering state.
The requested capture writes profile files beside the HIP (or output_dir).
"""
from pathlib import Path
import cProfile
import io
import pstats
import time
import hou
from PySide6 import QtCore

_profile=None
_output=None


def start(seconds=20,output_dir=None):
    global _profile,_output
    if _profile is not None:raise RuntimeError('A profile is already running; call stop() first.')
    seconds=float(seconds)
    if seconds<=0 or seconds>300:raise ValueError('Choose a duration between 0 and 300 seconds.')
    directory=Path(output_dir) if output_dir is not None else Path(hou.expandString('$HIP'))
    directory.mkdir(parents=True,exist_ok=True)
    _output=directory/('SoulShot_profile_'+time.strftime('%Y%m%d_%H%M%S'))
    _profile=cProfile.Profile();_profile.enable()
    capture=_profile
    def finish():
        if _profile is capture:stop()
    QtCore.QTimer.singleShot(int(seconds*1000),finish)
    print('SoulShot profile running. Select Karma or reproduce the slow operation; call stop() to finish early.')


def stop():
    global _profile
    if _profile is None:return
    profile=_profile;_profile=None;profile.disable()
    profile.dump_stats(str(_output)+'.pstats')
    stream=io.StringIO()
    stream.write('SoulShot native main-thread profile. Profiler overhead is included; this does not measure GPU rendering.\n\n')
    pstats.Stats(profile,stream=stream).sort_stats('cumulative').print_stats('soulshot',100)
    path=Path(str(_output)+'.txt');path.write_text(stream.getvalue(),encoding='utf-8')
    print('Profile saved:',path)
    return str(path)
