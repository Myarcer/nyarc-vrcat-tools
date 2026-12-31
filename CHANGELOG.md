# Changelog

All notable changes to NYARC VRCat Tools will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).


## v0.4.0 (2026-12-31)

### Skirt Bones (new)
* feat(skirt-bones): new section "Skirt Bones". Select a skirt mesh and click "Add Skirt Bones". The tool finds the pleat folds, adds one bone chain between two folds under a new bone `SkirtRoot`, and weights the skirt to the chains. A skirt without pleats gets chains spread evenly. For a VRChat PhysBone on `SkirtRoot`.
* The waistband keeps the body weights. Buttons and bows move with the cloth. Each vertex gets 4 bones at most. Options for the body shape key and for the skirt part of a dress.
* A second run replaces only the bones of the first run. The outfit's own bones stay.
* Tested on Blender 4.2.1 and 5.3.1 with own test skirts (knife pleats, box pleats, no pleats, dress). Not tested in VRChat.

### Bone Tools
* fix(apply-rest): Apply as Rest Pose has one exact path. "Continue Anyway" and "Apply as Rest (Flattened)" now do the same as Apply as Rest Pose, so the inherit scale popup is gone. Each skinned mesh and each shape key keeps its shape for every inherit scale mode.
* fix(apply-rest): meshes in collections that are off in viewports keep their shape. Before, they moved.
* fix(apply-rest): when Apply as Rest Pose cannot finish, the scene stays as it was. Before, some meshes could stay changed. A mesh that shares its mesh data with other objects now stops the apply with a message: make it single user first.
* change(presets): "Apply Precision Correction" is now "Apply as Rest Pose after Load". It keeps its job for diff presets: load the pose, then Apply as Rest Pose. It is now off by default, so a diff preset loads as a pose. Turn it on in "Diff Preset Options" below the Load button. The correction step is removed, because it moved finger bones to wrong places (up to 1.69 m on a test rig; now 0.026).
* change(diff-export): Armature Diff Export no longer writes `precision_data` and no longer has the "X/Z Scaling Analysis (WIP)" option. Old presets with `precision_data` still load.
* fix(pose-history): after the history reaches its 100-entry limit, new entries keep unique numbers, and the "Original Pose" entry stays. Before, two entries could get the same number and both disappeared.
* change(pose-history): reading the history no longer changes the hidden history mesh, so a panel redraw changes nothing in the file.

### Shape Key Transfer
* feat(shapekey-transfer): new option "Clipping Guard" in Transfer Options, off by default. After a transfer, it moves parts of the target out where the source pokes through. It works with Surface Deform, Robust Transfer and batch. "Gap" sets the smallest distance to keep. Parts that are inside the source at rest stay inside.
* The Clipping Guard checks one shape key at value 1.0. It does not check combinations of keys, and "Apply Smoothing" after it can bring clipping back. Use a source that has only the part under the target, for example only the tongue. With teeth and lips in the source, a wet layer can follow the wrong part.
* The Clipping Guard takes about 5 seconds per shape key for a body with 70,000 vertices and clothing with 20,000.
* fix(shapekey-transfer): Robust Transfer reads small triangles correctly. Before, a triangle with edges of about 1 mm or less, as in teeth, gave the movement of one corner only.
* fix(shapekey-transfer): Override keeps the place of the old key in the list, its slider range, mute, drivers and the key it is relative to. Before, a new key at the end of the list replaced it, and a key relative to another key got a wrong shape.
* fix(shapekey-transfer): Override no longer replaces the base key (the first key of the list). It stops with a message. Before, this changed the mesh itself.
* fix(shapekey-transfer): a single Robust Transfer with Override removes the vertex group of the replaced key, as batch does. Before, the old group made the new movement smaller.
* fix(shapekey-transfer): a transfer started in Edit Mode, Sculpt Mode or Pose Mode returns to that mode. Before, it ended in Object Mode with the warning "enum EDIT_MESH not found".
* fix(shapekey-transfer): when the Robust Transfer solve fails, the transfer stops with an error. Before, it made a shape key without movement and reported success.
* fix(shapekey-transfer): a Robust batch without scipy leaves no temporary modifiers on the meshes.
* fix(shapekey-transfer): only one timer at a time switches weight paint mode on or off. Before, each panel redraw could start one more timer.

### Clean Export
* fix(clean-export): when an export fails, the selection, the active object and all names come back.
* fix(clean-export): meshes outside the view layer are left out of the FBX, and a warning names them. Before, the export left them out without a message. An armature outside the view layer stops the export with an error.

### All Tools
* fix: an update in a running Blender loads all new code. Before, Clean Export could keep the old code until a restart.
* change(ui): the main panel footer "Add new tools by creating modules/" is removed.
* change: the addon writes no debug text to the system console.
* Internal: the code went from 22,411 to 9,047 lines and from 91 to 32 files, with strict type checks. Tested on Blender 4.2.1 and 5.3.0.

## v0.3.2 (2026-12-04)

### Clean Export
* fix(clean-export): Export Clean FBX now puts the material textures into the FBX file, as CATS does. In Unity, "Extract Textures" on the model gets them, so a manual export of each image is not necessary. Before, the textures were not in the file: the export asked for embedded textures, but Blender embeds them only in "Copy" path mode, and the export used "Auto".
* feat(clean-export): when a texture cannot go into the FBX as you see it in Blender, the export shows a warning with its name. This is an image that has no file and is not packed, or an image with unsaved paint. Save or pack the image, then export again.
* Tested on Blender 4.2.1 and 5.3.0 with a packed image and an image file on disk.

## v0.3.1 (2026-12-04)

### Bone Tools
* feat(pose-history): the save preset button of each Pose History entry now opens a menu with 3 directions. "Historical to Current Rest Pose" is the old export. "Current Rest Pose to Historical" gives a preset that does the same as Load of that entry. "Only This Pose" saves only the pose that this Apply as Rest Pose step applied, without later steps. The name dialog shows the direction and a default name for it.
* change(presets): the save button in Transform Presets is now "Save Current Pose as Preset".

### All Tools
* feat(ui): new Quick Access armature picker at the top of the panel. Pose Mode Bone Editor and Clean Export use this armature and have no own picker. Armature Diff Export keeps its two pickers because it compares two armatures.
* change(ui): Clean Export is now directly under Pose Mode Bone Editor. "Export Clean FBX" and "Export Scene" are side by side, Export Clean FBX first, with their info lines under the buttons.
* change(ui): armature and mesh pickers show only objects that are visible in the current view layer. Objects in excluded or hidden collections, hidden objects and objects of other scenes are not in the list. This applies to Pose Mode Bone Editor, Armature Diff Export, Clean FBX Export and Shape Key Transfer.

### Details & Companion Tools
* change(details): Recommended Companion Tools starts with CATS Blender Plugin (NeoNeko), then VRM Import/Export. CATS shows that it is end of life: its final release 5.3.1.0 supports Blender 5.2 LTS and 5.3. Each tool name is a button that opens its page. Original CATS and Avatar Toolkit are in a closed "Deprecated" sub-section. "Available Modules" is removed from Details.

### Shape Key Transfer
* change(shapekey-transfer): Multi-Target Mode is on by default.
* fix(shapekey-transfer): Target Meshes has only one plus button, next to the empty field. The second plus button in the header did the same thing.
* fix(presets): Transform Presets list now updates by itself. New presets from Save, Export Armature Diff, Export Pose History to Preset and Merge show at once. Files that you add to, delete from or rename in the presets folder outside Blender show in 1 second. The list is also full after a .blend file loads, so no click on refresh is necessary. The selected preset stays selected when the list changes.
* fix(presets): a saved preset no longer loads with an offset that grows down the chain (lower leg, lower arm, hands, toes). Save Preset, Export Pose History to Preset and "Apply as Rest (Flattened)" now calculate each bone with Blender's own bone math, so all inherit scale modes and non-uniform scale give the same pose as before the save. On a test avatar, the largest error went from 1.33 cm to 0.0001 cm. Old presets load as before.
* change(presets): when a parent bone has non-uniform scale, a child bone can get shear. A preset cannot store shear, so that bone keeps its own inherit scale mode in the preset. On load, the target bone gets that mode, not NONE.
* fix(pose-history): Load of a history entry uses the inherit scale modes that were saved with it. On a test avatar, the largest mesh error went from 1.22 cm to 0.33 cm. Some error stays, because history entries store a simpler form of the pose than presets.
* fix(pose-history): rename of a pose to a name with "_P" (for example "Pose 2") no longer fails and hides the entry. Entries that were hidden this way show again.

## v0.3.0 (2026-11-28)

### Compatibility
* Tested on Blender 5.2.5 LTS and Blender 4.2.1 LTS with headless test runs of each tool.
* fix(apply-rest): "Apply as Rest (Flattened)" was only tool that failed on Blender 5.x and not on 4.2. See Bone Tools.

### Mirror Flip
* feat(mirror-flip): new button "Flip Selected Bones" flips bones without mesh. Select one or more bones in Edit Mode or Pose Mode, then click it. Missing bones on opposite side are made. Existing ones move to exact mirror place. "Include Child Bones" flips whole chains from their root bone. "Overwrite Existing" off makes only missing bones.
* fix(mirror-flip): "Bones Only" stopped each time with "detect_axis_from_selection() takes 0 positional arguments". Before that error it also applied armature object scale, which damaged cm rigs (object scale 0.01).
* fix(mirror-flip): side names now flip correctly for more rig styles. Examples: `Breast_L.001`, `Hair_side_L1`, `Ear_L.002_end`, `EarL_2`, `l_Hair_ribbon_1.003`, `Thumb Proximal.L`, `LeftEye`, `J_Bip_L_UpperArm`, `mixamorig:LeftArm`. Before, `Breast_L.001` became `Breast_L.001.L`, `LeftEye` became `Righteye` and `Thumb Proximal.L` became `Thumb Proximal.r`.
* fix(mirror-flip): names without side get side of their place. Mirror of `Ribbon` on left side is `Ribbon.R`. Before, each new bone and mesh got `.L`, also on right side.
* fix(mirror-flip): "Flip to Other Side" now uses bones that exist on opposite side. Before, earring on `Ear_L.002` got new bone `Ear_L.002.L` although `Ear_R.002` existed. When rig names both sides differently (`LaceL_A00_L` and `LaceA00_R`), bone at mirror place is used.
* fix(mirror-flip): mirror plane goes through armature origin. Avatars away from world origin now flip across their own middle. Mesh copy keeps custom normals and shape keys, and gets no negative scale.
* fix(mirror-flip): new bones keep bone roll, deform flag, inherit scale and bone collections of their source bone. Hidden armatures work.
* change(mirror-flip): options "Manual Mode", "Manual Direction", "Apply transforms" and "Auto-rename" are removed. Manual mode had no effect on "Flip to Other Side" and failed on "Mesh Only". Flips no longer change object transforms, and names always get correct side.

### Bone Tools
* fix(apply-rest): "Apply as Rest (Flattened)" works on Blender 5.x. Before, it stopped with `'Bone' object has no attribute 'select'` after meshes were baked, so avatar deformed two times.
* fix(bone-transforms): Load Preset, Reset & Stop and Pose History Revert work from Edit Mode, and from Pose Mode on another armature. Before, they stopped with `select_all.poll() failed, context is incorrect`.
* fix(bone-transforms): Reset & Stop and Revert also reset hidden bones and bones in hidden bone collections.
* fix(pose-history): "Disable & Delete" removes stored history. Before, it reported "no stored data found" and kept all entries.
* fix(pose-history): panel shows "Pose history detected, refreshing..." again when stored history exists and entries do not load.
* fix(apply-rest): options popup no longer puts you into Object Mode on each redraw.
* fix(clean-export): removed "Return to Original Scene" button. Its operator did not exist, so button did nothing.

### Shape Key Transfer
* fix(shapekey-transfer): target with Mirror modifier gets correct shape key. Before, new key had no movement.
* fix(shapekey-transfer): pose of rig, Displace or Shrinkwrap offsets, and target keys that are on no longer go into new shape key.
* fix(shapekey-transfer): failed Surface Deform bind gives error message. Before, transfer reported success and wrote empty key.
* fix(shapekey-transfer): Override keeps old key when transfer fails.
* fix(shapekey-transfer): clear message for objects in excluded collections. Batch transfer skips such targets and continues with others.
* fix(shapekey-transfer): pre-processing leaves no orphan mesh.
* fix(live-sync): "Toggle Live Sync" no longer removes sync handler, so panel checkbox continues to work.
* fix(robust-transfer): Robust Transfer reads target mesh without modifiers. Before, Mirror modifier caused crash and posed rig found no matches.
* fix(robust-transfer): Robust Transfer uses "Relative To" key and vertex group of source key.

### Bug Fixes
* fix(clean-export): a cm rig (FBX from Unity, object scale 0.01) now arrives in Unity with its armature and meshes at scale 1. Before, Clean FBX always used the CATS scale setting, and Unity got the armature at scale 0.01. Pumkin's Avatar Tools then showed "Armature Scales on the selected Avatars do not match", and Modular Avatar merges went wrong. A metre rig (scale 1.0) exports as before. Other armature scales stop the export with a message to apply the scale.
* fix(clean-export): bone names stay as they are in the .blend. Before, a vendor bone such as `Breast_L.001` became `Breast_L`, but its child `Breast_L.002` kept its name. Unity setups, outfits and animations then lost those bones. "Open Clean Export in New Blender" also keeps bone and vertex group names now.
* fix(clean-export): the hidden pose history mesh (`VRCAT_PoseHistory_*`) no longer goes into the FBX. It has an Armature modifier on the armature, so the export took it as an avatar mesh.

* fix(presets): a preset saved on a cm rig (FBX from Unity, object scale 0.01) no longer moves a metre rig (object scale 1.0) 100 times too far. Example: a 2.6 cm hip drop moved the outfit 2.6 m down. The scale and rotation values were correct before. Only the location values had this problem.

* fix(robust-transfer): Robust Transfer now loads its installed scipy when another addon tried first to load an incompatible scipy. Example: the old Robust Weight Transfer addon with its scipy for Python 3.11. Before, the panel showed "Dependencies installed! Restart Blender" after each restart.
* fix(robust-transfer): when installed dependencies fail to load, the panel shows the import error and a "Reinstall Dependencies" button. Reinstall now replaces the packages (`pip --upgrade`).

### Preset Format
* feat(presets): presets now record `source_world_scale`, the world scale of the source armature. On load, the location values change by the power of ten between the source and target scales. A 5 % fit scale (for example 0.0105) gives no conversion, so the preset acts as before on rigs with the same units.
* Presets without `source_world_scale` (all presets from v0.2.13 and earlier) load the same as before. To get the conversion, save the preset again, or add `"source_world_scale": 0.01` (cm rig) or `1.0` (metre rig) to the JSON file.
* Save, pose-history "export as preset", armature diff export and preset merge all write the new key. Merge converts all sources to the units of the first source that has the key, and warns about sources without it.
* Precision correction is skipped, with a warning, when a diff preset is loaded on an armature with other units. Its absolute head positions are only correct on the source rig.
* Older addon versions ignore the new key and read new presets the same as before.

## v0.2.13 (2026-05-31)

### Bug Fixes
* fix(robust-transfer): shape keys are now transform-correct — displacements are converted source-local→world on extract and world→target-local on apply. Targets with a non-identity world transform (e.g. a garment parented to an armature scaled 0.01) previously got near-zero "NONE" shape keys; now they deform correctly. Affects Robust Transfer (single + batch).
* fix(preset-merge): pose-history "export as preset" now tags presets as flattened, so they can be merged
* feat(preset-merge): non-flattened sources no longer hard-rejected — the merge dialog warns and requires a confirm checkbox instead

## v0.2.12 (2026-05-07)

### Compatibility
* feat: Blender 5.0/5.1 compatibility — addon now works on Blender 4.2.1 LTS through 5.1
* fix: migrate vertex_colors API to dual-compat (color_attributes on 4.3+, vertex_colors on 4.2)
* fix: SEQUENCE_COLOR_* icons renamed to STRIP_COLOR_* in Blender 4.4 — shape key list items were blank on 5.0+

## v0.2.9 (2026-04-26)

### Bug Fixes
* fix(shapekey-editor): clean edit workflow + active button highlight — edit button now highlights (depress) when active, entering/exiting edit resets all shapekeys to 0 on source + all targets, source slider now reflects 1.0 when editing
* fix(shapekey-editor): edit button toggles exit on second press — pressing active edit button again exits and resets key to 0
* fix(shapekey-editor): reset ALL shapekeys to 0 on edit enter/exit, not just previously active one
* fix(clean-export): force-unhide objects before FBX select_set — hide_viewport / hide_select / per-view-layer hide all caused select_set(True) to silently drop meshes from export
* fix(clean-export): match CATS FBX settings — mesh_smooth_type='OFF' fixes broken blendshape normals in Unity; correct axis, armature_nodetype='NULL', use_tspace=False; mesh discovery now also finds meshes linked via Armature modifier without parent relationship
* fix: version label in panel header was hardcoded at v0.2.7

## v0.0.1 (2026-03-04)

### New Features
* feat: initial project structure and professional Blender addon
* docs: add comprehensive version management documentation for /clear recovery
* feat: improve UI layout and add optional XZ scaling analysis
* docs: clean up changelog - remove duplicates and add v0.1.2 changes
* feat: major shapekey transfer improvements - v0.1.5
* feat: advanced shape key transfer & post-processing - v0.1.6
* docs: add Phase 1 & 2 progress report
* feat: add poll methods and validation to apply_rest operators (4/4)
* feat: experimental robust weight transfer with advanced shape key processing
* docs: add comprehensive merge summary for unified branch
* feat: add mesh island handling and fix UI bugs in Robust Transfer
* refactor: simplify island handling to fully automatic + add slider bars
* feat: add Skip/Override to Robust mode + make mutually exclusive
* docs: fix contributor name capitalization and add licensing analysis
* docs: add comprehensive v0.2.0 changelog for users
* chore: add GPL-3.0 license field to bl_info
* Merge pull request #3 from VRNyarc/claude/add-gpl-license-field-011CUru1ywUR2cRZTkNHJpoU
* feat: add hot reload support for addon reinstallation
* fix: enhance hot reload to work with enabled addon reinstall
* fix: implement proper Blender hot reload pattern
* docs: update all "restart Blender" references to "disable/enable addon"
* fix: add hot reload to shapekey_transfer for robust dependencies
* feat: make Advanced Options subsections collapsible with improved spacing
* feat: add nested collapsibles to Advanced Options subsections
* chore: add .gitignore to exclude Python cache files
* fix: implement reliable mode switching when changing transfer settings
* debug: add verbose logging to diagnose timer execution issues
* debug: add entry/exit logging to all update callbacks to diagnose if they fire
* feat: auto-return to WEIGHT_PAINT mode and improve robust debug visualization
* docs: add clear update workflow instructions to README
* feat: enable robust weight transfer for multi-target mode (#12)
* feat: restructure Live Preview into Shape Key Workspace with Quick Edit

### Bug Fixes
* docs: improve README feature descriptions and fix typos
* docs: fix Bone Transform Saver description to accurately reflect CATS-like functionality
* fix: resolve inherit scale mixed case overscaling and mode switching errors
* fix: remove console spam from poll methods and UI operations
* hotfix: fix apply rest pose context error with inherit_scale settings
* docs: fix critical version inconsistencies and broken links
* fix: critical Phase 0 bugs - remove duplicates, fix memory leak, remove OLD files
* fix: replace bare except blocks in Priority 1 operators (18/54)
* fix: critical Robust Transfer bugs - UI controls and island clipping
* fix: debug visualization persistence + improve tooltips
* fix: improve shape key smoothing effectiveness and usability
* fix: hide legacy smoothing UI when Robust Transfer mode enabled
* merge: integrate shapekey smoothing fixes
* fix: aggressive hot reload with module re-import in register()
* fix: improve spacing between UI sections and info labels
* Merge branch 'claude/unified-testing-011CUq2CtqkX7tvaBpFMXbEG' into claude/fix-advanced-options-subsections-011CUtxweZ2H4CVPXsuCKzVn
* fix: improve internal spacing in Advanced Options subsections
* fix: restore hot reload support removed during merge
* fix: restore improved smoothing UI from unified-testing branch
* fix: remove duplicate Delete Mask button next to Transfer button
* Merge pull request #7 from VRNyarc/claude/fix-advanced-options-subsections-011CUtxweZ2H4CVPXsuCKzVn
* fix: resolve mode switching and debug visualization edge cases in shape key transfer
* fix: automatically clear visualizations when changing transfer settings
* fix: use deferred timer execution for reliable WEIGHT_PAINT mode exit
* fix: correct mode string from WEIGHT_PAINT to PAINT_WEIGHT for context checks
* Merge pull request #9 from VRNyarc/claude/fix-shape-key-transfer-011CUu3atcrcFtn1LYBXFwyC
* fix: correct hot reload by assigning importlib.reload() return values
* Claude/fix pose history scroll 011 c uzzcpzobxfv u1 fq zsme y (#11)
* fix: update version references to 0.2.3 (#13)
* Claude/fix pose history scroll 011 c uzzcpzobxfv u1 fq zsme y (#14)
* fix: replace scipy KD-tree with Blender native BVHTree in correspondence
* fix: 2 UI bugs in shape key transfer panel
* fix: prevent POSE mode crash when active object is mesh during apply-rest-with-flattening
* fix: skip orphaned meshes not in view layer during apply-rest-pose
* fix: simplify pose history disable warning to match actual behavior

### Other Changes
* Initial commit
* docs: update Blender requirement to 4.2+ and remove Discord references
* docs: remove internal GitHub workflow documentation from public repo
* Update README.md
* Update README.md
* Major bone mapping improvements for VRChat compatibility
* Update companion module for first release preparation
* Merge branch 'main' of https://github.com/VRNyarc/nyarc-vrcat-tools
* Setup automated version management and release system
* remove: VERSION_MANAGEMENT.md from repo (belongs in project root)
* release: v0.0.1
* release: v0.1.0
* docs: improve changelog with user-focused content
* release: v0.1.1
* release: v0.1.0
* release: v0.0.1
* release: v0.1.2
* release: v0.1.3
* release: v0.0.1
* release: v0.1.0
* refactor: create core utility modules for Phase 1 & 2
* style: standardize naming to VRChat throughout codebase (22 replacements)
* Revert "style: standardize naming to VRChat throughout codebase (22 replacements)"
* style: standardize user-facing text to VRCat branding (4 changes)
* style: complete VRCat product branding standardization
* Merge branch 'claude/review-project-structure-011CUq2CtqkX7tvaBpFMXbEG' into claude/unified-experimental-robust
* chore: remove backup files and build artifacts from version control
* release: v0.2.0 - Robust Shape Key Transfer
* docs: streamline v0.2.0 changelog - more compact, recommend Robust mode
* chore: remove internal development documentation
* Merge pull request #1 from VRNyarc/claude/cleanup-docs-011CUq2CtqkX7tvaBpFMXbEG
* Update LICENSE
* chore: switch to GPL-3.0 license for robust module compliance
* Merge pull request #2 from VRNyarc/claude/switch-to-gpl-3-license-011CUru1ywUR2cRZTkNHJpoU
* Update README.md
* docs: update CONTRIBUTING.md for v0.2.0
* Merge pull request #4 from VRNyarc/claude/cleanup-docs-011CUq2CtqkX7tvaBpFMXbEG
* refactor: reorganize smoothing UI for better clarity
* refactor: finalize smoothing UI layout - buttons side by side, slider underneath
* merge: integrate hot reload support
* chore: bump version to 2.0.1 for release
* Merge pull request #8 from VRNyarc/claude/update-main-branch-011CUu2exy2vywcGtBxt6xpV
* release: v0.2.1 - UI Polish & Hot Reload
* refactor: replace manual reload with automatic sys.modules cleanup
* Merge pull request #10 from VRNyarc/claude/hot-swapping-versions-011CUu6V46JBi6psb1J3PgW5
* release: bump version to 0.2.2
* release: v0.2.3 (#15)
* chore: update GitHub links to Myarcer account
* release: v0.2.4
* chore: bump version to 0.2.5
* release: v0.1.0


## v0.1.0 (2026-03-04)

### New Features
* feat: initial project structure and professional Blender addon
* docs: add comprehensive version management documentation for /clear recovery
* feat: improve UI layout and add optional XZ scaling analysis
* docs: clean up changelog - remove duplicates and add v0.1.2 changes
* feat: major shapekey transfer improvements - v0.1.5
* feat: advanced shape key transfer & post-processing - v0.1.6
* docs: add Phase 1 & 2 progress report
* feat: add poll methods and validation to apply_rest operators (4/4)
* feat: experimental robust weight transfer with advanced shape key processing
* docs: add comprehensive merge summary for unified branch
* feat: add mesh island handling and fix UI bugs in Robust Transfer
* refactor: simplify island handling to fully automatic + add slider bars
* feat: add Skip/Override to Robust mode + make mutually exclusive
* docs: fix contributor name capitalization and add licensing analysis
* docs: add comprehensive v0.2.0 changelog for users
* chore: add GPL-3.0 license field to bl_info
* Merge pull request #3 from VRNyarc/claude/add-gpl-license-field-011CUru1ywUR2cRZTkNHJpoU
* feat: add hot reload support for addon reinstallation
* fix: enhance hot reload to work with enabled addon reinstall
* fix: implement proper Blender hot reload pattern
* docs: update all "restart Blender" references to "disable/enable addon"
* fix: add hot reload to shapekey_transfer for robust dependencies
* feat: make Advanced Options subsections collapsible with improved spacing
* feat: add nested collapsibles to Advanced Options subsections
* chore: add .gitignore to exclude Python cache files
* fix: implement reliable mode switching when changing transfer settings
* debug: add verbose logging to diagnose timer execution issues
* debug: add entry/exit logging to all update callbacks to diagnose if they fire
* feat: auto-return to WEIGHT_PAINT mode and improve robust debug visualization
* docs: add clear update workflow instructions to README
* feat: enable robust weight transfer for multi-target mode (#12)
* feat: restructure Live Preview into Shape Key Workspace with Quick Edit

### Bug Fixes
* docs: improve README feature descriptions and fix typos
* docs: fix Bone Transform Saver description to accurately reflect CATS-like functionality
* fix: resolve inherit scale mixed case overscaling and mode switching errors
* fix: remove console spam from poll methods and UI operations
* hotfix: fix apply rest pose context error with inherit_scale settings
* docs: fix critical version inconsistencies and broken links
* fix: critical Phase 0 bugs - remove duplicates, fix memory leak, remove OLD files
* fix: replace bare except blocks in Priority 1 operators (18/54)
* fix: critical Robust Transfer bugs - UI controls and island clipping
* fix: debug visualization persistence + improve tooltips
* fix: improve shape key smoothing effectiveness and usability
* fix: hide legacy smoothing UI when Robust Transfer mode enabled
* merge: integrate shapekey smoothing fixes
* fix: aggressive hot reload with module re-import in register()
* fix: improve spacing between UI sections and info labels
* Merge branch 'claude/unified-testing-011CUq2CtqkX7tvaBpFMXbEG' into claude/fix-advanced-options-subsections-011CUtxweZ2H4CVPXsuCKzVn
* fix: improve internal spacing in Advanced Options subsections
* fix: restore hot reload support removed during merge
* fix: restore improved smoothing UI from unified-testing branch
* fix: remove duplicate Delete Mask button next to Transfer button
* Merge pull request #7 from VRNyarc/claude/fix-advanced-options-subsections-011CUtxweZ2H4CVPXsuCKzVn
* fix: resolve mode switching and debug visualization edge cases in shape key transfer
* fix: automatically clear visualizations when changing transfer settings
* fix: use deferred timer execution for reliable WEIGHT_PAINT mode exit
* fix: correct mode string from WEIGHT_PAINT to PAINT_WEIGHT for context checks
* Merge pull request #9 from VRNyarc/claude/fix-shape-key-transfer-011CUu3atcrcFtn1LYBXFwyC
* fix: correct hot reload by assigning importlib.reload() return values
* Claude/fix pose history scroll 011 c uzzcpzobxfv u1 fq zsme y (#11)
* fix: update version references to 0.2.3 (#13)
* Claude/fix pose history scroll 011 c uzzcpzobxfv u1 fq zsme y (#14)
* fix: replace scipy KD-tree with Blender native BVHTree in correspondence
* fix: 2 UI bugs in shape key transfer panel
* fix: prevent POSE mode crash when active object is mesh during apply-rest-with-flattening
* fix: skip orphaned meshes not in view layer during apply-rest-pose
* fix: simplify pose history disable warning to match actual behavior

### Other Changes
* Initial commit
* docs: update Blender requirement to 4.2+ and remove Discord references
* docs: remove internal GitHub workflow documentation from public repo
* Update README.md
* Update README.md
* Major bone mapping improvements for VRChat compatibility
* Update companion module for first release preparation
* Merge branch 'main' of https://github.com/VRNyarc/nyarc-vrcat-tools
* Setup automated version management and release system
* remove: VERSION_MANAGEMENT.md from repo (belongs in project root)
* release: v0.0.1
* release: v0.1.0
* docs: improve changelog with user-focused content
* release: v0.1.1
* release: v0.1.0
* release: v0.0.1
* release: v0.1.2
* release: v0.1.3
* release: v0.0.1
* release: v0.1.0
* refactor: create core utility modules for Phase 1 & 2
* style: standardize naming to VRChat throughout codebase (22 replacements)
* Revert "style: standardize naming to VRChat throughout codebase (22 replacements)"
* style: standardize user-facing text to VRCat branding (4 changes)
* style: complete VRCat product branding standardization
* Merge branch 'claude/review-project-structure-011CUq2CtqkX7tvaBpFMXbEG' into claude/unified-experimental-robust
* chore: remove backup files and build artifacts from version control
* release: v0.2.0 - Robust Shape Key Transfer
* docs: streamline v0.2.0 changelog - more compact, recommend Robust mode
* chore: remove internal development documentation
* Merge pull request #1 from VRNyarc/claude/cleanup-docs-011CUq2CtqkX7tvaBpFMXbEG
* Update LICENSE
* chore: switch to GPL-3.0 license for robust module compliance
* Merge pull request #2 from VRNyarc/claude/switch-to-gpl-3-license-011CUru1ywUR2cRZTkNHJpoU
* Update README.md
* docs: update CONTRIBUTING.md for v0.2.0
* Merge pull request #4 from VRNyarc/claude/cleanup-docs-011CUq2CtqkX7tvaBpFMXbEG
* refactor: reorganize smoothing UI for better clarity
* refactor: finalize smoothing UI layout - buttons side by side, slider underneath
* merge: integrate hot reload support
* chore: bump version to 2.0.1 for release
* Merge pull request #8 from VRNyarc/claude/update-main-branch-011CUu2exy2vywcGtBxt6xpV
* release: v0.2.1 - UI Polish & Hot Reload
* refactor: replace manual reload with automatic sys.modules cleanup
* Merge pull request #10 from VRNyarc/claude/hot-swapping-versions-011CUu6V46JBi6psb1J3PgW5
* release: bump version to 0.2.2
* release: v0.2.3 (#15)
* chore: update GitHub links to Myarcer account
* release: v0.2.4
* chore: bump version to 0.2.5


## v0.2.3 (2025-11-12) - Robust Transfer Multi-Target & Pose History UX

### ✨ New Features
* **Robust Transfer for Batch Operations** - Robust shape key transfer now works with multi-target batch transfers
  * Supports skip/override settings in robust mode
  * Auto-detects and installs dependencies before transfer
  * Debug visualization disabled in batch mode for performance

### 🔧 Improvements
* **Improved Pose History UI** - Better organization and usability for pose history
  * Newest poses now appear at top (reversed list order)
  * Shows all history entries with scrollable panel
  * Pose names displayed on Load buttons
  * Added rename button for pose entries
  * Full pose names shown below if truncated


## v0.2.2 (2025-11-08) - Hot Reload & Mode Switching Fixes

### 🔧 Improvements
* **Enhanced Hot Reload** - Upgraded to automatic sys.modules cleanup for more reliable reloading
  * Professional approach used by major Blender addons (Sollumz pattern)
  * More thorough module cleanup prevents stale imports
* **Improved Update Workflow** - Clear README instructions for addon updates
* **Better Debug Visualization** - Auto-return to WEIGHT_PAINT mode after robust transfer debug

### 🐛 Bug Fixes
* **Fixed Mode Switching Edge Cases** - Resolved issues when changing transfer settings
  * Reliable WEIGHT_PAINT mode exit using deferred timer execution
  * Correct mode string checks (PAINT_WEIGHT vs WEIGHT_PAINT)
  * Auto-clear visualizations when changing transfer modes
* **Fixed Hot Reload** - Corrected importlib.reload() return value assignment
* **Added .gitignore** - Proper exclusion of Python cache files from repository

### 📚 Documentation
* Added clear update workflow instructions to README
* Better logging for mode switching and timer execution

## v0.2.1 (2025-11-07) - UI Polish & Hot Reload

### 🔧 Improvements
* **Hot Reload Support** - No more Blender restarts! Disable/enable addon to apply updates
* **UI Refinements** - Improved spacing and organization in Advanced Options
* **Collapsible Subsections** - Advanced Options now has nested collapsibles for better organization
* **Smoothing UI** - Side-by-side buttons with slider underneath for cleaner layout

### 🐛 Bug Fixes
* Fixed duplicate "Delete Mask" button appearing next to Transfer button
* Restored hot reload support that was accidentally removed during merge
* Fixed internal spacing in Advanced Options subsections

### 📚 Documentation
* Updated all references from "restart Blender" to "disable/enable addon"
* Improved documentation for hot reload functionality

## v0.2.0 (2025-11-06) - Robust Shape Key Transfer

**MAJOR RELEASE:** This version introduces an entirely new shape key transfer system based on advanced mathematical techniques. Perfect for transferring shape keys to clothing that doesn't perfectly match the body topology!

### 🎯 What's New: Robust Transfer Mode

**The Problem It Solves:**
- Ever tried to transfer breast shape keys to clothing and got weird distortions?
- Buttons, patches, and small details moving incorrectly or clipping?
- Shape keys that work fine on the body but break on mismatched clothing?

**The Solution:** Robust Transfer uses harmonic inpainting and geometric correspondence to intelligently transfer shape keys even when meshes don't match perfectly.

### ✨ Major New Features

#### **Robust Shape Key Transfer** (The Star of the Show!)
* **Intelligent Geometric Matching**
  * Automatically finds corresponding vertices between mismatched meshes
  * Works even when clothing topology is completely different from the body
  * Configurable distance and normal thresholds for matching precision
* **Harmonic Inpainting** - Mathematical magic for smooth displacement propagation
  * Fills in gaps where no direct correspondence exists
  * Creates natural, smooth transitions across the mesh
  * No more weird artifacts or discontinuities!
* **Point Cloud Laplacian** - Special handling for disconnected mesh parts
  * Automatically detects buttons, patches, belts, and other small islands
  * Prevents clipping by letting these parts participate naturally in the solve
  * No hard-coded displacement copying that causes artifacts
* **Auto-Handle Unmatched Islands** (checkbox)
  * Enable this for automatic handling of disconnected mesh components
  * Detects mesh islands with poor geometric correspondence
  * Switches to Point Cloud mode automatically for those parts
* **Match Quality Debug Visualization**
  * Color-coded vertex colors showing match quality
  * Blue = Perfect matches, Green = Good, Yellow = Acceptable, Red = Inpainted
  * Helps you tune distance/normal thresholds for optimal results
* **One-Click Dependency Installation**
  * Installs scipy and robust-laplacian automatically
  * No manual pip commands needed
  * Works with Blender's Python environment

#### **Transfer Mode Selection**
* **Standard Transfer** - Original fast Surface Deform method (good for matching topology)
* **Robust Transfer** - New advanced method (best for mismatched topology)
* Modes are mutually exclusive - checkboxes automatically toggle

#### **Advanced Tuning Controls** (for power users)
* **Distance Threshold** (0.0001-0.1m) - Maximum spatial distance for valid matches
* **Normal Threshold** (0.0-1.0) - Minimum normal alignment required
* **Point Cloud Laplacian** (checkbox) - Manually enable distance-based smoothing
* **Post-Smooth Iterations** (0-10) - Additional smoothing passes after transfer

### 🎨 UI/UX Improvements

* **Reorganized Shape Key Transfer Panel**
  * Clear separation between Standard and Robust transfer modes
  * Advanced options in collapsible sections for cleaner interface
  * Helpful tooltips explaining each parameter
* **Better Visual Feedback**
  * Transfer progress shows which stage is running (correspondence, inpainting, etc.)
  * Island detection reports how many mesh components found
  * Match coverage percentages displayed for debugging
* **Skip/Override Behavior**
  * Skip button now properly skips when shape key exists
  * Override works with both Standard and Robust modes

### 🔧 Technical Improvements

* **Core Utility Modules** - Better code organization
  * New `core/bone_utils.py` - Bone manipulation helpers
  * New `core/mode_utils.py` - Mode switching utilities
  * New `core/validation.py` - Input validation helpers
* **Cleaned Up Legacy Code**
  * Removed OLD backup files (`flip_combined_OLD.py`, `detection_OLD.py`, etc.)
  * Cleaner repository structure
  * Reduced addon file size

### 🐛 Bug Fixes

* **Fixed: UI controls not reading scene properties**
  * All robust transfer checkboxes and sliders now work correctly
  * Previously settings were ignored and used defaults
* **Fixed: Debug visualization crash**
  * Color-coded match quality now displays properly
  * No more index lookup errors
* **Fixed: Island clipping issues**
  * Buttons and patches no longer clip into main mesh
  * Point Cloud Laplacian approach prevents displacement artifacts

### 🎓 How to Use Robust Transfer

1. **Install Dependencies** (first time only)
   * Open Shape Key Transfer panel
   * Click "Install Robust Dependencies" button
   * Wait for scipy and robust-laplacian to install
   * Disable and re-enable the addon (or press F3 → Reload Scripts)

2. **Transfer Shape Keys**
   * Select source object (body with shape keys)
   * Select target object (clothing)
   * Choose shape key to transfer
   * Enable "Use Robust Transfer" checkbox
   * Click "Transfer Selected Shape Key"

3. **Tune If Needed** (optional)
   * Enable "Show Match Quality Debug" to see color-coded matches
   * Adjust Distance Threshold if too few/many matches
   * Adjust Normal Threshold to require better alignment
   * Enable "Auto-Handle Unmatched Islands" for disconnected parts

### 💡 When to Use Each Mode

**⭐ Recommended: Use Robust Transfer** - In most cases, Robust Transfer will produce better results with fewer artifacts.

**Use Standard Transfer only when:**
- You need very fast batch transfer of many shape keys
- Clothing was created by exactly duplicating body topology (shrinkwrap with "Keep Above Surface")

### 🙏 Credits

Robust transfer implementation inspired by techniques from [sentfromspacevr/robust-weight-transfer](https://github.com/sentfromspacevr/robust-weight-transfer)

---

## v0.1.6 (2025-10-27) - Advanced Shape Key Transfer & Post-Processing

### ✨ Major New Features
* **Advanced Surface Deform Controls** - Fine-tune transfer quality with strength and falloff parameters
  * Strength slider (0.0-1.0) controls transfer intensity
  * Falloff distance (0.1-16.0) for smoother transitions on clothing edges
* **Boundary Smoothing System** - Professional post-processing workflow for hard cutoff lines
  * Automatic vertex group mask generation for boundary vertices
  * Configurable smoothing iterations and boundary width
  * Auto-blur mask option for softer transitions
  * Weight Paint mode integration for manual mask editing
* **Partial Island Handling (WIP)** - Experimental handling for small mesh details (buttons, patches, belts)
  * EXCLUDE mode: Reset partially moved islands to basis
  * AVERAGE mode: Apply uniform displacement to entire island
  * Configurable island size threshold
  * *Note: This feature is still work-in-progress and may need further refinement*
* **Pre-processing Options** - Modify source mesh before transfer (non-destructive)
  * Subdivision support (simple or Catmull-Clark)
  * Displace modifier with configurable strength and direction
  * All pre-processing works on temporary copy, original mesh unchanged
* **Companion Smoothing Tool** - Dedicated panel for post-transfer smoothing workflow
  * Apply smoothing to existing shape keys using vertex group masks
  * Generate/regenerate smoothing masks after transfer
  * Manual smoothing control for iterative refinement

### 🐛 Critical Bug Fixes
* **Fixed Triangulation Modifier Bug** - Triangulation modifiers are now properly removed instead of being permanently applied
  * Previously, compatibility triangulation was being baked into the mesh
  * Now correctly cleans up temporary modifiers after transfer
* **Viewport Selection Fallback** - Transfer now works with viewport-selected mesh when no target is set in UI
* **Better Modifier Cleanup** - All temporary modifiers (triangulation, edge split) properly removed after transfer

### 🎨 UI/UX Improvements
* **Advanced Options Panel** - Collapsible section for advanced parameters
  * Surface Deform strength and falloff controls
  * Post-processing options (smoothing, island handling)
  * Pre-processing options (subdivision, displace)
* **Expanded Help Documentation** - Detailed tooltips and help text for all new features
* **Skip Existing Option** - Skip transfer if shape key already exists on target

### 🔧 Technical Improvements
* Modular post-processing utilities (`smooth_boundary.py`, `preprocessing.py`)
* Better error handling and recovery for modifier operations
* Improved mesh validation and compatibility preparation
* Enhanced debug output for troubleshooting

## v0.1.5 (2025-08-12) - Surface Deform & Multi-Target Fixes

## v0.1.0 (2025-08-12)

### New Features
* feat: initial project structure and professional Blender addon
* docs: add comprehensive version management documentation for /clear recovery
* feat: improve UI layout and add optional XZ scaling analysis
* docs: clean up changelog - remove duplicates and add v0.1.2 changes

### Bug Fixes
* docs: improve README feature descriptions and fix typos
* docs: fix Bone Transform Saver description to accurately reflect CATS-like functionality
* fix: resolve inherit scale mixed case overscaling and mode switching errors
* fix: remove console spam from poll methods and UI operations
* hotfix: fix apply rest pose context error with inherit_scale settings

### Other Changes
* Initial commit
* docs: update Blender requirement to 4.2+ and remove Discord references
* docs: remove internal GitHub workflow documentation from public repo
* Update README.md
* Update README.md
* Major bone mapping improvements for VRChat compatibility
* Update companion module for first release preparation
* Merge branch 'main' of https://github.com/VRNyarc/nyarc-vrcat-tools
* Setup automated version management and release system
* remove: VERSION_MANAGEMENT.md from repo (belongs in project root)
* release: v0.0.1
* release: v0.1.0
* docs: improve changelog with user-focused content
* release: v0.1.1
* release: v0.1.0
* release: v0.0.1
* release: v0.1.2
* release: v0.1.3
* release: v0.0.1


## v0.0.1 (2025-08-12)

### New Features
* feat: initial project structure and professional Blender addon
* docs: add comprehensive version management documentation for /clear recovery
* feat: improve UI layout and add optional XZ scaling analysis
* docs: clean up changelog - remove duplicates and add v0.1.2 changes

### Bug Fixes
* docs: improve README feature descriptions and fix typos
* docs: fix Bone Transform Saver description to accurately reflect CATS-like functionality
* fix: resolve inherit scale mixed case overscaling and mode switching errors
* fix: remove console spam from poll methods and UI operations

### Other Changes
* Initial commit
* docs: update Blender requirement to 4.2+ and remove Discord references
* docs: remove internal GitHub workflow documentation from public repo
* Update README.md
* Update README.md
* Major bone mapping improvements for VRChat compatibility
* Update companion module for first release preparation
* Merge branch 'main' of https://github.com/VRNyarc/nyarc-vrcat-tools
* Setup automated version management and release system
* remove: VERSION_MANAGEMENT.md from repo (belongs in project root)
* release: v0.0.1
* release: v0.1.0
* docs: improve changelog with user-focused content
* release: v0.1.1
* release: v0.1.0
* release: v0.0.1
* release: v0.1.2
* release: v0.1.3


## v0.1.3 (2025-08-11) - Console Spam & Mirror Tool Fixes

### 🐛 Bug Fixes
* **Removed Console Spam** - Fixed excessive debug output flooding Blender console
  * Eliminated POLL_CHECK messages appearing every frame  
  * Removed UI LIST debug prints from pose history operations
  * Fixed DETECTION spam from UI panel redraws
* **Mirror Tool Improvements** - Fixed core bone parenting and VRChat bone classification  
  * Core bone chains now preserve original parent relationships (tail → hips stays hips, not spine)
  * Added missing leg category mappings for VRChat bone opposite detection
  * Removed 'root' from VRChat bone list to prevent false positive classifications

### 🔧 Technical
* Poll methods and UI draw functions now properly silent for optimal performance
* Better VRChat standard bone compatibility with improved opposite bone detection

## v0.1.2 (2025-08-10) - Shape Key Transfer UX Improvements

### ✨ New Features
* **Native Drag & Drop Target Fields** - Target meshes now work like source mesh selector with real drag & drop
* **Always-Visible Empty Drop Field** - Persistent empty field at bottom for adding new targets
* **Multi-Selection Support** - Select multiple meshes + click plus button to add all at once

### 🎨 UI/UX Improvements  
* **Red Text Indicators** - Non-transferred shape keys show in red text
* **Grayed Sliders When Sync Disabled** - Clear visual feedback when live sync is off
* **Compact Layout** - Reduced spacing between sections by 50-70%
* **Help Section Moved** - Now appears below Live Preview section for better flow

### 🐛 Bug Fixes
* Fixed manual sync button not working when live sync disabled
* Fixed empty drop area not showing properly 
* Fixed multi-selection only adding last selected object

## v0.1.1 (2025-08-10) - Critical Bug Fixes

### 🐛 Critical Fixes
* **Fixed inherit scale overscaling** - Bones with inherit_scale=NONE now keep original scale
* **Resolved mode switching errors** - Added safe mode transitions to prevent Blender conflicts
* **Fixed "can't modify blend data" errors** - Better handling of drawing/rendering states

### 🔧 Improvements
* Enhanced error handling with retry logic
* Better debugging output for inheritance operations

## v0.1.0 (2025-08-10) - UI & Feature Enhancements

### ✨ New Features
* **Always-Visible Armature Diff Export** - No longer hidden when no bones selected
* **Optional X/Z Scaling Analysis** - Experimental mesh vertex analysis (Y-only recommended)
* **Enhanced Preset System** - Better inheritance handling and scaling detection

### 🎨 UI Improvements
* Improved Quick Start Guide explaining Transform Presets and Diff Export
* Better UI layout with consistent placement

### 🐛 Bug Fixes
* Fixed elbow bone inheritance in preset saving
* Improved bone mapping compatibility for VRChat

## v0.0.1 (2025-08-08) - Initial Release

### 🚀 Core Features
* **Bone Transform Saver** - CATS-like bone editing with pose mode
* **Shape Key Transfer** - Surface Deform-based transfer with live sync
* **Mirror Flip Tools** - Smart bone and mesh mirroring with auto-detection
* **Armature Diff Export** - Export only differences between armatures
* **Transform Presets** - Save and load bone transforms across armatures

### 🎯 Key Capabilities
* Intelligent bone name mapping with fuzzy matching
* VRChat compatibility with full bone validation
* Pose history tracking with rollback functionality
* Professional modular architecture with graceful fallbacks

---

*This changelog focuses on user-facing changes. For detailed technical changes, see the git commit history.*