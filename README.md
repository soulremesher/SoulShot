# SoulShot 0.20.4-alpha

Checkbox round-trip fixes and wheel OUT previews: see the [changelog](CHANGELOG.md).

Wheel text, tab focus-line and browse icon fixes: see [0.20.3 notes](CHANGELOG.md).

Performance audit, theme initialization fix and UI cleanup: see [0.20.2 notes](CHANGELOG.md) and [full audit](PERFORMANCE_AUDIT_0.20.2.md).

Monochromatic navigation wheel: see [0.20.1 notes](CHANGELOG.md).

Modern UI and workflow status badges: see [0.20.0 notes](CHANGELOG.md).
Replace the installed folder and restart Houdini. This UI update requires no scene reset or network rebuild.

Output compression: see [0.19.5 notes](CHANGELOG.md).

Performance and Karma deselection audit: see [0.19.4 notes](CHANGELOG.md) and [audit evidence](PERFORMANCE_AUDIT_0.19.4.md). Restart Houdini after replacing the code to remove callbacks registered by previous builds.

Scene Settings and Overrides menu/category repair: see [0.19.3 notes](CHANGELOG.md). Replace the installed code and restart Houdini to reload the shared UI widgets.

Initialization compatibility and native-menu fixes: see [0.19.2 notes](CHANGELOG.md). Replace the installed code and restart Houdini before retrying initialization.

Automatic compositor setup: beauty and Cryptomatte inputs follow shot outputs and versions. See [0.19.1 notes](CHANGELOG.md). For existing shots, use Scene → Update once to add the new managed Cryptomatte branch.

Scene-defaults/shot-overrides redesign: see [release notes](CHANGELOG.md) and [validation report](TEST_REPORT.md). This alpha has not been run in Houdini 22.0.459.

Houdini 22 / Python 3.13 / PySide6 multishot workflow for one scene per HIP.

## Install or update

Replace the installed SoulShot folder with the extracted folder and restart Houdini completely. For a first installation, run `install.py` in Houdini's Python Source Editor and select the extracted SoulShot folder. Open the Soul Shot Python Panel. Initialize only new scenes; in existing SoulShot scenes, run **Organize networks** once. No project reset or shot rebuild is required. Save a copy of your HIP before updating an alpha build.

## ACEScg image output defaults (0.18.9)

New per-shot Karma Render Settings nodes enable **Image Output > AOV Render Vars > Output Colorspace** and select **ACEScg**. The installed Houdini 22 parameters are `dooutputcs = 1` and `outputcs = ACEScg`; the native node authors `driver:parameters:husk:output_colorspace = ACEScg` on the Beauty RenderProduct. Source/working/display color configuration, image compression and other quality settings remain unchanged. The active OCIO configuration must provide ACEScg (or its older ACES - ACEScg naming).

For existing scenes, use **Scene > Update** after installing and restarting. Pipeline revision 5 upgrades only unconfigured old defaults (override off and blank color-space parameter); existing custom choices, expressions and parameter references are preserved. No color settings are migrated automatically on load. Previously rendered files are not converted.

Output Colorspace is an image setting rather than an AOV-selection checkbox. It is excluded from AOV discovery and synchronization so legacy AOV snapshots cannot switch off the new default. Existing AOV and Cryptomatte selection stays intact. No additional UI controls were introduced.

## Automatic final-render versions (0.18.8)

On **Submit**, SoulShot inspects each render-enabled shot independently:

- No output yet: start at v001 (or the currently configured version).
- Latest version incomplete or empty: continue using it.
- Latest version contains nonempty files for every frame of the full shot range, including handles: use the next version.
- Enabled Cryptomatte must also have every expected frame before a version is considered complete.

Completion uses the entire shot range, not only a temporary Render range interval. The interval still determines which frames this submission renders; SoulShot does not silently change it or automatically skip existing frames. An interrupted empty version is reused rather than producing another empty folder. Existing disk versions are discovered even when HIP version metadata is old. Completed versions are retained; files are never moved or deleted.

Beauty paths retain their variables, frame tokens, filenames and custom directory. Only the v001-style directory component changes. Managed Cryptomatte follows beauty automatically; managed comp output versions follow their source render version, while artist-custom comp output paths are preserved. Output paths without a version directory, or parameter expressions/references that cannot safely be rewritten, report an error instead of being silently changed.

Version selection happens on Submit, not Initialize, Organize, Build TOPs or project load. Native manual ROP cooking uses the current configured output. No new UI controls are required. Setup errors restore the previous paths/metadata; once workers may have started, the selected version remains available for retry. The completion check verifies expected nonempty files, not image integrity or artistic correctness. Preview versioning is unchanged.

## Shot List render range editor (0.18.7)

A **Render range** column sits immediately after **Frames** and displays each shot's effective inclusive interval. Double-click its cell to open a focused Start/End editor. **Use full shot range** is enabled by default; disable it to enter a partial interval, or enable it again to restore the complete shot range including handles. Existing custom intervals are preserved.

Saving updates the existing render and comp ROPs and refreshes the list. Cancel leaves the project unchanged. Editing this column does not activate another shot. Shot timing, notes, queue checkboxes and the normal Edit button retain their behavior. The same persisted range remains available in Shot Details. Restart Houdini after installing; no project update or reset is required. Submit a fresh batch after saving a new interval.

## Per-shot render frame range (0.18.6)

Shot Details now includes **Render frame range**. By default, **Use full shot range** follows the shot's complete duration and any configured handles. Disable it to enter inclusive Start/End values, such as 1051-1100 to finish an incomplete render. Re-enable it to restore the full range. Custom endpoints persist independently of shot timing, notes, resolution and naming changes.

The interval drives the shot's existing USD Render and comp output ROPs. Batch TOPs continue using ROP Node Configuration, so they follow those ROPs directly. Preview frame ranges, shot duration, timeline and playback remain based on the complete shot. Hover the Shot List Frames cell to see the shot and render intervals. Old project data defaults to full range without a migration or network rebuild. Saving a range change configures the existing ROPs; submit a fresh batch to use it in a new job snapshot.

## Use the target ROP configuration (0.18.5)

Generated Render, Comp and Preview ROP Fetch TOPs now use **Evaluate Using: ROP Node Configuration**. SoulShot no longer sets a separate TOP frame range or increment. The referenced USD Render, compositing or Flipbook ROP controls the operation. One work item still runs the complete ROP operation, preserving sequential shot order and failure continuation.

After installing and restarting, use Build TOPs or a fresh Submit to regenerate the queue with this setting. Existing target ROP parameters are preserved by queue creation.

## Continue after failed shots (0.18.4)

Final rendering stays sequential in Shot List order. Each shot ends with a small `<Shot>_DONE` TOP that waits for its enabled tasks to finish, including failures, before releasing the next shot. Render and comp remain separate ROP Fetch jobs with their existing frame ranges and output paths.

If a render fails, its own comp is blocked and the next enabled shot starts. If comp fails, the next enabled shot also starts. Failed work items and logs stay visible, and the existing batch status reports failures even when later shots complete. Cancelling the whole queue still stops it. Preview video assembly retains its strict success requirement.

Existing queues gain completion boundaries through Organize; Build TOPs or a fresh Submit also generates them. Existing enabled ROP Fetch nodes are reused during Organize/checkbox changes. No new controls or project reset are needed.

## Serial shot queue (0.18.3)

Final TOPs now follow the Shot List's natural numeric/suffix order in one direct chain: Shot 1 Render -> Shot 1 Comp -> Shot 2 Render -> Shot 2 Comp, omitting every unchecked step. A disabled shot creates no ROP Fetch tasks. One ALL_SHOTS output follows the final enabled task; redundant per-shot merges are removed. Nodes are arranged in one column, offset from the default scheduler.

Each task executes the complete shot frame range. Its next task waits for completion, so the next shot cannot start early. In 0.18.3, a failed upstream step prevented downstream execution; 0.18.4 adds the per-shot continuation behavior described above. Render-only and comp-only shots are supported; existing comp-only source-image validation remains in place.

Checkbox edits reconnect the chain, create only newly enabled tasks, remove only obsolete generated steps, and reuse the remaining tasks and their custom parameters. UI checkbox edits clear obsolete selected-shot/processing restrictions. Rename, insertion and Organize retain stable IDs and use the same order as the shot list. Repeated Organize is stable. Custom nodes/schedulers and retained programmatic job history are preserved; conflicting custom connections are reported instead of silently disconnected. Batch/section membership uses ownership/shot tags, not names or positions.

Replace the addon and restart Houdini. Click Build TOPs once to replace the old parallel queue; Submit also rebuilds it. Wait for or cancel an active cook before rebuilding. No scene reset or shot/animation rebuild is required. Preview keeps its existing serial workflow. No UI controls were added.

## Final batch execution and status (0.18.2)

Generated ROP Fetch tasks use explicit shot frame ranges and one work item for the entire shot. Final render/comp includes configured handles; Preview uses the cut range. This avoids launching/loading a separate HIP process for each frame and makes the intended whole-shot render-to-comp dependency explicit. The underlying USD Render ROP's renderer, samples, products, output paths and per-frame husk launch settings are retained.

Final submission now updates the existing status area with running/waiting/finished/failed job counts, the actual relevant task name and its log URI. State is queried once per second while the job runs. It does not cook nodes, traverse geometry, scan output folders or read log contents. Preview keeps its existing manifest-based progress. Failed/cancelled/incomplete jobs are distinguished; finished is the PDG job state, not independent proof that every expected EXR exists.

This package includes the simplified checkbox-driven Batch UI and stationary shot selection from 0.18.1. Replace the addon, restart Houdini, then submit a fresh batch to regenerate its task settings. No scene reset or migration is required. Existing running jobs are not altered.

A real PDG worker exported a two-frame USD shot successfully. Full Karma image rendering was not verified for this patch, and the reported ten-minute delay remains unconfirmed. No user project was saved, modified, or cleaned by this investigation.

## Checkbox-driven batch and stationary shot selection (0.18.1)

Batch contains only the Final/Preview rendering-mode selector and existing queue actions. Removed Shots to process and Processing selectors. Final Build/Submit uses each shot's Render/Comp flags; Preview uses Preview flags. Table highlighting and obsolete saved scope/processing choices do not restrict these actions. Legacy backend APIs for explicit subsets remain available for integrations; no existing submitted jobs are rewritten.

In Solaris, selecting a shot displays and selects its final composed RENDER_OUT LOP. In OBJ, selection updates the existing shot visibility flags and retains the current OBJ/SOP node selection. Shot selection never changes Network Editor PWD, pans, zooms, frames nodes, or schedules graph-framing callbacks. Camera binding, timeline updates and explicit Navigate/radial actions remain available.

Replace the addon and restart Houdini. No scene reset, migration or network rebuild is required for these UI changes. Existing TOP queues retain their configuration until the next Build/Submit.

## Context-aware shot preview (0.18.0)

Shot selection respects the current work context. In Solaris it displays/selects the camera-animation OUT and frames that output in the Network Editor. In OBJ/SOP animation it leaves Solaris display/current selection alone, selects the shot's Animation Geometry container when available (otherwise the imported camera), and frames the camera, animation and scene objects together at /obj. Internal SOP display/render flags and artist node contents are preserved.

The last clicked Network Editor or Scene Viewer supplies context on split desktops; a click directly over a work pane takes priority. With no recorded work pane, the visible Scene Viewer and then the Network Editor provide context. Camera binding is limited to viewers in that context. No floating editor, new tab, background polling or new project control is added.

Install and restart Houdini; no node migration or reinitialization is needed. See STORAGE_REPORT.md for the storage audit and limits of diagnosing a large HIP without the actual file.

## Viewport camera binding (0.17.9)

Shot selection now targets the viewer's selected viewport, rather than a mouse-hover viewport. OBJ/SOP camera binding uses GeometryViewportSettings.setCamera; Solaris retains the native USD camera-path setter. After assignment SoulShot verifies cameraPath(), then checks again on a later UI turn because a stage/display refresh can clear the binding after the first command.

Only an unsuccessful binding or a transient HOM error triggers another attempt: at most five attempts, 40 ms apart. A newer shot request invalidates every older retry. A binding that still fails is reported through Houdini's status area. There is no background camera polling, new menu, camera-menu pinning or forced camera-edit lock. No camera transform, animation or viewport tool state is changed.

The previous tests confirmed the passed camera identity but did not validate actual cameraPath readback. Updated stateful viewport tests cover an unbound look-through snapshot, late stage readiness, binding reset during refresh, exhausted retries, transient errors, existing correct bindings and rapid shot changes. Native camera/USD mappings and real Qt timers were checked again; the live desktop camera menu and GPU viewport remain untested in this environment.

Replace the addon and restart Houdini. No initialization reset, scene migration or node rebuild is required.

API references: https://www.sidefx.com/docs/houdini/hom/hou/GeometryViewport.html and https://www.sidefx.com/docs/houdini/hom/hou/GeometryViewportSettings.html .

## OBJ/SOP shot camera selection (0.17.8)

Shot activation now selects the shot's managed OBJ camera explicitly, including inside Animation Geometry/SOP/APEX workspaces. Previously, the normal Solaris-created camera was not selected in OBJ unless an external OBJ camera source had been configured, leaving the previous viewport camera active. Deferred requests now resolve the current shot data and cancel older requests, including rapid A-B-A switches.

The selected import is resolved by project and immutable shot ID, never camera-list index, visible name or shot order. Incorrect managed LOP/prim paths are repaired locally; duplicate identities or changed node types are reported instead of selecting an arbitrary camera. Missing imports are recreated and grouped without replacing animation workspaces. An external OBJ camera source remains the shot's Solaris input; viewport selection uses the composed shot's imported camera.

Replace the addon and restart Houdini; existing camera imports are synchronized when the HIP is reopened. No reset, project rebuild or migration is required. Native transform/focal-length checks and recorded viewport-selection calls passed; live desktop camera-menu appearance was not tested.

## Scene open/clear performance (0.17.7)

Suppress graph-repair, context-option and AOV/pipeline callbacks while Houdini is loading or clearing a HIP. Restore scene integration once at AfterLoad, rather than refreshing an intermediate empty scene at AfterClear during that load. Batch the existing camera synchronization under the construction guard and restore the previous Houdini update mode. Avoid writing unchanged render-tracking metadata. Save callbacks perform no SoulShot processing; the existing embedded JSON remains the source of truth.

On the local eight-shot fixture with a real offscreen Qt panel, median unprofiled load time was 8.30 s in 0.17.6 versus 2.45 s in 0.17.7. Plain HIP loads were approximately unchanged (0.06-0.07 s). No significant save-speed improvement is claimed. See PERFORMANCE.md for scope and limitations. No migration, reset, Organize or network rebuild is required for this fix; replace the addon and restart Houdini.

## Performance-only update (0.17.6)

Existing features, output paths, render settings, native initialization callbacks, graph layout and checkbox drawing are retained. No project migration or reinitialization is required.

- Panel refresh resolves the scene and editable project snapshot once, reuses the shot dropdown until its names/order change, and avoids reapplying static row flags.
- Organize shares one operation-local connection/ownership snapshot across shot and Base sections. The snapshot is discarded after that operation, so later artist rewiring and deleted-boundary repair still use live data.
- Internal read-only queries use the existing revision-validated project cache without allocating an editable copy. Editing APIs still return independent shot/character/list/dict snapshots. Flat schema containers are copied directly, and JSON serialization avoids redundant recursive copying while retaining validation and identical JSON.
- Native node creation resolves an exact first-choice type directly, retaining the existing namespace/version fallback. Missing optional parameters with no label alternatives no longer enumerate every native parameter.
- Boundary watcher registration reuses one child inventory per call. Live observers and recovery checks remain active.
- Radial paths are built once per menu geometry and reused. Moving inside the same sector no longer requests another repaint; native colors and rendered pixels are unchanged. The safe CenteredChecks delegate is unchanged.

See PERFORMANCE.md for measured results and validation limits. Rendering/USD composition/GPU workload itself was not accelerated by these code changes.

## Active shot and automatic character aliases (0.17.5)

Only the active shot's name cell receives the blue background and white text. Inactive names return to native table styling; Edit buttons retain their existing blue. The highlight follows dropdown and list activation. Existing row spacing and safe checkbox delegate are unchanged.

When saving a character, both USD Character and Rig paths are automatically shortened using matching Houdini variables. For example `F:/PROIECTE/2609_MuzeulOrasuluiNecunoscut/rigs/Father.bgeo.sc` becomes `$MON/rigs/Father.bgeo.sc` when MON points to that directory. The aliased strings are saved in project data and authored into the existing Reference LOP and per-shot Rig File SOPs.

Matching uses complete directory prefixes, chooses the longest match, and prefers custom project aliases over built-in aliases when their roots are equal. Windows/UNC matching ignores case; POSIX matching respects it. Existing variable paths, backtick expressions, and unmatched paths remain unchanged. Frame tokens in path suffixes are retained. No variables are created or changed, and existing scenes are not rewritten on load. Character Save performs the conversion; no extra controls or project reset are required.

## Shot spacing and character rigs (0.17.4)

Shot rows now include 3 pixels above and below their Edit button, keeping adjacent buttons 6 pixels apart. Native checkbox drawing and theme colors are unchanged.

Character settings expose **USD Character** and **Rig** paths, each with Browse. The USD field retains the existing Solaris references/sublayers. Rig is optional and accepts the geometry file containing your APEX rig (for example `$RIGS/Father.bgeo.sc`). Authored variables and expressions are preserved. Existing scenes without rig paths continue unchanged.

When a character with a Rig path is assigned to a shot, SoulShot adds `RIG_<CharacterName>` File SOP inside that shot's `Animation_01_A` Geometry OBJ. Each assigned character receives its own input, without automatic connections. Stable character/shot IDs prevent duplicates. Creation, character edits, Organize, Update and existing workspace synchronization reuse these inputs. Managed default path changes propagate; manually customized/animated/locked file paths are preserved and reported. Renaming a character updates its managed rig name without rebuilding animation. Artist node names that collide are kept, and the new managed node gets a unique name.

Removing a character assignment retains its rig input and all animation work. Clearing Rig does not delete or blank existing File SOPs. No animation SOP contents are cleared or rebuilt. Save character changes to add inputs to existing shots; project reinitialization is unnecessary.

## Theme and Linked Assets (0.17.3)

All SoulShot section accents now use the native Houdini 22 Colorful theme resources. Managed Solaris/OBJ frames, transparent section labels, radial-menu accents and shot-name/Edit colors share one definition. Standard controls and dialogs inherit Houdini's application style. Opening the panel refreshes existing managed frame colors without organizing or changing nodes. Checkbox drawing is unchanged.

Linked Assets shows only asset names in the sidebar. **Refresh** explicitly rebuilds the list; reopening the tab reuses its last scan. **Fix...** opens full details. Original paths are selectable QLineEdit fields, including read-only references. Edit individual paths or use the existing prefix replacement inside Fix; Save applies staged changes as one undoable operation, Cancel applies nothing. Read-only/animated/referenced paths stay protected.

Collection yields to Qt in short chunks, filters native parameters before reading values, includes arbitrary HDA/spare file pickers, and checks each resolved asset's availability once in the background. It does not cook stages or recursively open external USD files. File inputs using hardcoded absolute paths remain the scope; portable aliases and outputs remain excluded. Use Refresh after adding/removing/editing asset inputs.

## Project AOVs and common USD paths (0.17.0)

Replace the addon and restart Houdini. For an older HIP, select the shot whose AOV configuration should become the initial project-wide selection, then run **Scene > Update**. The active shot is the migration source; if unavailable, the first available shot is used. Known outdated managed Karma/Cryptomatte nodes are preserved as bypassed `_LEGACY` backups. Custom output strings, expressions, quality settings, animation and artist nodes are retained. Ambiguous customized USD identities are preserved and reported rather than silently overwritten.

**Edit AOVs...** is now in Scene, alongside Scene settings. The Shots tab and Edit Shot window no longer expose per-shot AOV/Cryptomatte controls. The existing disclosure sections and primitive/material Cryptomatte checkboxes now control every shot. New shots inherit the project selection automatically. Changes made to supported native AOV toggles while the panel observer is active propagate to the other shots. Copying render settings retains the project's AOV selection. Save is undo-grouped and restores metadata/parameters/wiring if synchronization fails; Cancel leaves configuration untouched.

The common managed USD identities are:

| USD object | Path |
| --- | --- |
| Render Settings | `/Render/SoulShot/settings` |
| Beauty Render Product | `/Render/Products/Beauty` |
| Cryptomatte Render Product | `/Render/Products/Crypto` |
| Karma Render Vars | `/Render/Vars/...` |
| Cryptomatte Render Vars | `/Render/Products/Vars/...` |

Each shot retains its own native rendering branch because cameras, frame ranges and filenames remain shot-specific. Those branches author the same USD identities in their respective composed stages; each USD Render ROP supplies its shot context and targets the shared Settings path. Beauty and Cryptomatte remain separate products/files. Existing beauty output locations and Cryptomatte's live beauty-path linkage are preserved. Beauty DWAB and independent Cryptomatte ZIP behavior remain unchanged. No additional global render-settings node or output directory is introduced.

Flipbook Dome Light Exposure now defaults to **2**. Existing previews receive that default once via Update/Organize; other established lighting options and subsequent manual exposure edits are preserved.

Global AOV selections are stored in the existing project JSON. Pipeline version is 4. Older shot cryptomatte fields remain for compatibility and are synchronized from project selection. New scenes already use the shared paths; existing scenes need Update to migrate their old USD identities.

## Shot list and plain-HIP behavior (0.16.8)

SoulShot initialization remains optional. In a HIP without SoulShot data, the panel shows Initialize and disables project-only tools; startup/load callbacks leave the ordinary OBJ and Solaris scene intact. Delayed camera and asset-panel callbacks are guarded after reset/file changes.

The shot list now contains Shot, Frames, Duration, Notes, Render queue, Comp queue, Preview and Edit. The Base/Layout/Animation/Lighting/Shading/Rendering checkbox columns are removed. Existing project metadata and node bypass states are preserved.

A non-selectable **All shots** row above the shot rows controls each queue independently. Checked means every shot is enabled, unchecked means none, and mixed means a subset. Toggle the master checkbox to enable/disable every shot, then change individual shot checkboxes freely. Bulk operations are undoable and coalesce queue updates into one operation.

Notes use the existing shot description field. The column shows a compact preview, its tooltip contains the full text, and double-clicking the Notes cell opens a multiline editor. The existing Edit shot dialog remains available. No new tabs or buttons are introduced.

Replace the addon and restart Houdini. No reinitialization or project data migration is required.

## Preview versioning and TOP build performance (0.16.7)

Build TOPs now constructs an unsubmitted graph only: it does not cook USD stages, probe FFmpeg, reserve a preview version, modify preview output paths or create output directories. Submit validates the current shot stages/cameras, prepares the snapshot and reserves exactly one new version for the run. Building before submitting no longer consumes an extra empty version. Existing historical empty directories are left intact.

Use the existing Batch **Submit** button to execute previews. An unsubmitted Preview graph has a clearly named guard task that reports this instruction if cooked directly; it prevents rendering into stale or completed output paths. The guard is replaced by the actual sequential render/assembly queue during Submit. Final rendering retains its existing controls and behavior.

TOP rebuilds now run under the existing construction/update suppression and remove old generated nodes with Houdini's batch deletion API. Custom nodes and schedulers remain protected. In a native eight-shot test, a Final queue rebuild improved from 0.804 s to 0.095 s; these are local sample timings, not a production-HIP guarantee.

Replace the addon and restart Houdini. No scene rebuild or data migration is required.

## Static scene import default (0.16.6)

New `Scene_*` Geometry workspaces create their `IMPORT_SCENE` LOP Import SOP with Time Sample set to **Static**. The LOP path and primitive selection remain unconfigured for the artist. Existing imports retain their current sampling mode during synchronization, Organize and Update. Replace the addon and restart Houdini; this default applies when new scene-import workspaces are created.

## Active-shot visibility (0.16.5)

Selecting a shot in the shot list or the Shots tab dropdown now shows that shot's managed OBJ camera, Scene Geometry and Animation Geometry, and hides the corresponding nodes for other shots. Only OBJ display flags are changed; unrelated OBJ nodes, render flags, bypass states and internal SOP display flags are untouched. Missing optional workspaces are skipped. Synchronization also applies the active shot's OBJ visibility to newly created/repaired workspaces.

In an interactive Houdini session, switching shots also sets the Solaris display flag and selection to that shot's Camera & Animation OUT null. Camera-view and frame-range switching continue as before. This supersedes the previous behavior of preserving the currently displayed Solaris node on shot selection. Network-editor context is not reset.

Replace the addon and restart Houdini. No scene rebuild is needed.

## Performance update (0.16.4)

Replace the addon and restart Houdini. No graph rebuild or data migration is required for these runtime optimizations.

- Project data is parsed and validated once per serialized revision. Every caller still receives an independent mutable snapshot. Raw metadata changes and undo revisions invalidate the cache; HIP changes clear it.
- A role lookup populates all available roles in one traversal. Managed-node discovery avoids scanning native locked HDA interiors. AOV observers gather their node targets in one pass instead of repeatedly scanning for absent Cryptomatte nodes.
- Navigation changes the editor's network only when necessary and selects the node once. The immediate/deferred framing behavior remains, preserving navigation across network contexts.
- OBJ synchronization reads project ownership once, and does not rewrite unchanged camera paths or names. Animation and Scene SOP contents remain artist-owned.
- Preview synchronization avoids unchanged metadata parameter writes. Preview progress uses PDG completion state, without checking every PNG on the UI thread.
- Boundary event handling no longer rescans callback registrations for ordinary wire and name changes; new-node events still install required watchers. Recovery snapshots remain synchronous.

Native eight-shot Qt/HOM benchmark in this environment: panel construction/show/events improved from 0.299 seconds to 0.117 seconds; 25 panel refreshes improved from 0.449 seconds to 0.141 seconds. These measurements exclude Houdini desktop/viewport startup and do not predict performance in a production HIP. Four-shot scene construction was effectively unchanged (1.09 versus 1.14 profiled seconds); native node creation dominates that operation. The original safe checkbox delegate remains unchanged.

## Scene-import geometry for animation (0.16.3)

Shots with an Animation OBJ now also receive a separate `Scene_<shot suffix>` Geometry OBJ, e.g. `/obj/Scene_01_A`. It contains an unconfigured LOP Import SOP named `IMPORT_SCENE`, connected to an `OUT` null with display/render flags. Select the stage and primitives yourself inside the import SOP. The geometry is not connected to the camera or Animation OBJ.

Camera, Animation and Scene objects are grouped in the same OBJ network box. Existing animated shots receive missing scene-import geometry through Update, Organize or HIP load. A retained Animation OBJ still qualifies after characters are removed. Stable shot IDs keep the Scene name synchronized. After initial creation, SoulShot never resets its import parameters, repairs its artist-edited internal wiring, or clears its SOP contents. The Scene OBJ is retained when its shot is removed.

Replace the addon, restart Houdini, and click **Scene > Update** for an existing scene. No new UI controls are added.

## Preview refinements (0.16.2)

Preview ROPs now have a compact **PREVIEWS** section next to **BATCH**. Their shared ROP network is no longer positioned beside Rendering. Organize and Update maintain this position.

Flipbooks default to Work Lights / Dome Light, with Work Light Shadows and Ambient Occlusion enabled, Use Ray Tracing disabled, and Denoise if Needed disabled. Existing preview nodes receive these settings once through Update or Organize; subsequent manual lighting edits are retained.

Once FFmpeg succeeds, the encoded frame count matches, and the MP4 is published, the generated PNGs and empty frames/assembly folders are removed from that run. Failed or interrupted runs keep their frames. The version's MP4, JSON manifest, ordered concat manifest and diagnostic logs remain. Cleanup never targets other versions or external directories; a cleanup problem is recorded without declaring the successfully created video a failed render.

Restart Houdini after replacing the addon, then use **Scene > Update** on an existing scene.

## OBJ cameras and animation workspaces (0.16.1)

Restart Houdini after replacing the addon. For existing scenes, use **Scene > Update**. Missing OBJ camera imports are also added when loading a SoulShot HIP. No new UI controls are introduced.

Each shot receives a native `/obj/<shot name>` LOP Import Camera (`lopimportcam`). It references the shot's Camera & Animation section OUT and assigned USD camera prim, including local autofocus and any optional OBJ-source camera opinions. This is a live Solaris reference, not a baked or independent camera. Existing OBJ-source selection rejects LOP-import cameras to prevent round-trip cycles.

A shot with at least one assigned character additionally gets one empty Geometry OBJ, `Animation_<shot suffix>`. Its initialization scripts are disabled so no default file SOP is inserted. Nothing is wired to the camera. Artist SOP contents are never cleared or rebuilt. Removing all characters or removing the shot preserves this animation container; removed-shot cameras are removed on reconciliation. There is no new shot-deletion UI.

The `SoulShot Cameras & Animation` network box uses the Solaris camera frame's color. Cameras and animation containers share ordered columns. Stable shot IDs keep names and associations synchronized through rename, Organize, Update and load. Conflicting user OBJ names receive Houdini's unique suffix rather than replacing unrelated nodes. Artist nodes and other boxes remain intact. Reset Project Data keeps OBJ nodes while removing their SoulShot metadata, consistent with its data-only behavior.

New managed character animation Sublayers use **Sublayer Files and Inputs**. Explicit Update applies that mode to existing `char_animation` nodes without changing file strings, input wires or multiparm order. Other Sublayers are untouched.

## Scene previews (0.16.0)

After replacing the addon and restarting Houdini, open existing HIPs and use **Scene > Update** once. Preview is enabled by default for new and older shots. Its shot-list checkbox is independent of Render and Comp.

In Batch, select shots as usual, choose **Rendering mode: Preview**, and use the existing Submit button. Final remains the default and retains Render + comp / Render only / Comp only. Preview renders each shot's inclusive cut range (without handles), sequentially through native Vulkan Flipbook ROPs, then assembles one H.264 MP4 at the project FPS. No Karma fallback occurs. Native TOP logs and cancellation remain available through Show TOP network. The existing panel message reports preview progress and the completed video path.

Outputs: `<render folder>/<scene key>/previews/v###/`. Each run writes `frames/<shot key>/`, `manifest.json`, `frames.ffconcat`, the scene video, and FFmpeg diagnostics. PNG folders are removed after successful video assembly. Mixed image sizes are normalized before encoding. Render paths retain their authored variables; a frozen run manifest records resolved file locations for workers. Final output paths/settings are unchanged.

Build TOPs creates an unsubmitted graph without reserving a version. Submit reserves one new version and saves the usual HIP snapshot. Prepared, failed and interrupted versions are never treated as successful, and version numbers are not reused. Completed runs cannot be recooked over their outputs: Submit again for a new version. Image sequences remain on disk only for incomplete or failed runs.

Flipbook ROPs are inside the shared `PREVIEW_<scene>` ROP network in the PREVIEWS section beside BATCH. They reference the shot's final LOP path and camera; they are not wired into LOP inputs. Initialize, Organize and explicit Update maintain these outputs without duplicating them. Existing quality settings on Karma nodes remain untouched by the preview migration.

Houdini's bundled FFmpeg is preferred, including its OpenH264 encoder; a compatible FFmpeg on PATH is used when the bundled binary is absent. A Vulkan-compatible GPU and a valid shot camera/stage are required. Shader support and preview appearance follow Houdini VK rather than Karma.

The checkbox delegate now uses only the user-supplied initStyleOption override. Custom checkbox painting and mouse handling have been removed.

## 0.15.4 fixes

- Removed the header-resize/table-maximum-width feedback callback. The sidebar starts at the native tab bar width; additional panel width goes to the shot list. The splitter remains adjustable.
- Network boxes are detached from their contents while resizing, including Base width normalization. Existing connections and parameters are preserved.
- Fully serial section chains, including artist nodes, align vertically. Branched sections retain the existing branch-aware placement.
- Organize disables old auto-fit behavior before placing section nodes, then rebuilds bounds from their final positions.

Initialization was tested with the actual Houdini 22.0.459 runtime and a real Qt panel. The reported hard crash was not reproduced, including with the prior release, so its underlying cause is not confirmed. If it persists, retain the Houdini crash log and Python console output for diagnosis.

## Earlier updates

### Houdini UI and shared section colors

Controls inherit Houdini's widget style and palette. Custom button backgrounds and borders have been removed; Edit remains bold and easy to click. The radial menu has transparent outer corners, native button/selection surfaces, and no shadow, glow or gradient. Section accents use muted Houdini theme resources. Colored square icons are removed. Headless tools use neutral colors if the Houdini palette is unavailable.

| Section | Palette color family |
| --- | --- |
| Layout | Gray |
| Camera & Animation | Blue |
| Lighting | Yellow |
| Shading | Purple |
| Rendering | Green |
| Comp | Red |
| Batch | Black |

Network frames and labels, shot-list section headers and radial-menu outlines share these colors. Base sections use the same mappings. Organize updates existing frames. Shift+Q opens navigation in the panel or a Network Editor. No new top-level Houdini menu is installed.

### Characters

The Characters tab stores each character's name and USD file once, with shot assignments beside it. Registry Reference LOPs live in a separate CHARACTERS frame and remain outside the Base and shot composition. Every assigned shot gets its own Reference LOP, linked to the registry file parameter, and a blank bypassed animation Sublayer before its animation Cache. No Fetch of a combined character stage is used.

Assets should have a default prim. A character receives a stable namespace such as `/Characters/Father`; animation layers should target that namespace. Renaming its visible registry name preserves the namespace so existing animation references remain valid. This feature does not export rigs or retarget animation.

Removing an assignment bypasses and retains its nodes and animation. Reassigning restores the previous intended bypass states. Removing a registry entry retains existing nodes, bypassed. Registry and assignment data are stored with the HIP.

### Linked Assets

The Linked Assets tab scans Houdini file parameters and references/textures authored inside external USD layers. It shows original and resolved paths, availability, source and referring parameter/layer. Safe direct parameters can be edited. Prefix replacement provides a preview before applying changes and preserves the text of variables and relative paths.

Expressions, animation, linked parameters and protected HDA parameters are read-only. External USD layer contents are always read-only: the scanner never saves or rewrites those files. Filesystem/USD inspection runs on demand when visiting the tab or pressing Refresh, not during ordinary panel refreshes. Stale results are discarded after a scene change.

Availability checks do not guarantee every frame/tile exists. Procedural or dynamically generated dependencies may not be discoverable. Use the normal Houdini parameter editor for complex expressions.

### Animation Cache and organization

Each shot has a standard enabled Cache LOP directly before its animation OUT. Organize adds missing caches to existing shots and preserves their artist nodes and settings. An artist Cache already at the output is respected. Cache relocation compares Houdini nodes by identity equality, avoiding wrapper-related self-connections.

Base frame width accounts for asymmetric branches and wide lighting arrangements. Repeated Organize keeps layout stable and preserves connections. Character registry nodes have their own frame, outside the shared pipeline.

### Karma and Cryptomatte

New shots use Karma XPU by default and receive these native settings once:

| Setting | Value |
| --- | --- |
| Path traced samples | 64 |
| Denoising | Off |
| Beauty EXR compression | DWAB |
| Pixel oracle | Variance |
| Minimum samples | 16 |
| Variance threshold | 0.1 |

Existing customized quality settings are not reset. Cryptomatte remains opt-in through the existing AOV editor; this update adds no extra controls and does not enable unwanted passes.

For `Shot_01_A`, both products share `/Render/Shot_01_A`:

- Beauty: `/Render/Products/Shot_01_A_Beauty`
- Cryptomatte: `/Render/Products/Shot_01_A_Crypto`

The USD Render ROP references that shared Render Settings prim. Cryptomatte uses Create Render Product and lossless ZIP compression, independently of beauty DWAB. Its filename follows the live beauty output in the same directory, adding `_crypto` before the frame component; for example `shot.$F4.exr` becomes `shot_crypto.$F4.exr`. Explicit custom output overrides are preserved. Renaming updates fields still owned by SoulShot while retaining immutable shot IDs and user overrides.

Native Restructure Scene Graph and Inline USD helpers handle the product name and relationship, without a Python LOP or editing the Karma HDA. The rename helper flattens the layer stack but retains external references and payloads. The final metadata layer preserves other products and Cryptomatte render variables. Batch rendering and comp continue to use the existing output architecture.

## Existing workflow

Shots are naturally sorted by number and alphabetical suffix. Shots include IN/OUT boundaries, a generated camera, bypassed focus helpers, bypassed Spot/Area/Point light presets, render settings, USD Render ROP and compositing network. Base Layout/Shading/Lighting remain upstream. Existing unrelated stage nodes are not automatically connected or removed.

Section checkboxes bypass only their section and restore each node's previous state. The Base switch is shared. Render/Comp queue flags control batching separately. Build TOPs replaces generated task streams; Organize includes the TOP network. Shot activation updates frame ranges and camera view without selecting a switch node. An OBJ camera can be selected in Edit Shot.

Delete Project Data removes SoulShot metadata while keeping nodes and files. It is a reset action, not an upgrade step.

## Validation limits

See TEST_REPORT.md. Automated graph, UI and actual OpenUSD composition checks pass. Final native Houdini cooking and Karma XPU output images could not be retested after the Windows runtime became unavailable. This remains an alpha build; successful GPU image renders are not claimed.

## 0.15.1 fixes

Character Add/Edit now includes Browse. Reference 2.0 uses the correct file-entry menu and primpath1, fixing valid-file imports. Rollback no longer raises errors for absent metadata. Character registry file patterns omitted by the native dependency inventory are included explicitly. Render and character browsers preserve an existing $VARIABLE prefix when choosing beneath that variable directory. Saved generated output parameters retain variable paths; resolution happens only when evaluating/rendering.

## 0.15.2: explicit project updates

Scene > Update migrates older flat-stage projects to the current pipeline revision. Projects store pipeline_version; legacy JSON defaults to revision zero. New projects start current. No destructive migration runs on HIP load.

Update repairs recoverable boundaries, adds missing Animation Caches and managed render-product helpers, and updates known obsolete render identities. Incompatible managed Karma/Cryptomatte nodes remain visible, bypassed, with _LEGACY names; replacements retain existing beauty outputs and custom quality values. Custom Cryptomatte output overrides are retained. Compatible nodes are reused. Unknown custom prim paths and disabled rendering are left alone and reported. Re-enable disabled render sections before migrating their render opinions. Old subnet architectures are reported instead of automatically flattened.

The operation checks composed USD products for each migrated shot, restores context options afterward, and is grouped for Houdini Undo. Validation failure rolls back graph edits and migration metadata. Reports appear in the existing panel message area. Repeated Update does not recreate completed replacements.

Characters now sit above the shared Base, centered on the Base/shot pipeline axis. Their backdrop dimensions determine the vertical gap; adding or removing entries and repeated Organize preserve stable placement.

## 0.15.3 targeted fixes

Organize computes backdrop bounds directly from final node positions and dimensions, with space for names, avoiding native fitAroundContents translations. Existing section membership and graph connections are preserved. Checkbox columns share one fixed width and native centered indicators. The sidebar receives spare horizontal space and the shot table stops growing beyond its actual columns.

Character shot assignments now live in the scrollable Include in Shots area in Add/Edit Character; the redundant main-tab assignment area is removed. Existing Save and Cancel behavior applies the edits together through the existing assignment logic.

Linked Assets isolates resolution failures per dependency, retains successful and read-only USD entries, and identifies failed assets with Scan error. Full diagnostics wrap and scroll in the existing message area, with tracebacks logged to the console. External USD files are never rewritten.


0.17.3 Linked Assets scope: lists hardcoded absolute asset-loading, cache and texture inputs across the HIP. Excludes outputs, directories, scripts, internal HDA resources, $variable paths and relative paths. Absolute frame sequences remain eligible. The linked list now stays at node inputs and does not recursively open external USD files. No asset parameter values are changed by scanning.
