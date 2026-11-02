# SoulShot 0.19.4-alpha performance/selection validation

Date: 2026-10-31. Source: saved 0.19.3-alpha package.

- Full standalone suite: **362 tests run, 360 passed, 2 OpenUSD-dependent tests skipped; no failures/errors; verified test-process exit code 0**.
- Seventeen new event/work-count regressions cover 1,000 Karma flag events without scheduled updates; crypto selection versus actual bypass changes; concurrent edits to separate shots; redundant native events; stale/deferred callbacks after clear or node replacement; target-only quality adoption; unchanged native parameter writes; coalesced graph snapshots; stable watcher registration; pipeline selection flags; read-only notifications; no-op metadata saving; same-context activation; CPU parameter discovery caching; one metadata write for global Cryptomatte; one TOP synchronization when adding a shot; and unchanged Qt panel refreshes.
- Existing frame-range, version planner, output paths, configuration inheritance, AOV/Cryptomatte, COP configuration, migration, camera, character, graph preservation and failure tests remain passing.
- Compared saved 0.19.3 and patched code using the same eight-shot HOM-double fixture. Work counts are recorded in `tests/performance_work_counts.json`; reproduction script: `tests/benchmark_work_counts.py PACKAGE_DIRECTORY`. Timings from mock execution are intentionally not presented as native performance improvements.
- Python compilation and archive integrity checks passed.
- Houdini/hython is not installed. Native selection retention, UI latency, scene/asset cooking and real PDG/Karma/preview execution remain unverified. An optional read-only main-thread profiling script is provided in `tests/houdini_performance_profile.py`; it has not been run here.

Previous reports follow.

---

# SoulShot 0.19.3-alpha menu/category validation

Date: 2026-10-31. Source: the saved 0.19.2-alpha package.

- Full standalone suite: **345 tests, 343 passed, 2 skipped; no failures/errors and successful process exit**.
- Four additional regressions verify that output-management switches are excluded from the AOV catalog, native folder groups survive, section headers do not use skinned QToolButtons, the native ComboBox constructor is selected when available, and Scene Settings/Overrides preserve values and inheritance across collapse/reopen.
- Scene Settings and expanded Overrides were rendered and visually inspected with a dark Qt palette: literal ampersands, visible disclosure arrows, organized AOV groups, aligned override rows and no blank category squares.
- Python compilation passed. The native hou.qt.ComboBox branch is covered with a constructor double; the actual Houdini implementation and theme are not available here. No native Houdini render or COP image cook was performed.
- No metadata schema or render-network architecture change.

Previous reports follow.

---

# SoulShot 0.19.2-alpha initialization/menu validation

Date: 2026-10-31. Source: the saved 0.19.1-alpha package.

- Full standalone regression suite with HOM doubles and offscreen Qt: **341 tests run, 339 passed, 2 skipped; no failures/errors; process exited successfully**.
- Seven new tests cover initialization when File COP timing labels are missing, alternate native timing parameter names, ambiguous optional labels, temporary-interface cleanup on exceptions, selecting and applying AOVs before project initialization, exact literal heading text, Houdini resolution-menu entries/custom sizes, and native renderer labels/order.
- Initialization dialog rendered and visually inspected: selectable AOVs before initialization, installed-preset labels, correct Render engine field label, and a literal single ampersand in AOVs & Cryptomatte.
- Test-only widget teardown now explicitly deletes top-level dialogs and processes deferred deletes. The first offscreen run completed its assertions but failed during Qt shutdown; that run is not counted as a successful process. The final full run exits normally.
- Houdini 22.0.459/hython remains unavailable. The supplied traceback condition was reproduced through controlled missing-parameter tests; actual native initialization and COP image cooks are still unverified.
- Python compilation passed. No new addon dependencies or project-metadata migration.

Previous-release reports follow for historical context.

---

# SoulShot 0.19.1-alpha compositor validation

Date: 2026-10-30. Source: the saved SoulShot 0.19.0-alpha package.

- Full standalone suite: **334 tests discovered; 332 passed, 2 skipped; no failures/errors**. The skipped tests require OpenUSD.
- Python compilation: passed.
- Eight additional regressions cover live beauty/version references, custom Cryptomatte paths, automatic reader/selector creation, off/on reuse, raw Cryptomatte import settings, frame alignment, artist graph/output preservation, managed comp output after version advancement, and cleanup on unsupported selector creation. Assertions use the HOM doubles; they do not cook COP images.
- Houdini/hython is unavailable. No native COP cook, EXR/manifest read, matte selection, HIP reload or batch render was performed. `tests/houdini_compositor_checks.py` is supplied but unexecuted.

The earlier report below records the previous release's verification separately.

---

# SoulShot 0.19.0-alpha validation

Date: 2026-10-29. Source: SoulShot 0.18.9-alpha.

## Executed

- Python compilation of all addon and test modules: passed.
- Standalone regression suite with real PySide6/Qt in offscreen mode and the existing HOM test doubles: **326 tests discovered; 324 passed, 2 skipped; no failures/errors**.
- Added 13 focused tests covering dynamic per-property inheritance; 64/128/64 → 96/128/96 propagation to simulated native parameters; override removal; CPU/XPU parameter selection; resolution/pixel aspect; denoiser on/off; individual AOV/Cryptomatte overrides; sparse metadata round trips and snapshot isolation; legacy migration/idempotence; native-edit adoption; rollback; dormant TOP identity reuse; Scene Settings/Edit Shot/Add Shot Qt construction and toggle behavior.
- Existing version planner, render-range, preview-assembly, batch-error, graph-preservation, camera, character, path, migration and update regressions remain in the suite. Two existing USD-dependent checks were skipped because the native USD runtime is unavailable.
- Scene Settings and Edit Shot were rendered offscreen and their screenshots visually inspected for dialog bounds, scrollable content and accessible confirmation controls. This verifies Qt layout only, not Houdini's theme or native embedding.

Command, from the SoulShot directory:

```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=python3.13libs python3 -m unittest discover -s tests
python3 -m compileall -q .
```

The HOM doubles were expanded to model parameter menus, keyframes, CPU sample labels, Skip Existing Frames, FPS options and parameter enumeration. Existing assertions requiring disabled tasks to be destroyed were changed to verify retained node identities excluded from the active chain; this is intentional reuse behavior.

## Not executed

Houdini/hython, Karma CPU/XPU and husk are not installed in the build environment. No HIP was saved/reopened with Houdini, no native PDG job was cooked, and no Karma EXR was rendered or inspected. Compilation, mocked parameter assertions, portable JSON round trips and Qt tests do **not** establish those outcomes.

| Requested validation | Verified here | Still required in H22.0.459 |
| --- | --- | --- |
| A: New project | Construction and defaults through doubles; real Qt dialogs | Native node interfaces and TOP execution |
| B/C: Inheritance/removal | Resolver and simulated Karma parameter values | Actual Karma parameters and output |
| D: Resolution | Metadata, controls and simulated node tuples | Rendered EXR dimensions |
| E: Denoising | Sparse inheritance, native-menu adapter and toggle logic | CPU/XPU rendering and library/driver support |
| F: AOV/Crypto | Simulated native switches, override removal and existing product regressions | Rendered channels, manifests and ZIP compression |
| G: Save/reload | JSON serialization and isolated cache reloads | HIP save, close and reopen |
| H: Legacy project | Deterministic metadata adoption preserving simulated wiring | User HIP migration and custom native settings |
| I: Batch | Existing selection, range, version planner, failure and preview assembly tests | Final/Preview native submission and resume behavior |
| J: Repeated updates | Existing graph regressions and migration/idempotence tests | Repeated native updates and large-project responsiveness |

## Native follow-up

Run `tests/houdini_settings_checks.py` in a new HIP with an empty `/stage`. It creates a three-shot fixture and checks native settings without rendering. It refuses a nonempty stage and never clears a HIP. This script is included but **was not run here**. Complete the outstanding table checks before treating this alpha as production validated.

Native settings with expressions, animation or parameter references are not flattened to constants when a conflicting edit is requested. The edit fails with a compatibility error and rollback. Arbitrary animated render-setting overrides are outside the new static settings UI. Runtime CPU sample-label discovery and denoiser menus still require confirmation against the actual 22.0.459 interface.
