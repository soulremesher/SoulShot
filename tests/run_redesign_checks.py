"""Run the current offscreen suite, including interaction and existing regressions.

Set PYTHONPATH to python3.13libs plus tests and use the host's PySide6.
Standalone Qt checks mock Houdini; they do not validate live HOM or rendering.
"""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import unittest
from pathlib import Path

if __name__=='__main__':
    suite=unittest.defaultTestLoader.discover(str(Path(__file__).parent),pattern='test_*.py')
    result=unittest.TextTestRunner(verbosity=1).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
