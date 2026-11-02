# 0.18.8: submit-time render version checks

Only explicit Final Submit scans render outputs. Version planning does not cook USD stages, create nodes or load images. Each inspected sequence directory is scanned once, with nonempty-file metadata checks for expected frames and enabled products. No new startup/open/save/UI polling is added. Build and Preview retain their existing behavior.

# 0.18.4: failed-shot continuation

Adds one lightweight static, no-command Python Processor TOP after each eligible Final shot. It creates one in-process dependency item, not an additional worker/HIP load. Existing whole-shot ROP Fetch workers and preview rendering are unchanged. Organize reuses the completion nodes and existing enabled tasks. No polling or new UI controls were introduced.

# SoulShot 0.18.3 queue behavior

Final render/comp processing is deliberately serial across shots. This guarantees Shot List order and avoids simultaneous shot workers competing for GPU resources. Only enabled operations receive ROP Fetch nodes; per-shot finishing merges are removed. Each step remains one whole-shot work item. Checkbox changes reuse unchanged tasks and synchronize the queue once for a bulk edit; Organize remains idempotent. No render-speed benchmark is claimed.

## Earlier performance reports

# SoulShot 0.17.9 camera binding timing

Per shot selection, one immediate binding attempt and one 40 ms confirmation are normally scheduled. Camera assignment is skipped when cameraPath already matches. Only failed bindings/transient HOM errors retry, with at most five attempts total. The timers exist only for the latest explicit shot request; old requests cancel by identity. There is no continual viewport polling, forced stage traversal, forced camera edit-lock or additional save/load work.

## Earlier performance reports

# SoulShot 0.17.7: scene opening and saving

Compared against 0.17.6 with the same eight-shot fixture, native Houdini 22.0.459 HOM, Python 3.13 and an open real offscreen PySide6 panel. Both versions retain their node configurations, callbacks and UI. Measurements below have no profiler attached; load and plain-HIP figures are medians of three sequential local runs. These are local samples, not guarantees for other projects or machines.

| Operation | 0.17.6 | 0.17.7 |
| --- | ---: | ---: |
| Open eight-shot HIP, panel open | 8.30 s | 2.45 s |
| Clear that scene | 7.45 s | 1.74 s |
| Open plain HIP | 0.067 s | 0.063 s |
| Warm save samples, excluding first save | 0.331 / 0.312 s | 0.291 / 0.274 s |

The large open/clear difference is supported by callback profiling: the old boundary watcher repeatedly rebuilt wiring records while Houdini dismantled the previous graph. Across three unprofiled loads, graph.remember was called 498 times before the fix versus 9 afterward, including remaining normal events after restoration. A separate profiled run showed 489 repeated snapshots and millions of ownership/type queries during replacement. Profiling overhead is not used for the elapsed figures above.

Plain-HIP loading is unchanged within normal timing variation. Save samples vary, particularly the first save (1.14 / 1.29 s in these runs). No meaningful save-speed gain is claimed. SoulShot's HIP event callback returns immediately for BeforeSave/AfterSave: no graph scan, scene cook, synchronization, JSON reserialization or file traversal is performed for those events. Houdini itself still serializes managed nodes and embedded project metadata as part of saving the HIP.

## Implementation

- `houdini.scene_loading()` checks Houdini's live loading state and a BeforeClear/AfterClear guard. The guard also covers explicit File > New/clear operations.
- `graph` ignores intermediate rewires, deletions and creations during replacement. Ordinary artist edits still capture recovery information immediately.
- Context-option notifications, AOV synchronization and legacy pipeline toggles avoid evaluating a partially restored network. Deferred legacy pipeline work is invalidated before clear and checks the loading guard before execution.
- The AfterClear event nested within a load waits for AfterLoad. Cache/observer reset, context publishing, render observation and OBJ synchronization run against the complete scene once. One project inventory and one active-shot lookup are reused.
- Existing post-load work runs inside the construction guard, avoiding callback recursion and intermediate automatic cooks. The original Houdini update mode is restored in `finally`; this does not disable the final requested viewport refresh or change active-shot behavior.
- Render observation reads the validated cached project and writes tracking metadata only if it changed.
- No save-time work, new controls, automatic migrations, node replacements, topology changes or checkbox-paint changes were added.

## Validation and scope

241 standalone tests: 239 passed, two optional SDK checks skipped. Real Qt interaction checks passed. Native HOM with the real panel completed three actual save/load round trips: identical project JSON, identical persisted anchor repair snapshots, unchanged managed Solaris positions, preserved custom `$HIP` output and artist SOP node. A missing OBJ mirror was restored once on load; ordinary deletion and Organize still repaired a section boundary afterward. Actual clear/load of an uninitialized HIP remained usable and created no SoulShot project.

Native viewport rendering and GPU recooks are outside these offscreen timings. Houdini file I/O, native PDG teardown and asset-loading costs remain. This patch does not claim faster Karma/preview renders or Houdini application cold startup. Existing animation/camera synchronization and the safe CenteredChecks delegate are retained. No project migration is required.

## Previous 0.17.6 report

# SoulShot 0.17.6 performance report

Compared with 0.17.5 on the same eight-shot fixture using Houdini 22.0.459 / Python 3.13 and real offscreen PySide6. Times below are elapsed wall-clock measurements **without cProfile enabled**. They represent a local sample run, not statistically established or hardware-independent guarantees. Initialization and adding shots were measured once at each fixture size; repeated operations are divided by their repetition counts (3 Organize/TOP rebuilds, 24 switches, 50 refreshes/table paints and 200 radial paints).

| Operation | 0.17.5 ms/call | 0.17.6 ms/call | Reduction |
| --- | ---: | ---: | ---: |
| Initialize scene | 478.50 | 457.01 | 4% |
| Add eighth shot | 370.21 | 166.44 | 55% |
| Organize | 113.56 | 35.95 | 68% |
| Rebuild TOPs | 2021.57 | 1859.43 | 8% |
| Shot-switch bookkeeping | 2.26 | 1.32 | 41% |
| Open panel | 147.17 | 110.16 | 25% |
| Panel refresh + event processing | 12.03 | 5.24 | 56% |
| Shot table repaint | 2.23 | 1.44 | 35% |
| Radial menu repaint | 3.30 | 1.86 | 44% |

Panel opening improves about 25%; adding the eighth shot about 55%; Organize about 68%; panel refresh about 56%. Initial graph creation is roughly unchanged (0.48 to 0.46 seconds), dominated by native node/HDA setup. TOP rebuilds remain predominantly native deletion; the modest overall difference is not claimed as a significant TOP performance improvement. A separate line-level profile measured 1.855 of 1.959 seconds (about 95%) in Houdini's `tops.deleteItems`. Rebuild still replaces generated tasks, preserves custom nodes, and checks active/cancelling cooks.

Shot switching here measures state/context/OBJ-visibility bookkeeping in headless HOM; it excludes the interactive viewport recook/camera/display work. Qt paint results do not measure Solaris GPU drawing, full Karma/Vulkan rendering, HIP loading or Houdini application cold startup. Native node creation callbacks were retained. Runtime variation can be larger than the small initialization/TOP differences.

## Exact implementation changes

1. `ui.py`: one scene/project lookup per refresh, dropdown contents updated only for changes in shot identity/name/order, static item flags assigned at item creation. Existing cells, colors, spacing, selection, active-shot highlight and callbacks remain.
2. `graph.py`, `base.py`, `pipeline.py`: build one current connection/metadata map per membership operation and share it among sections. No persistent topology cache; later edits, undo and anchor repair use fresh connections.
3. `houdini.py`, `model.py`: private revision-validated read-only access for audited internal readers; public editable loads retain independent copies of all validated flat containers. JSON serialization traverses fields directly instead of deep-copying data that the JSON encoder only reads. Validation and serialized JSON are unchanged.
4. `houdini.py`: fast exact native type lookup with original fallback priority, and no pointless full parameter scan when no fallback labels exist. Native creation scripts still run.
5. `graph.py`: watcher registration inventories children once per registration pass instead of repeatedly retrieving the same child list. No observer or recovery behavior was removed.
6. `radial.py`: cache immutable sector geometry and skip update requests while hovering within one sector. Palette lookup and text drawing stay live; no new custom checkbox painter.
7. Audited read-only data uses in OBJ synchronization, TOP task construction/layout and USD output-layer generation avoid full editable project clones.

## Verification

- 233 standalone tests: 231 passed, 2 optional SDK skips.
- Real Qt interaction checks cover queue masters/overrides, notes, AOV controls, character fields, linked asset Fix, active-only highlight and six-pixel row spacing.
- Additional checks verify identical JSON against dataclasses.asdict(), independent editable fields, fresh topology after artist rewiring, one connectivity inventory per Organize/groups call, optional parameter behavior and namespace fallback priority.
- Unchanged dropdowns do not call clear(). Old/new radial painters compare pixel-for-pixel in four hover states; same-sector pointer motion requests one update instead of two.
- Native Houdini graph manifests match for 267 managed nodes: type, name, inputs, position and checked render/output parameter strings.
- Native character tests verify USD and rig aliases, real File SOP geometry loading, and shared Beauty/Cryptomatte USD product registration for two shot contexts.
- Safe CenteredChecks AST is identical to 0.17.5. AST, XML and ZIP integrity checks pass.
- No full Karma/preview image render or interactive desktop viewport benchmark was performed for this performance-only update.
