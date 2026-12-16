# SoulShot

Multishot production workflow addon for **Houdini 22** (**Python 3.13** / **PySide6**) built around one scene per HIP file across **Solaris (`/stage`)**, **Karma**, **Copernicus/COP**, **Object (`/obj`)** workspaces, and **PDG / TOPs** with **Vulkan Flipbook** scene previews.

> Release history for prior alphas is consolidated in [CHANGELOG.md](CHANGELOG.md). Benchmark data and audit notes live in [PERFORMANCE.md](PERFORMANCE.md), [TEST_REPORT.md](TEST_REPORT.md), and [STORAGE_REPORT.md](STORAGE_REPORT.md).

---

## Requirements

- **Houdini 22** (Python 3.13, PySide6)
- **Karma** (XPU or CPU) / **USD Render ROP** for final rendering
- **FFmpeg** (optional, required only for H.264 MP4 preview assembly; Houdini's bundled FFmpeg is preferred with fallback to `ffmpeg` on `PATH`)

---

## Installation & Updating

### First-Time Install
1. Place or clone the `SoulShot` folder in your desired package location.
2. In Houdini 22, open the **Python Source Editor** and run `install.py` (select the `SoulShot` folder if prompted).
   - Writes `$HOUDINI_USER_PREF_DIR/packages/soul_shot.json` pointing `SOULSHOT_ROOT` to your folder.
   - Installs `python_panels/soulshot.pypanel` and registers scene callbacks, global viewport/network shortcuts, and the Viewport HUD.
3. Open a **Python Panel → Soul Shot** pane tab, then restart Houdini before submitting background TOP jobs.

### Updating Existing Installations
1. Replace or sync the installed `SoulShot` package folder and restart Houdini completely.
2. Open existing SoulShot HIP files and run **Scene tools → Update** (or **Organize** via `Alt+Q`) when upgrading from older pipeline revisions. Plain HIPs without SoulShot data remain completely untouched until initialized.

---

## Panel Overview

SoulShot docks as a split panel with a **10-column Shot List** on the left and a **4-tab sidebar** (`Scene`, `Shots`, `Batch`, `Characters`) on the right.

- **SoulStory-Aligned Dynamic Theme**: UI surfaces, pills, tabs, and dialogs follow SoulStory's `DESIGN.MD` v2.0 layout rules—featuring a 4-tier luminance ramp with subtle top-edge highlights, full-pill buttons/tabs/HUD, high-contrast inverted secondary CTA pills (`Scene settings...`, `Import / Update CSV...`), generous rounded cards/tables, and WCAG AA text contrast—while remaining dynamically derived from Houdini 22's active `QPalette` and Pluto highlight.

### Shot List Columns

| Column | Behavior |
| --- | --- |
| **Shot** | Shot name with active highlight bar. Click to activate the shot in your current context; double-click to open **Edit Shot**. |
| **Frames** | Cut frame range (`start-end`, or handle-extended range in tooltip). |
| **Render range** | Effective inclusive render frame range. Double-click to open the **Render Range** override editor. |
| **Duration** | Shot frame duration (`end = start + duration - 1`). |
| **Status** | Color-coded workflow pill (`Pending`, `In Progress`, `Review`, `Complete`, `Omitted`). Click for status menu or double-click to pick. Setting `Omitted` turns off Render/Comp/Preview queues and falls back the active shot while keeping nodes, inheritance links, and disk outputs intact. |
| **Description** | Compact single-line preview (full multiline text on hover). Double-click to open the multiline **Description** editor. |
| **Render queue** | Per-shot checkbox controlling inclusion in Final **Render** queue (`All shots` master row supports tri-state bulk toggling). |
| **Comp queue** | Per-shot checkbox controlling inclusion in Final **Comp** queue. |
| **Preview** | Per-shot checkbox controlling inclusion in **Preview** flipbook queue. |
| **Edit** | Opens the full **Shot Details** dialog (`ShotDialog`). |

### Sidebar Tabs

- **Scene**:
  - **Initialize SoulShot** (shown on uninitialized HIPs; starts with an empty shot list ready for **Add shot** or **Import / Update CSV...**) / **Scene settings...** (scene name, output root folder, FPS, default start frame, global Karma defaults, AOVs & Cryptomatte).
  - **Scene tools**: **Update** (migrates/repairs older graphs), **Export FBX cameras...**, **Validate scene**.
  - **Delete Project Data**: Removes SoulShot JSON metadata only while preserving all nodes, connections, and files on disk.
- **Shots**:
  - **Active shot** dropdown with `<` / `>` stepping buttons (stepping skips `Omitted` shots when active shots exist).
  - **Add shot**, **Import / Update CSV...**, **Restore section defaults...**, **Edit shot**, **Open output folder**, and a **Show omitted** toggle (shown when omitted shots exist).
- **Batch**:
  - **Render mode** (`Final` or `Preview`) and **Submit Render**.
  - Live status polling of active PDG jobs or preview video assembly manifests.
- **Characters**:
  - Central USD character & optional rig registry (**Add**, **Edit**, **Remove**).
  - Automatically converts file paths beneath active Houdini directory variables (`$HIP`, `$JOB`, custom project vars) into portable `$VARIABLE/...` paths and preserves expressions/tokens.
  - Assigns characters to shots via the scrollable **Include in Shots** checklist inside Add/Edit Character.

> All SoulShot dialogs support **Enter** to accept/save (including inside spinboxes and editable combo fields, and **Ctrl+Enter** in multiline Description editors) and **Esc** to close (closing open dropdown popups first).

---

## SoulStory CSV Shot-List Import

Use **Shots → Import / Update CSV...** to populate the active scene directly from a production CSV shot list (**1 CSV = 1 scene = 1 HIP**):

- **Formats & Encodings**: Reads UTF-8 (with or without BOM) and Windows-1252 CSVs with comma (`,`), semicolon (`;`), or tab delimiters.
- **Supported Columns**: Expects a shot number column (`Shot #` / `Shot`), plus optional `Frames` (frame duration), `Merged Parts` (e.g. `2A + 2B`), `Continuous`, `Description`, `Scene`, and `Scene Title` columns.
- **Shot Naming**: Formats SoulStory shot numbers to SoulShot conventions (`1` → `Shot_01_A`, `2A` → `Shot_02_A`, `12` → `Shot_12_A`).
- **Pre-Merged & Continuous Grouping**: Supports pre-merged timing CSVs (using `Merged Parts` and `Frames` directly) as well as legacy rows marked `Continuous = Yes`, which merge into a single Houdini shot (`Shot_02_A`), joining non-empty descriptions with line breaks (`\n`) and summing `Frames` if present.
- **Default Population**: New shots receive SoulShot defaults (`start = scene.start`, `duration` from `Frames` or `100` when absent/blank, `status = 'Pending'`, `render_enabled = True`, `comp_enabled = False`, `preview_enabled = True`).
- **Interactive Preview Dialog**: Displays target shot names, merged/source parts, frame durations (`Frames` with old `→` new diffs on updates), planned actions (`Create`, `Update`, or `Skip`), and descriptions (with `Current:` / `New:` diff tooltips on updates). Separate **Update durations** and **Update descriptions** toggles let you control what updates on existing shots without altering cameras, animation, lighting, overrides, or node networks. All additions and updates apply in one atomic undoable batch.

---

## Network Architecture

### Solaris (`/stage`)

SoulShot builds a flat, non-destructive Solaris pipeline anchored at `OUT_BASE_<scene>`, keeping custom artist nodes and manual wiring intact:

| Network Box | Contents per Shot / Global |
| --- | --- |
| **BASE** | Shared upstream `Layout`, `Lighting`, and `Shading` boundaries before shot branches. |
| **CHARACTERS** | Central registry `Reference 2.0` LOPs (`CHAR_<name>`) positioned above Base. |
| **PER SHOT LAYOUT** | `LAYOUT_IN` → `PRUNE` starter → assigned `CHARACTERS` merge & per-shot `REFERENCE` LOPs → `LAYOUT` OUT. |
| **CAMERA AND ANIMATION** | `CAMERA_ANIM_IN` → bypassed `FocusTarget` (`createxform`) → Shot Camera LOP (or optional `OBJ_CAMERA` scene import) → bypassed `AUTOFOCUS` wrangle → bypassed character `ANIMATION` sublayers → `ANIMATION_CACHE` → `CAMERA_ANIM` OUT. |
| **LIGHTING** | `LIGHTING_IN` → bypassed Spot / Area / Point light starters → `LIGHTING` OUT. |
| **SHADING** | `SHADING_IN` → `MATERIALS` library → `ASSIGN_MATERIALS` linker → `SHADING` OUT. |
| **RENDERING** | `RENDER_IN` → `KARMA_SETTINGS` → `BEAUTY_PRODUCT` → optional `CRYPTOMATTE` + `LINK_BEAUTY` / `LINK_OUTPUTS` → `RENDER_OUT` null & `RENDER` (`usdrender_rop`). |
| **COMPOSITING** | Per-shot `<shot>_COMP` network containing `<shot>_READ_RENDER`, optional bypassed `<shot>_READ_CRYPTO` + `<shot>_CRYPTOMATTE`, and `<shot>_WRITE_COMP` ROP. |
| **BATCH** / **PREVIEWS** | `BATCH_<scene>` (`topnet`) and `PREVIEW_<scene>` (`ropnet` containing Vulkan Flipbook ROPs). |

- **Boundaries & Organize**: `graph.organize()` and `sections` align vertical spines, preserve artist side branches horizontally relative to their anchors, repair missing boundaries from wire snapshots when safe, and scale network boxes and sticky labels using Houdini 22 theme colors.
- **Section Inheritance**: `Layout`, `Lighting`, and `Shading` support per-shot upstream inheritance through native Layer Breaks and stripped Merges without flattening USD in Python.

### Object Level (`/obj`)

Each shot is mirrored cleanly into `/obj` across two color-coordinated network boxes:

- **Cameras and Animation**:
  - Live `lopimportcam` camera (`/obj/<shot>`) or artist-linked `/obj` camera source
  - `Animation_<shot suffix>` Geometry OBJ (receives `RIG_<Character>` File SOPs when assigned characters define a rig path)
  - `Scene_<shot suffix>` Geometry OBJ (contains an unconfigured `IMPORT_SCENE` LOP Import SOP set to `Static` time sampling)
- **SoulShot Extras** *(grey)*:
  - `Extras_<shot suffix>` Geometry OBJ per shot for auxiliary geometry or FX simulations

Shot selection updates display flags strictly on managed SoulShot OBJ containers, preserving unrelated `/obj` nodes, render flags, bypass states, and internal SOP flags.

---

## Navigation, Context Awareness & HUD

- **Context-Aware Shot Switching**:
  - **Stage (Solaris)**: Inspects the currently displayed LOP node (supporting both SoulShot nodes and custom artist nodes wired inside any section) and activates the **OUT** node of that **same section** on the target shot (`Layout`, `Camera & Animation`, `Lighting`, `Shading`, or `Rendering`), rather than always jumping to `RENDER_OUT`.
  - **OBJ**: Updates OBJ shot visibility and frames the shot's camera / animation workspace.
  - **Comp**: Enters `<shot>_COMP` and frames `<shot>_WRITE_COMP`.
  - **Zoomed-In Panning**: Explicitly pans the active Network Editor view to the target node even when the graph is already zoomed in closely.
- **Viewport Camera Binding**: Binds the selected Scene Viewer viewport to the shot camera (re-verifying after stage display refreshes, cancelling stale requests on rapid switches).
- **Viewport HUD**: Transparent non-blocking glass-pill overlay (`surface_panel` + top-edge highlight) centered at the bottom of Scene Viewers displaying the active shot name, workflow status badge, cut/render frame range, and scene name with zero idle polling on plain HIPs.
- **Radial Wheels & Shortcuts**:
  - **`Alt+Q`** *(also `Shift+Q` inside panel)* — **Navigate** wheel: jump directly to `Layout`, `Camera & Animation`, `Lighting`, `Shading`, `Rendering`, `Comp`, `Batch`, or trigger `Organize`.
  - **`Alt+W`** — **Shot Control** wheel: `Look Through Camera`, `Next Shot`, `Add Shot`, `Edit Current Shot`, `Prev Shot`.
  - **`Alt+E`** — **Context** wheel: switch active Network Editor / Viewers between `OBJ`, `Stage`, and `Batch`.

---

## Output Paths, Versioning, Renaming & Batch Queue

### Output Layout & Karma Defaults

New Karma Render Settings nodes default to **Karma XPU**, `64` path-traced samples, Variance pixel oracle (`16` min samples, `0.1` variance), Denoising off, **ACEScg** output colorspace (`dooutputcs = 1`, `outputcs = ACEScg`), Beauty **DWAB** EXR compression, independent Cryptomatte **ZIP** EXR compression, and shared USD identities (`/Render/SoulShot/settings`, `/Render/Products/Beauty`, `/Render/Products/Crypto`).

| Output Type | Pattern |
| --- | --- |
| **Render Beauty** | `<output_root>/<scene_key>/<shot_key>/render/v###/<shot_key>_render.$F4.exr` |
| **Render Cryptomatte** | Matches Beauty path with `_crypto` before the frame token |
| **Compositing** | `<output_root>/<scene_key>/<shot_key>/comp/v###/<shot_key>_comp.$F4.exr` |
| **Vulkan Previews** | `<output_root>/<scene_key>/previews/v###/` (MP4 + manifest; manual flipbooks in `previews/manual/<shot_key>.$F4.png`) |

### Dynamic Scene & Shot Renaming

- Renaming the **scene** (`Scene Settings`) or changing `output_root` updates `project.key`, renames managed `OUT_BASE_<scene>`, `BATCH_<scene>`, and `PREVIEW_<scene>` containers (plus flat boxes/labels), and refreshes all shot Render, COP (`READ_RENDER` / `READ_CRYPTO`), Comp ROP (`WRITE_COMP`), Flipbook ROP, and TOP `roppath` parameters.
- Renaming a **shot** (`Edit Shot`) updates `shot.key`, renames managed stage/OBJ/comp/TOP nodes, updates camera prim paths, refreshes all render/COP/comp/preview output paths, and re-sorts the queue cleanly.

### Serial Batch Queue & Automatic Versioning

- Final TOPs form one sequential chain ordered naturally by shot number and suffix (`Shot 1 Render -> Shot 1 Comp -> Shot 1 DONE -> Shot 2 ... -> ALL_SHOTS`).
- `<Shot>_DONE` continuation boundaries let subsequent shots run even if an earlier shot fails, while failed work items and logs remain visible for inspection.
- Unchecked shots are retained as disconnected dormant tasks parked in a dedicated left column (`x = -2`) so disabled shots never bifurcate upstream outputs.
- **Evaluate Using: ROP Node Configuration** keeps each ROP Fetch driven directly by its target USD Render, Comp, or Flipbook ROP.
- **Submit Render** snapshots the HIP, inspects existing version folders on disk (advancing to the next `v###` only when the previous version contains non-empty files for every frame in the full range), and begins cooking. Preview mode renders inclusive cut ranges via Vulkan Flipbook ROPs and assembles a single scene H.264 MP4 when FFmpeg is available.

---

## Multi-PC Farm Rendering (HQueue, PDG Farm & Deadline)

SoulShot's **Batch → Target** selector lets you switch Final renders between **Local (Serial PDG)**, **HQueue (Direct Farm)**, **PDG Farm (HQueue TOP)**, and **Deadline (Farm)** while keeping Preview flipbooks strictly local.

- **`$VAR`-Portable Paths:** Snapshot HIPs and output paths preserve Houdini directory aliases (`$GDRIVE`, `$PROJECTS`, `$JOB`, `$HIP`) so each PC expands the same variable to its own local drive or synced Google Drive path at render time.
- **Cloud / Google Drive Sync Safety:** In **HQueue (Direct Farm)** mode, workers wait up to the configured **Cloud sync wait** timeout for the snapshot `.hip` and rendered source EXRs to finish syncing, create output folders on each worker's expanded path, and support **Comp group override** (e.g., pinning Comp to `home` or toggling **Render only on farm**) to avoid async sync races.
- **Settings Split:** Per-scene farm options (chunk size, client groups, priority, sync wait) are stored in the HIP; workstation paths (HQueue server URL, `$HQROOT`, shared `SoulShot` folder, `deadlinecommand`) stay local to each PC in `$HOUDINI_USER_PREF_DIR/soulshot_farm.json`.
- **Windows HQueue Tip:** Set the `HQueueClient` Windows Service **Log On** account to your Windows user (instead of `LocalSystem`) so workers inherit your drive variables, Google Drive mount, and Houdini packages. For remote studio PCs, connect via Tailscale and point **HQueue server URL** to `http://<tailscale-ip>:5000`.

---

## Development & Testing

Automated regression tests use Houdini 22's Python 3.13 interpreter, offscreen PySide6 (`QT_QPA_PLATFORM=offscreen`), and a mocked `hou` layer in `tests/`:

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
$env:PYTHONPATH = "F:\Houdini\SoulShot\python3.13libs;F:\Houdini\SoulShot\tests;D:\Houdini 22.0.466\python313\lib\site-packages-forced"
& "D:\Houdini 22.0.466\python313\python.exe" -B -c "import os, runpy, sys; os.add_dll_directory(r'D:\Houdini 22.0.466\bin'); sys.argv = ['unittest', 'discover', '-s', 'tests', '-p', 'test_*.py']; runpy.run_module('unittest', run_name='__main__')"
& "D:\Houdini 22.0.466\python313\python.exe" -B -c "import os, runpy; os.add_dll_directory(r'D:\Houdini 22.0.466\bin'); runpy.run_path(r'F:\Houdini\SoulShot\tests\qt_interaction.py', run_name='__main__')"
```

Because unit tests mock `hou`, always verify live Houdini viewport rendering, PDG worker execution, and Karma image output inside an interactive Houdini 22 session.
