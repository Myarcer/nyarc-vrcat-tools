# NYARC VRCat Tools

Blender addon for VRChat avatar creation workflows.

I'm new to Github and dev in general. This project was developed with help of Claude Code.

[![License](https://img.shields.io/badge/License-GPL--3.0-blue.svg)](LICENSE)
[![Blender](https://img.shields.io/badge/Blender-4.2.1%20LTS%20|%205.2%20LTS%20|%205.3-orange.svg)](https://www.blender.org/)
[![Release](https://img.shields.io/github/v/release/Myarcer/nyarc-vrcat-tools)](https://github.com/Myarcer/nyarc-vrcat-tools/releases)

## Features

### Bone Transform Saver

Core module for pose mode editing and bone transform management:

- **Pose Mode**: CATS-style start/stop pose mode with automatic context switching
- **Bone Mapping**: Fuzzy name matching that works across different armature naming conventions
- **Preset Management**: Scrollable list with organized categories and easy sharing
- **Pose History**: Rollback system for non-destructive editing. Save each history entry as a preset in 3 directions: historical to current rest pose, current rest pose to historical, or only that one pose
- **VRChat Compatibility**: Validates bones against VRChat naming standards
- **Inherit Scale Controls**: Manage bone scale inheritance with visual feedback

### Shape Key Transfer

Shape key transfer system with real-time sync:

- **Robust Harmonic Transfer**: Harmonic inpainting that handles topology differences between meshes
  - Auto-detects disconnected mesh islands (buttons, patches) and prevents clipping artifacts
  - Visual debug mode with color-coded vertex match quality
  - Auto-tune to find the best distance threshold automatically
- **Surface Deform Transfer**: Uses Blender's Surface Deform modifier for accurate transfer
- **Clipping Guard**: Optional. Moves the target out where the source pokes through after a transfer
- **Live Sync**: Real-time shape key value sync between source and target
- **Batch Transfer**: Transfer to multiple targets at once (Multi-Target Mode, on by default)
- **Mesh Prep**: Checks mesh compatibility and sets up Surface Deform automatically
- **Built-in Help**: Collapsible instruction panels inside the addon

### Mirror Flip

One-click mirror system for accessories and bones:

- **Flip to Other Side**: Makes mirrored copy of each selected mesh. Weights go to bones of opposite side, and missing bones are made.
- **Flip Selected Bones**: Flips bones without mesh. Select one or more bones in Edit Mode or Pose Mode. Child bones follow.
- **Side Names**: Reads `.L`, `_L`, `L_`, `Left`, `Hair_side_L1`, `Breast_L.001`, `EarL`, `J_Bip_L_UpperArm` and more. Names without side get `.L` or `.R` from their place.
- **Uneven Rigs**: When both sides have unrelated names, bone at mirror place is used.

### Skirt Bones

Bone chains for VRChat PhysBones on a skirt, with weights:

- **Pleat Folds**: Finds the pleat folds of the skirt and puts one chain in the middle between two folds (knife pleats, box pleats). For soft or shallow pleats, set **Fold Depth** lower (for example 0.005). A wide flat panel gets more chains.
- **No Pleats**: A skirt without pleats gets chains spread evenly (**Chain Count**).
- **Bones on the Cloth**: Joints sit on the outer cloth. The Z axis of each bone points out of the skirt. Each chain has an end bone at the hem.
- **Weights**: The waistband keeps the body weights and blends into the chains. At most 4 bones per vertex. Buttons and bows move with the cloth. Groups that are not bones (masks) stay as they are.
- **Shape Keys and Dresses**: **Shape Key** places the bones on the body shape key that the avatar shows in Unity. **Only Selected Faces** uses only the skirt part of a dress. The upper body keeps its weights.
- **Safe Rerun**: A second run replaces only the bones of the first run. The outfit's own bones stay. If the armature has a `SkirtRoot` bone that the tool did not make, the tool stops: rename that bone first.
- **FBX**: An export with "Only Deform Bones" keeps `SkirtRoot`, the chains and the end bones.

Use: select the skirt mesh in Object Mode (it needs an Armature modifier), open **Skirt Bones**, click **Add Skirt Bones**. The line below the button shows the folds and chains. In Unity, add one VRC PhysBone on `SkirtRoot` with Multi Child Type **Ignore**, and a capsule collider on each upper leg. Start values: Pull 0.2, Spring 0.2, Stiffness 0.1, Gravity 0.1, Radius 0.02 to 0.03, Limit Angle 60. These are a start, not a tested preset.

Limits: the skirt must hang along the Z axis, with the avatar front at -Y (normal after an FBX import). A skirt that is open at the side (wrap skirt) can get too few chains: turn off **Find Pleat Folds**.

### Clean FBX Export

FBX export with settings compatible with CATS and Avatar Toolkit:

- **CATS-Compatible Settings**: Matched to [CATS Blender Plugin](https://git.neoneko.org/NeoNeko/Cats-Blender-Plugin/releases) and [Avatar Toolkit](https://github.com/teamneoneko/Avatar-Toolkit) export behavior. CATS is end of life: its final release 5.3.1.0 supports Blender 5.2 LTS and 5.3. Avatar Toolkit is archived.
- **Name Suffix Stripping**: Automatically removes .001/.016-style numeric suffixes from all names
- **Non-Destructive**: Names are renamed temporarily during export and restored after. No scene copy needed.
- **Unity/VRChat Ready**: `FBX_SCALE_ALL`, no animation bake, `armature_nodetype='NULL'`, and other Unity-optimal defaults

### Armature Diff Export *(Work in Progress)*

Calculates armature differences and exports them:

- **Difference Calculation**: Detects differences between armature states
- **Coordinate Space**: Converts coordinate spaces correctly for accurate results

## Screenshots

Blender 5.3, sidebar tab **Nyarc VRCat Tools**.

| Quick Access and sections | Pose Mode Bone Editor | Pose History |
|---|---|---|
| <img src="docs/screenshots/01_overview.png" alt="Quick Access armature picker and closed sections" width="280"> | <img src="docs/screenshots/02_pose_mode_bone_editor.png" alt="Pose Mode Bone Editor" width="280"> | <img src="docs/screenshots/04_pose_history.png" alt="Pose History entries" width="280"> |
| **Transform Presets** | **Armature Diff Export** | **Clean Export** |
| <img src="docs/screenshots/03_transform_presets.png" alt="Transform Presets list" width="280"> | <img src="docs/screenshots/05_armature_diff_export.png" alt="Armature Diff Export" width="280"> | <img src="docs/screenshots/06_clean_export.png" alt="Clean Export preview and buttons" width="280"> |
| **Shape Key Transfer** | **Mirror Flip** | **Companion Tools** |
| <img src="docs/screenshots/07_shape_key_transfer.png" alt="Shape Key Transfer in Multi-Target Mode" width="280"> | <img src="docs/screenshots/08_mirror_flip.png" alt="Mirror Flip Tools" width="280"> | <img src="docs/screenshots/09_companion_tools.png" alt="Details and Companion Tools" width="280"> |

## Installation

### Automatic (Recommended)

1. Download the latest release ZIP: [Releases](https://github.com/Myarcer/nyarc-vrcat-tools/releases)
2. In Blender: `Edit` → `Preferences` → `Add-ons` → `Install...`
3. Select the downloaded ZIP file
4. Enable "NYARC VRCat Tools" in the add-ons list

### Manual

1. Clone or download this repository
2. Copy the `nyarc_vrcat_tools` folder to your Blender addons directory:
   - **Windows**: `%APPDATA%\Blender Foundation\Blender\[VERSION]\scripts\addons\`
   - **macOS**: `~/Library/Application Support/Blender/[VERSION]/scripts/addons/`
   - **Linux**: `~/.config/blender/[VERSION]/scripts/addons/`

## Updating the Addon

When installing a new version, you need to reload the addon for changes to take effect.

**Method 1: Disable/Enable (Quick)**
1. Go to `Edit` → `Preferences` → `Add-ons`
2. Find "NYARC VRCat Tools"
3. Uncheck the checkbox to disable
4. Check it again to enable
5. New version is now active.

**Method 2: Reload Scripts**
- Press `F3` and search for "Reload Scripts"

**Method 3: Restart Blender**
- Save your work and restart Blender

> **Why is this needed?** Python caches modules, so reloading is required to pick up changes. Disabling and enabling the addon triggers its built-in hot-reload.

## Usage

### Quick Start

1. Open `3D Viewport` → `N Panel` → `Nyarc VRCat Tools`
2. Select your avatar armature in **Quick Access** at the top of the panel. Pose Mode Bone Editor and Clean Export use this armature.
3. Use **Bone Transform Saver** for precise armature modifications
4. Apply **Shape Key Transfer** for facial expression workflows
5. Export differences with **Armature Diff Export**

### Workflows

- **Avatar Setup**: Bone transforms → Shape key transfer → Mirror accessories
- **Precision Export**: Diff calculation → VRChat validation → Final export
- **Team Collaboration**: Preset sharing → Version tracking → Rollback support

## System Requirements

- **Blender**: 4.2.1 LTS, 5.2 LTS and 5.3. v0.3.0 was tested on 4.2.1 and 5.2.5. v0.3.1 was tested on 4.2.1 and 5.3.0. v0.4.0 was tested on 4.2.1 and 5.3.1.
- **Blender 5.0 and 5.1**: no test runs for v0.3.0. On 5.1, Robust Transfer did not load its dependencies. Cause was found on 5.2 and fixed there. See [BLENDER_51_SCIPY_ISSUE.md](BLENDER_51_SCIPY_ISSUE.md).
- **Platform**: Windows, macOS, Linux
- **Memory**: 4GB RAM minimum, 8GB+ recommended for complex avatars

## Documentation

- **[Changelog](CHANGELOG.md)**: Version history
- **[Contributing Guidelines](CONTRIBUTING.md)**: How to contribute
- **[License](LICENSE)**: GPL-3.0

## Contributing

See [Contributing Guidelines](CONTRIBUTING.md) for details.

**Development Setup**
1. Fork this repository
2. Create a feature branch: `git checkout -b feature/my-feature`
3. Make your changes and test thoroughly
4. Commit with descriptive messages: `git commit -m "feat: add my feature"`
5. Push and open a Pull Request

## License

This project is licensed under the GNU General Public License v3.0. See [LICENSE](LICENSE) for details.

Incorporates code from [Robust Weight Transfer](https://github.com/sentfromspacevr/robust-weight-transfer) (GPL-3.0) and takes inspiration from [RinvosBlendshapeTransfer](https://github.com/neongm/RinvosBlendshapeTransfer).

## Acknowledgments

- **VRChat Community** for feedback and feature requests
- **Blender Foundation** for the 3D creation platform
- **[CATS Blender Plugin](https://git.neoneko.org/NeoNeko/Cats-Blender-Plugin/releases)** for workflow inspiration and FBX export settings reference (end of life, final release 5.3.1.0 for Blender 5.2 LTS and 5.3)
- **[Avatar Toolkit](https://github.com/teamneoneko/Avatar-Toolkit)** for the CATS-successor reference (archived)
- **[SENT Robust Weight Transfer](https://github.com/sentfromspacevr/robust-weight-transfer)** for the harmonic inpainting shape key transfer algorithm
- **[RinvosBlendshapeTransfer](https://github.com/neongm/RinvosBlendshapeTransfer)** for ideas on standard blendshape transfer

## Support

- **Issues**: [GitHub Issues](https://github.com/Myarcer/nyarc-vrcat-tools/issues)
- **Discussions**: [GitHub Discussions](https://github.com/Myarcer/nyarc-vrcat-tools/discussions)

---

Made for the VRChat community.
