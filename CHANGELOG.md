# SoulShot changelog


## 0.20.4-alpha

- Fixed shot-list checkbox enabling under bundled PySide builds: the delegate
  now stores integer check-state values in QVariant instead of Python enum
  objects. Mouse and Space toggles preserve checked/unchecked/mixed behavior.
- Both panel and Network Editor wheels now use the same output mapping:
  Layout, Camera & Animation, Lighting and Shading target their section terminal
  OUT nodes; Rendering targets RENDER_OUT; Comp targets WRITE_COMP; Batch targets
  ALL_SHOTS. Navigation selects/frames the destination and enables its display
  flag for preview. It does not cook render jobs or change render flags.
- Consolidated previous release-note files into this single CHANGELOG.md.
  Future changes will be appended here. Detailed performance audit reports remain
  separate because they contain evidence and measurements, not release history.

Validation: repeated off/on mouse clicks for all three individual queue columns
and the bulk row, integer QVariant/Space checks, both wheel invocation routes,
and destination display-flag coverage. Standalone Qt/mock-HOM tests do not
replace live Houdini validation.

Install: replace the installed folder and restart Houdini completely. No project
reset, reinitialization or network rebuild is required.


## 0.20.3-alpha

- Fixed disappearing wheel text under Houdini pixel-sized fonts. The old code
  interpreted a pointSizeF value of -1 as a tiny point size. Scaling now preserves
  the font's pixel/point sizing mode. The popup explicitly adopts its parent's
  font and polishes it before calculating geometry. The same sizing helper is
  used for headings and the center caption.
- Replaced native tab painting with minimal palette-driven painting to remove
  the residual host focus/base line below Scene. Existing tab mouse and keyboard
  interaction remains on QTabBar; selected tabs retain a background highlight.
- Replaced platform folder artwork with a simple monochromatic outline icon.
  Icon color is resolved from the active theme when painted, including disabled
  state; it does not retain the operating system's blue folder graphics.
- Character placeholders now read "Path to character USD file" and
  "Path to rig geometry file (optional)". Existing paths are untouched.

Validation: 458 tests run, 456 passed and 2 OpenUSD-dependent checks skipped.
New regression checks cover pixel-sized font scaling and live theme recoloring
of the folder icon. Offscreen light/dark panel, character dialog and wheel
previews were inspected. No live Houdini session was used.

Replace the installed folder and restart Houdini completely. No project reset
or network update is required.


## 0.20.2-alpha

Performance/reliability patch following 0.20.1. See
[the full audit](PERFORMANCE_AUDIT_0.20.2.md) for all 14 performance fixes,
subsystem coverage, reproducible before/after work counts and validation limits.

- Fixed the Add Shot ThemeBinding `applying` initialization error.
- Added left padding to shot names beside the active accent.
- Removed decorative tab/footer/hub lines and inherited underline/strikeout
  decorations from custom text painting.
- Replaced shot-list checkbox bevel/shadow painting with flat theme-aware checks.
- Reduced the wheel's size and content by approximately 10%.
- Reduced optional-role network traversal, project cloning, paint-time theme
  queries, event bursts, hidden polling, duration feedback work, list rebuilds,
  COP discovery, camera no-op writes, preset parsing, dependency filtering,
  discarded scans and retained modal windows.

Replace the installed folder and restart Houdini completely to remove old
callbacks and reload Python classes. No project reset, network rebuild or
reinitialization is required. Native Houdini 22 validation remains outstanding.


## 0.20.1-alpha

The navigation wheel now uses eight separate neutral slices with small gaps,
rounded corners, a recessed center hub and monochromatic vector icons. Content
is ordered icon, shortcut number, then section label. The eight actions and
their ordering are unchanged.

Hover/keyboard selection animates outward by 6 logical pixels at the reference
font scale over 110 ms with OutCubic easing. A theme-accented line appears only
on the selected slice's outer curved edge. The former slice returns to rest;
other slices remain stationary. Hit sectors ignore visual gaps and animation,
so the pop-out cannot cause hover flicker. Geometry is cached and animation
repaints only affected slice bounds. No scene nodes are rebuilt or cooked.

The wheel uses the existing shared UI palette resolver. All slices share one
neutral surface; text, icon, border, hover, hub, disabled and accent colors are
theme-derived. Highlight supplies the accent. The popup remains translucent
outside its painted pieces, allowing the Network Editor to remain visible.
The existing theme event/low-frequency refresh binding is reused in paint-only
mode; it does not apply an opaque root stylesheet or synchronize network boxes.

Network section colors, frames, shortcut registration, invocation, context
selection and navigation action implementations are unchanged. Mouse activation,
Escape, numbers 1-8 and arrow/Enter navigation remain available.

Replace the installed folder and restart Houdini. No project reset, Update or
Organize operation is needed.

Validation: real Qt offscreen tests cover equal slice fills, transparent corners
and gaps, outward animation and return, stable hit sectors, mouse activation,
numbers 1-8, arrows/Enter, Escape, theme updates without graph synchronization,
and outer-edge-only accent painting. Light and dark previews were inspected.
Standalone checks use mocked HOM, Python 3.14 and PySide6 6.12 on Windows;
in-host validation with Houdini 22 / bundled Python 3.13 remains outstanding.


## 0.20.0-alpha

### Interface

- Shared compact styling across the main panel, settings, overrides, character and linked-asset dialogs.
- Tab accent underlines, restrained rounded controls, collapsible section headers with small vector icons, compact browse buttons, and prominent confirmation/Submit actions.
- Section colors resolve from the active Houdini resources. Missing resources use the current Qt palette; fixed RGB theme fallbacks were removed, including Batch's former fixed slate.
- Window surfaces, borders, text, selection, buttons, disabled text and focus styling derive from the host palette. Custom text contrast derives from its actual background.
- Theme resources are checked at a low frequency while the window is visible, and palette/style events request an immediate refresh. No USD stages, render nodes or dependency scans are evaluated by the theme check.
- Section colors remain shared between solid radial segments and network frames. A detected theme change updates managed frame/label colors only; it does not organize or rebuild nodes.
- The shot list highlights the complete active row with a subtle theme tint and an accent marker. Queue checkboxes are centered, including their mouse targets.
- Character Edit/Remove controls are disabled without a selected row. Linked-asset actions sit above the results.
- Existing split table/sidebar architecture and pipeline actions are preserved.

### Shot workflow status

- Status column after Duration, with compact badges combining a symbol and text.
- Pending (circle), In Progress (pencil), Review (eye), Complete (check).
- Double-click a status cell to change it, or use Status in Add/Edit Shot.
- New shots default to Pending. Existing/custom labels, including Layout, are preserved; they are not silently migrated.
- Status is saved as existing shot metadata and is independent of render-job completion. Table status edits do not regenerate nodes or update render parameters.
- All-shots queue row has no aggregate workflow status because shots may have different creative states.

### Update

Replace the extracted SoulShot folder and restart Houdini to reload Python modules and callbacks. Keep existing HIP metadata; do not reset the project or initialize it again. No Update/Organize operation is required for the UI changes.

The existing 0.19.5 output rules are retained: beauty and other AOVs use DWAB, Cryptomatte uses separate ZIP output, and compositor output uses DWAB.

### Validation and limits

436 unittest cases ran: 434 passed, 2 skipped. This includes existing structural/render configuration regressions and new real Qt offscreen checks for status persistence, legacy labels, centered queue clicks, collapsing dialogs, and live palette changes without node identity changes. Two optional environment-dependent tests remain skipped.

Light/dark offscreen previews of the table, Scene Settings, Shot Details and Character dialog were generated and inspected. The harness uses a mocked Houdini scene, Python 3.14 and PySide6 6.12 on Windows. The supported host remains Houdini 22 / Python 3.13 / its bundled PySide6.

Not validated in a running Houdini 22 session: actual Houdini stylesheet interactions, runtime theme switching across installed custom schemes, live renderer output and a real TOP submission. These remain host checks, not claims of this standalone validation.

Native resource API: https://www.sidefx.com/docs/houdini/hom/hou/qt/getColor.html and https://www.sidefx.com/docs/houdini/hom/hou/ui/colorFromName.html


## 0.19.5-alpha

- Compositing EXR writers explicitly use DWAB.
- Beauty and its AOVs use DWAB on creation and output synchronization, including existing shots and Final submission. The final managed USD product layer also authors DWAB on Beauty; ZIP remains specific to the separate Cryptomatte render product. No stage traversal or cook is added.
- Radial navigation uses solid section fills without outlines, with black or white text selected for maximum sRGB contrast. Hover brightens the section fill and uses bold text, retaining contrast.
- Batch uses slate instead of black. The shared palette supplies radial fills, network frames and section labels. Existing frames refresh through panel refresh/Update.
- Repeated synchronization avoids rewriting unchanged compression settings.

Install by replacing the installed SoulShot files, restart Houdini, then run Update on the existing scene to synchronize managed outputs and frame colors. Subsequent Final submissions also synchronize output compression. Already rendered files are unchanged.

Validation: 364 standalone tests, 362 passed and 2 skipped (OpenUSD SDK unavailable). Includes correction of existing ZIP beauty/comp outputs, preservation of node identities, Cryptomatte separation, repeat-sync write counts and text contrast across section/hover colors. Radial popup rendered and visually inspected with offscreen Qt. Native Houdini nodes and rendered EXR headers still require verification in Houdini; the native compositor check includes the writer compression assertion.


## 0.19.4-alpha

### Selection problem

The old AOV watcher listened to `FlagChanged` on Karma nodes. Selection/current/display changes could queue a full shot update, and updating the active shot called `activate`, which selected the shot output. The nodes could retain their identities while repeatedly losing selection; actual continuous regeneration was not required to produce this behavior.

The watcher now registers only relevant Karma parameter events. Cryptomatte flag events are compared against the actual bypass state, so selection-only changes do nothing. Native AOV edits use a narrow metadata update rather than a full shot update. Render-only configuration edits do not run camera/OBJ synchronization, organize the graph or reactivate the shot. Duplicate context-option notifications do not reactivate an already-active shot.

### Other fixes

- Replaced the one global pending-AOV flag with per-project/per-shot pending changes. Multiple shots edited before a timer runs no longer lose edits. Only changed properties are adopted; untouched explicit overrides are retained.
- Bound each observer to its actual source and invalidated stale/deferred work on HIP clear/reload or managed-node replacement.
- Pipeline flag observers now schedule synchronization only for real bypass changes, not selection/display changes. Unchanged bypass states and metadata are not written again.
- Panel notifications are read-only. Unchanged panel data retains its table rows/selection/scroll state rather than cloning metadata and rewriting every cell. Observer registration no longer repeatedly walks the entire stage on each panel refresh.
- Bursts of native graph wiring events share a deferred recovery snapshot. Deletion boundaries still flush pending edits before their recovery record is frozen. Identical wiring records are not rewritten.
- Quality adoption and native rollback snapshots are restricted to the edited shot where applicable. CPU primary-sample discovery is cached by node session and cleared on HIP replacement. Native interface menus do not reread every AOV twice.
- Global Cryptomatte propagation prepares the legacy enabled state before saving, avoiding a separate full-project save for every shot.
- Unchanged Karma controls, resolution mode, camera values, native menu choices, render-settings links, ROP ranges, output tracking and bypass flags are reused without repeated writes.
- Removed overlapping TOP synchronization passes during checkbox updates, Final preparation and flat-shot creation. Removed the duplicate compositor pass in render-output synchronization. File COP timing discovers its parameter inventory once per pass.

See `PERFORMANCE_AUDIT_0.19.4.md` for the subsystem review and work-count evidence.

### Installation

Replace the installed SoulShot code and **restart Houdini**. Restarting is required to remove old callback registrations; merely reloading the panel does not replace callbacks already held by Houdini nodes. No project reset or data migration is required. This patch preserves per-shot render networks, creative branches, output naming, render ranges/versioning and the existing scheduling model.

362 standalone tests: 360 passed and 2 skipped. Native Houdini performance, selection retention and rendering still require verification. No claim is made that all possible scene-, renderer-, driver- or asset-specific performance problems have been eliminated.


## 0.19.3-alpha

The shared settings UI now fixes both Scene Settings and Edit Shot → Overrides.

- Uses `hou.qt.ComboBox` when available for dropdowns, rather than only placing Houdini menu contents in generic Qt combo boxes. Standalone tests retain a Qt fallback. FPS retains editable custom entry. Resolution presets still come from the installed Houdini FBres menu.
- Replaces the checkable QToolButton category control with a disclosure header that paints its arrow and literal text using the active font/palette. Houdini's checked-button stylesheet can no longer turn the arrow into a blank blue square. The entire header toggles its body and remains keyboard accessible.
- General, Timing, Karma and AOV sections use consistent disclosure headings. Per-shot Overrides uses the same widgets.
- Restores native AOV subcategories where folder information exists, with Common/Utility fallbacks for ungrouped supported outputs. Cryptomatte has its own subsection. Later AOV groups initially collapse to keep long lists compact.
- Excludes render-var/product import switches, product/per-LPE splitting, LPE-tag omission and OpenEXR channel-naming switches from the AOV-selection list. Existing saved values for these unrelated native controls are retained; this patch only removes them from the AOV picker.
- AOV rows show labeled checkboxes. Override rows retain independent Override toggles and inherited values; collapsing a group does not reset values or override flags.

Files: new `widgets.py`; shared dialogs in `ui.py` and `settings_ui.py`; native catalog/grouping in `aovs.py` and `settings_houdini.py`; regression tests in `test_settings_categories.py` plus the updated literal-header assertion.

Validation: 343 standalone tests passed, 2 OpenUSD-dependent tests skipped. Compilation and dark-palette Qt visual inspection passed. Native Houdini look/interaction is still unverified in this environment.

Replace the installed SoulShot code and restart Houdini before reopening the dialogs. No initialization reset, project recreation or data migration is required.

Native widget reference: https://www.sidefx.com/docs/houdini/hom/hou/qt/ComboBox.html


## 0.19.2-alpha

### Reported initialization failure

The previous compositor update treated File COP documentation headings as mandatory HOM parameter labels. The reported `Override Frame Range` lookup therefore aborted initialization in the user's Houdini build.

File COP timing now checks existing native parameter names and normalized labels. Missing or ambiguous optional timing controls do not raise the initialization-blocking compatibility error. A diagnostic is retained on the reader as `soulshot.comp_timing_warning`; the required file/output links and render-ROP range remain active. Cryptomatte's optional precision/linearization lookups use the same compatibility approach. Where an optional native timing control is unavailable, that control remains at its native value and still needs checking on the real node.

### AOV selection

The initialization dialog previously needed a shot's managed Karma node before displaying AOVs, so AOV selection was unavailable before initialization. The dialog now queries the installed Karma interface through a temporary, unconnected node. It reads supported AOVs and menu options, cleans up the node even on error, preserves existing display flags, restores update mode, and suppresses temporary undo entries where supported. Selecting AOVs before initialization writes the scene defaults and applies them to the first shot.

### Menus and headings

- Resolution choices now come from Houdini's installed `FBres` menu, including site/user presets and separators. Custom dimensions remain available; loading a custom size does not reset it. Pixel aspect remains independently configurable.
- Renderer and denoiser options/labels come from the installed Karma menu where enumerated. Existing compatible CPU/XPU tokens remain the fallback for older unenumerated interfaces.
- AOV options continue to be discovered from the installed Karma interface.
- The collapsible section title uses plain QLabel text next to its toggle, so `AOVs & Cryptomatte` displays one literal ampersand rather than escaped ampersands or a mnemonic. Clicking the title still toggles the section.
- Corrected a renderer-menu loop overwriting the Render engine field's label.

### Installation and validation

Replace the installed SoulShot code with this package and restart Houdini before retrying Initialize. No metadata migration or render-output naming change is introduced.

339 standalone tests passed, 2 were skipped; compilation and offscreen UI inspection passed. This is still an alpha: native Houdini initialization, real COP parameters and rendered EXR reading have not been verified in this environment.


## 0.19.1-alpha

- The existing beauty File COP follows the shot's actual Karma output parameter, including version changes, output-folder overrides and custom render locations. All AOV planes in that render EXR remain available through the existing reader.
- A shot with active primitive or material Cryptomatte receives a separate `READ_CRYPTO` File COP and a native `CRYPTOMATTE` selector. The reader references the actual Cryptomatte output, including custom output paths. It uses natural file precision and disables image linearization to preserve hash data.
- Readers use the shot's render range with matching source and timeline start frames, so a sequence beginning at frame 1001/1011 is not moved to frame 1. The comp ROP uses that same render interval.
- Disabling Cryptomatte retains and bypasses its managed branch. Re-enabling reuses it and preserves matte selections. No automatic matte selection is invented and the beauty processing chain is not rewired.
- Managed comp output paths remain synchronized with versioning and scene output changes. Explicit artist input/output paths and creative node wiring are retained. A version-planner ownership marker was added so advancing a version does not make a managed comp output appear artist-customized.
- Initialization, shot/settings updates, AOV/Cryptomatte changes, existing Scene Update and batch preparation synchronize the setup. Existing HIPs can run Scene → Update once to add missing branches. No UI controls or metadata-schema migration were added.

Main components: new `compositor.py`, `render_pipeline.py`, `houdini.py`, `aovs.py`, `render_versions.py`; focused regression tests and an optional native compositor check.

This extends the existing COP2 networks; it does not migrate them to Copernicus. Native Houdini node parameters and EXR/Cryptomatte image cooking still need testing in Houdini 22.0.459. `tests/houdini_compositor_checks.py` is included for an empty test HIP but has not been executed here.

Reference interfaces: [File COP](https://www.sidefx.com/docs/houdini/nodes/cop2/file.html), [Cryptomatte COP](https://www.sidefx.com/docs/houdini/nodes/cop2/cryptomatte.html).


## 0.19.0-alpha

Implemented against the supplied 0.18.9-alpha codebase. This is a code- and Qt-tested alpha, **not a Houdini-validated release**.

### Changes

- Scene Settings now contains General, Timing, Karma Render Settings, and AOVs & Cryptomatte in a scrollable dialog. Native AOV options and denoiser menu tokens are discovered from existing managed Karma nodes.
- Edit Shot retains name, timing, handles, render range, notes, and camera source. A collapsible Overrides section adds independent output-folder, engine, resolution, pixel-aspect, quality, denoising, AOV and Cryptomatte overrides. Inherited controls are disabled; unchecking an override displays the current scene default.
- Scene name edits preserve the project's ID and output key. Output expressions retain variables. Existing shot names, output-folder layout and version naming remain unchanged.
- FPS is read from the HIP and changed through Houdini's global timebase with `modify_frame_count=False`, `preserve_keyframes=True`, `preserve_frame_start=True`. Changing scene start sets the default origin for new shots; it does not rebase existing shots, baked animation or caches.
- A single pure resolver supplies effective settings to native Karma, USD fallback settings, output paths, preview resolution, configuration synchronization and batch preparation. Scene changes update affected render outputs without rebuilding layout/animation networks or TOPs.
- Removed Build TOPs, Show TOP network and the Shot panel's Navigate button. Removed the separate Edit AOVs button after consolidating those controls in Scene Settings. Existing radial/network navigation remains available.
- Final/Preview and shot selection remain. Submit Render is the primary action beside the mode selector.
- Final submission reuses canonical TOP tasks where possible. Disabled tasks remain available for reuse and are excluded from the selected dependency chain. Preview manifests and mode transitions retain their existing structural rebuild path. Existing serial/error-continuation behavior was retained, not introduced by this change.
- Submission synchronizes settings before path/version preparation. The render ROP continues to own the selected frame range. Native Skip Existing Frames protects existing products when resuming incomplete versions; complete versions still advance through the existing version planner.
- ACEScg and DWAB creation defaults, artist-custom color settings, and separate ZIP Cryptomatte products are preserved. Configuration editing does not recreate per-shot Karma nodes or introduce shared render chains.
- Native manual quality edits are adopted as sparse overrides before settings edits, Update and submission. Native AOV edits affect their shot rather than broadcasting to every shot.
- Added parameter rollback for configuration failures and guarded expression/reference-driven parameters against destructive replacement.

### Main files

| File in `python3.13libs/soulshot/` | Responsibility |
| --- | --- |
| `settings.py` (new) | Pure defaults, validation and effective-shot resolver |
| `settings_houdini.py` (new) | Native discovery, adoption/migration, incremental synchronization and rollback |
| `settings_ui.py` (new) | Shared property controls, resolution editor and override toggles |
| `model.py`, `config.py` | Sparse serialization, backward loading, isolated snapshots/imports and output resolution |
| `ui.py` | Scene/shot dialogs and simplified Batch/Shot controls |
| `houdini.py` | Resolved native/legacy USD settings, FPS initialization, shot edits and output synchronization |
| `aovs.py` | Individual AOV/Cryptomatte resolution and native-edit handling |
| `batch.py` | Final task reuse, submission synchronization and protection of existing frames |
| `preview.py` | Effective shot resolution and pixel aspect |
| `migrations.py` | Integration with existing Update |
| `render_settings.py` | Existing copy action integrated with overrides |

### Metadata migration

The existing project schema and portable-config envelope remain at version 1. An additive `settings_version` marker is 1 for new projects; missing markers load as 0. The scene stores quality defaults in `karma`; each shot stores only explicit `overrides` using property keys such as `karma.samples`, `aovs.hitN`, or `output_root`. Existing resolution fields remain readable.

Migration occurs before configuration editing, Update, AOV seeding or batch submission. It reads native parameters without cooking a USD stage. It uses the active shot as the quality baseline, otherwise the lowest existing shot ID. Existing scene engine/resolution/AOV metadata remains authoritative; native per-shot differences become overrides. Legacy duplicated values matching the baseline remain inherited. Current effective differences are prioritized over attempting to infer artistic intent.

The exact prior project metadata is retained once on the root as `soulshot.settings_migration_backup`. Migration preserves node wiring and color/compression parameters. Subsequent native-edit adoption compares with the last applied parameter snapshot. Reloaded shots retain dynamic inheritance because inherited quality values are not copied into every shot. A newer unknown settings marker is rejected rather than downgraded.

### Validation and remaining work

See `TEST_REPORT.md` for executed checks. Actual H22.0.459 node interfaces, Karma renders, output EXR dimensions/AOVs/color space/compression, HIP save/reload and native PDG cooking are **not verified here**. `tests/houdini_settings_checks.py` provides native parameter checks for a new empty HIP and leaves a three-shot fixture for further testing; it has not been executed here.

Denoiser menus indicate options supported by the installed node interface; they cannot prove driver/library availability. Actual denoising must be tested on the rendering machine. CPU sample lookup uses runtime labels and excludes outline controls; ambiguous or missing controls raise a compatibility error. Existing driven native properties are preserved; an incompatible requested edit reports the driver conflict instead of deleting it. The UI supports static configuration values, not animation of render-setting overrides.

Install into a separate extracted folder using `install.py` as before, then restart Houdini before background TOP jobs. Retain a copy of important HIP files while evaluating this alpha. Older addon builds do not understand the newly added metadata fields.

