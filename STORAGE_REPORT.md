# SoulShot HIP storage audit

## What is persisted

- Project/scene name, UUID, schema/pipeline version, FPS, start frame, output root, resolution/aspect, renderer, active shot and global AOV/Cryptomatte settings.
- Shot UUID/name/output key, frame range, camera and optional OBJ source paths, Notes, resolution overrides, character assignments, queue/comp/preview flags, and legacy compatibility fields retained from older versions.
- Character UUIDs, USD paths and rig file paths.
- Managed-node ownership/role tags, boundary input/consumer records used for non-destructive IN/OUT repair, layout extents/origins, authored render-field tracking, migration/recovery reports and minimal UI choices.
- Normal Houdini serialization of generated camera, animation, LOP, ROP, COP and TOP nodes, including their parameters and any artist work stored inside those nodes. Explicit Update may retain bypassed legacy managed nodes for recovery.

SoulShot's Python project/node caches, widget objects, deferred requests and last-work-pane tracking are session memory. SoulShot does not explicitly stash geometry, hard-lock SOPs, embed external rig/USD/texture file bytes into JSON, or place rendered image/video bytes in metadata. External files are referenced by paths. Houdini and artist nodes can independently embed geometry, motion or asset definitions in the HIP.

## Measured native baseline

Read-only audit of an existing eight-shot fixture saved by Houdini 22.0.459:

| Item | Bytes |
| --- | ---: |
| Complete HIP | 3,240,616 (3.09 MiB) |
| Project JSON | 6,113 |
| All SoulShot userdata keys and values, including JSON | 52,334 |
| Largest individual metadata record: boundary wiring snapshot | 23,289 |

These are raw UTF-8 metadata payload sizes, not an exact account of compressed on-disk overhead. The complete HIP includes normal native generated nodes. This is a small fixture, not a measurement of the user's 300 MB file. No size reduction was attempted by deleting or modifying artist data.

## About a jump from 10 MB to 300 MB

The exact cause cannot be established without examining the saved HIPs. A nearly unchanged graph can still gain substantial embedded payload as animation or geometry is stored inside existing nodes. SideFX documents that SOP Stash data and CHOP stashed motion are stored with the node in the scene; locked File SOPs can embed their loaded geometry. These are possibilities to inspect, not a diagnosis of this project.

Compare the last small HIP and the first large HIP to identify which serialized node/asset sections grew. The archive table of contents can be listed without changing or extracting the file using Houdini's hcpio utility with -i -t -v -I <file>. The utility could not be executed in this sandbox because its native Windows process failed with DLL relocation error 623; no archive-section diagnosis is claimed. No automatic cleanup is performed.

References:
https://www.sidefx.com/docs/houdini/nodes/sop/stash.html
https://www.sidefx.com/docs/houdini/nodes/chop/stash.html
https://www.sidefx.com/docs/houdini/nodes/sop/file.html
https://www.sidefx.com/docs/houdini/ref/utils/hcpio.html
