# Operators of Shape Key Transfer, and the handler that copies source key values to the targets.

from collections import Counter
from typing import TYPE_CHECKING, Literal

import bpy
from bpy.app.handlers import persistent
from bpy.types import Context, Depsgraph, Object, Operator, Scene

from ..common import OpResult, nyarc_props
from . import robust
from .geometry import has_key, mesh_of
from .masks import apply_mask, clear_match_quality, generate_mask, mask_name
from .props import (
    Editing,
    ShapeKeyProps,
    dropdown_and_list,
    edit_state,
    mask_target,
    picked_key,
    redraw_view3d,
    schedule_enter_weight_paint,
    selection_target,
    set_edit_state,
    sync_targets,
)
from .robust.solver import RobustSettings, auto_tune_distance, transfer_robust
from .surface_deform import (
    KeyPolicy,
    MaskReady,
    TransferResult,
    bind_session,
    key_policy,
    object_mode,
    prepare_for_bind,
    surface_deform_settings,
    transfer_surface_deform,
)

Outcome = Literal["DONE", "SKIPPED", "FAILED"]


def _cancel(op: Operator, text: str, level: Literal["ERROR", "WARNING"] = "ERROR") -> OpResult:
    op.report({level}, text)
    return {"CANCELLED"}


def _leave_weight_paint(context: Context) -> None:
    # Weight Paint shows the smoothing mask, so a new transfer or mask closes it first.
    if context.mode == "PAINT_WEIGHT":
        bpy.ops.object.mode_set(mode="OBJECT")


def _clear_colors(obj: Object | None) -> None:
    if obj and obj.type == "MESH":
        clear_match_quality(obj)


def _view_layer_error(context: Context, objects: tuple[Object, ...]) -> str | None:
    # Surface Deform must select each object. Blender cannot select an object in an excluded collection.
    view_layer = context.view_layer
    assert view_layer is not None
    outside = [obj.name for obj in objects if obj.name not in view_layer.objects]
    return (
        f"'{outside[0]}' is not in the view layer. Include its collection in the Outliner"
        if outside
        else None
    )


def _robust_settings(
    op: Operator, props: ShapeKeyProps, source: Object, target: Object, *, single: bool
) -> RobustSettings:
    """Settings of one Robust Transfer. Auto-tune measures each target again."""
    distance = props.robust_distance_threshold
    tuned = auto_tune_distance(source, target) if props.robust_auto_tune_distance else None
    if tuned is not None:
        distance = tuned
        op.report({"INFO"}, f"Auto-tuned distance for '{target.name}': {tuned:.4f}m")
    elif props.robust_auto_tune_distance and single:
        op.report({"WARNING"}, f"Auto-tune failed for '{target.name}', using manual value")
    return RobustSettings(
        distance=distance,
        normal=props.robust_normal_threshold,
        laplacian="POINT_CLOUD" if props.robust_use_pointcloud else "MESH",
        smooth_iterations=props.robust_smooth_iterations,
        handle_islands=props.robust_handle_islands,
        # Debug colors show only after a single transfer.
        show_debug=single and props.robust_show_debug,
    )


class _Undoable:
    bl_options = {"REGISTER", "UNDO"}


class _KeyFlags(_Undoable):
    if TYPE_CHECKING:
        override_existing: bool
        skip_existing: bool
    else:
        override_existing: bpy.props.BoolProperty(
            name="Override Existing",
            description="Replace existing shape keys with the same name",
            default=False,
        )
        skip_existing: bpy.props.BoolProperty(
            name="Skip Existing",
            description="Skip transfer if shape key already exists on target",
            default=False,
        )


class MESH_OT_transfer_shape_key(_KeyFlags, Operator):
    """Transfer the selected shape key using Surface Deform modifier (with automatic mesh compatibility)"""

    bl_idname = "mesh.transfer_shape_key"
    bl_label = "Transfer Shape Key"

    def execute(self, context: Context) -> OpResult:
        _leave_weight_paint(context)
        props = nyarc_props(context)
        source, key = props.shapekey_source_object, picked_key(props)
        _clear_colors(props.shapekey_target_object)
        target = selection_target(props, context)
        if target and not props.shapekey_target_object:
            self.report({"INFO"}, f"Using selected mesh '{target.name}' as target")
        if not (source and target and key):
            return _cancel(
                self, "Please select source object, target object (or select in viewport), and shape key"
            )
        if error := _view_layer_error(context, (source, target)):
            return _cancel(self, error)
        policy = key_policy(skip=self.skip_existing, override=self.override_existing)
        with bind_session(self, context, source, [target]) as working:
            result = transfer_surface_deform(
                self, working, target, key, surface_deform_settings(props, policy)
            )
        return self._finish(context, result, key, target)

    def _finish(self, context: Context, result: TransferResult, key: str, target: Object) -> OpResult:
        match result:
            case "SKIPPED":
                self.report({"INFO"}, f"Skipped '{key}' on '{target.name}' (already exists)")
            case MaskReady(group=group):
                # A mode change from the sidebar fails, so a timer enters Weight Paint on the new mask.
                assert context.view_layer is not None
                context.view_layer.objects.active = target
                schedule_enter_weight_paint(target, group)
                self.report({"INFO"}, "Transfer complete — entering Weight Paint mode to edit mask")
            case "DONE" | "FAILED":
                pass
        return {"CANCELLED"} if result == "FAILED" else {"FINISHED"}


class MESH_OT_batch_transfer_shape_keys(_KeyFlags, Operator):
    """Transfer selected shape keys to all target meshes (with automatic mesh compatibility)"""

    bl_idname = "mesh.batch_transfer_shape_keys"
    bl_label = "Batch Transfer Shape Keys"

    def execute(self, context: Context) -> OpResult:
        _leave_weight_paint(context)
        props = nyarc_props(context)
        source, targets = props.shapekey_source_object, self._targets(context, props)
        if isinstance(targets, str) or source is None:
            return _cancel(self, targets if isinstance(targets, str) else "")
        outcomes: Counter[Outcome] = Counter()
        with bind_session(self, context, source, targets) as working:
            for key in props.get_selected_shape_keys():
                for target in targets:
                    outcome = self._transfer(props, working, target, key)
                    if outcome == "FAILED":
                        self.report({"WARNING"}, f"Failed: '{key}' → '{target.name}'")
                    outcomes[outcome] += 1
        done, skipped, failed = outcomes["DONE"], outcomes["SKIPPED"], outcomes["FAILED"]
        if not (done or skipped):
            return _cancel(self, f"Batch transfer failed: 0 successful, {failed} failed")
        extra = (f", {skipped} skipped" if skipped else "") + (f", {failed} failed" if failed else "")
        self.report({"INFO"}, f"Batch transfer complete: {done} successful{extra}")
        return {"FINISHED"}

    def _targets(self, context: Context, props: ShapeKeyProps) -> list[Object] | str:
        """Targets that the batch transfers to, or the error text."""
        source, targets = props.shapekey_source_object, props.get_target_objects_list()
        if source is None or not targets:
            return "No source object selected" if source is None else "No target objects found"
        for target in targets:
            _clear_colors(target)
        if not props.get_selected_shape_keys():
            return "No shape keys selected"
        robust_on = props.shapekey_use_robust_transfer
        if robust_on and not robust.DEPENDENCIES_AVAILABLE:
            # The meshes get their bind preparation before the dependency check, and its modifiers stay.
            for obj in (source, *targets):
                prepare_for_bind(obj)
            return "Robust transfer dependencies not installed. Click 'Install Dependencies' button."
        return targets if robust_on else self._in_view_layer(context, source, targets)

    def _in_view_layer(self, context: Context, source: Object, targets: list[Object]) -> list[Object] | str:
        if error := _view_layer_error(context, (source,)):
            return error
        inside = [target for target in targets if not _view_layer_error(context, (target,))]
        if len(inside) < len(targets):
            names = ", ".join(target.name for target in targets if target not in inside)
            self.report({"WARNING"}, f"Skipped targets that are not in the view layer: {names}")
        return inside or "No target objects in the view layer"

    def _transfer(self, props: ShapeKeyProps, source: Object, target: Object, key: str) -> Outcome:
        policy = key_policy(skip=self.skip_existing, override=self.override_existing)
        if not props.shapekey_use_robust_transfer:
            result = transfer_surface_deform(
                self, source, target, key, surface_deform_settings(props, policy)
            )
            return "DONE" if isinstance(result, MaskReady) else result
        if has_key(target, key):
            if policy != "OVERRIDE":
                reason = "already exists" if policy == "SKIP" else "exists, override not enabled"
                self.report(
                    {"INFO" if policy == "SKIP" else "WARNING"},
                    f"Skipped '{key}' on '{target.name}' ({reason})",
                )
                return "SKIPPED"
            # Robust batch removes the old key first. Surface Deform removes it after the new key exists.
            keys = mesh_of(target).shape_keys
            assert keys is not None
            target.shape_key_remove(keys.key_blocks[key])
            self.report({"INFO"}, f"Overriding existing shape key '{key}' on '{target.name}'")
        settings = _robust_settings(self, props, source, target, single=False)
        return "DONE" if transfer_robust(self, source, target, key, settings) else "FAILED"


class MESH_OT_transfer_shape_key_robust(_Undoable, Operator):
    """Transfer shape key using robust harmonic inpainting"""

    bl_idname = "mesh.transfer_shape_key_robust"
    bl_label = "Robust Transfer Shape Key"

    # Scripts may pass these. The transfer reads the scene properties instead.
    if TYPE_CHECKING:
        distance_threshold: float
        normal_threshold: float
        use_pointcloud: bool
        smooth_iterations: int
        show_debug: bool
        handle_islands: bool
    else:
        distance_threshold: bpy.props.FloatProperty(
            name="Distance Threshold",
            description="Maximum spatial distance for valid match (meters)",
            default=0.05,
            min=0.0001,
            max=0.1,
            precision=4,
        )
        normal_threshold: bpy.props.FloatProperty(
            name="Normal Threshold",
            description="Minimum normal alignment (cosine, 0=opposite, 1=parallel)",
            default=0.5,
            min=0.0,
            max=1.0,
            precision=3,
        )
        use_pointcloud: bpy.props.BoolProperty(
            name="Point Cloud Laplacian",
            description="Use distance-based smoothing (more robust, slower)",
            default=False,
        )
        smooth_iterations: bpy.props.IntProperty(
            name="Post-Smooth Iterations",
            description="Additional smoothing passes (0 recommended)",
            default=0,
            min=0,
            max=10,
        )
        show_debug: bpy.props.BoolProperty(
            name="Show Match Quality Debug",
            description="Create vertex colors showing match quality",
            default=False,
        )
        handle_islands: bpy.props.BoolProperty(
            name="Handle Unmatched Islands",
            description=(
                "Automatically handle disconnected mesh parts with poor matches (buttons, patches, etc.)"
            ),
            default=True,
        )

    def execute(self, context: Context) -> OpResult:
        with object_mode(context):
            return self._transfer(context)

    def _transfer(self, context: Context) -> OpResult:
        if not robust.DEPENDENCIES_AVAILABLE:
            self.report({"ERROR"}, f"Missing dependencies: {', '.join(robust.get_import_errors())}")
            return _cancel(self, "Click 'Install Robust Dependencies' button to install")
        props = nyarc_props(context)
        source, target, key = (
            props.shapekey_source_object,
            selection_target(props, context),
            picked_key(props),
        )
        error = "No source object selected" if source is None else None
        error = error or ("No target object selected" if target is None else None)
        error = error or ("No shape key selected" if key is None else None)
        if error or source is None or target is None or key is None:
            return _cancel(self, error or "")
        policy = key_policy(skip=props.shapekey_skip_existing, override=props.shapekey_override_existing)
        if has_key(target, key) and policy != "OVERRIDE":
            return self._existing(policy, target, key)
        settings = _robust_settings(self, props, source, target, single=True)
        done = transfer_robust(self, source, target, key, settings)
        if done:
            self.report({"INFO"}, f"Robust transfer complete: '{key}'")
        return {"FINISHED"} if done else _cancel(self, "Robust transfer failed")

    def _existing(self, policy: KeyPolicy, target: Object, key: str) -> OpResult:
        if policy == "SKIP":
            self.report({"INFO"}, f"Skipped '{key}' - already exists on {target.name}")
            return {"FINISHED"}
        message = f"'{key}' already exists on {target.name}. Enable Override to replace it."
        return _cancel(self, message, "WARNING")


class MESH_OT_auto_tune_distance_threshold(_Undoable, Operator):
    """Automatically determine optimal distance threshold based on mesh spacing"""

    bl_idname = "mesh.auto_tune_distance_threshold"
    bl_label = "Auto-Tune Distance"

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        source, target = props.shapekey_source_object, selection_target(props, context)
        if not (source and target):
            return _cancel(self, "Select source and target objects first", "WARNING")
        value = auto_tune_distance(source, target)
        if value is None:
            return _cancel(self, "Auto-tune failed (check that scipy is installed)")
        props.robust_distance_threshold = value
        self.report({"INFO"}, f"Distance threshold set to {value:.4f}m (2× median)")
        return {"FINISHED"}


class MESH_OT_generate_smoothing_mask(_Undoable, Operator):
    bl_idname = "mesh.generate_smoothing_mask"
    bl_label = "Generate Smoothing Mask"
    bl_description = (
        "Analyze shape key displacement and create a weight-painted mask for smoothing "
        "(red = smooth, blue = preserve)"
    )

    def execute(self, context: Context) -> OpResult:
        _leave_weight_paint(context)
        props = nyarc_props(context)
        target, key = mask_target(props, context), picked_key(props)
        if target and not props.shapekey_target_object:
            self.report({"INFO"}, f"Using active mesh '{target.name}' as target")
        if not (target and key):
            return _cancel(self, "Please select target object and shape key")
        _clear_colors(target)
        islands = (
            props.shapekey_partial_island_threshold if props.shapekey_partial_island_mode != "NONE" else None
        )
        blur = props.shapekey_blur_iterations if props.shapekey_auto_blur_mask else 0
        group = generate_mask(target, key, props.shapekey_smooth_boundary_width, blur, islands)
        if group is None:
            return _cancel(self, "Failed to generate smoothing mask")
        try:
            _enter_weight_paint(context, target, group)
        except RuntimeError as error:
            self.report(
                {"WARNING"}, f"Mask created but couldn't switch to Weight Paint mode: {str(error)[:50]}"
            )
            return {"FINISHED"}
        self.report(
            {"INFO"},
            f"Smoothing mask created: '{group}' - Edit weights in Weight Paint mode "
            "(Red=smooth, Blue=preserve)",
        )
        return {"FINISHED"}


def _enter_weight_paint(context: Context, target: Object, group: str) -> None:
    assert context.view_layer is not None
    if context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.select_all(action="DESELECT")
    target.select_set(state=True)
    context.view_layer.objects.active = target
    target.vertex_groups.active_index = target.vertex_groups[group].index
    bpy.ops.object.mode_set(mode="WEIGHT_PAINT")


def _smooth(props: ShapeKeyProps, target: Object, key: str) -> bool:
    """Smooth key on target by its mask, then show the key at full value."""
    if not apply_mask(target, key, props.shapekey_smooth_iterations):
        return False
    keys = mesh_of(target).shape_keys
    if keys and key in keys.key_blocks:
        keys.key_blocks[key].value = 1.0
    mesh_of(target).update()
    return True


class MESH_OT_apply_smoothing_mask(_Undoable, Operator):
    """Apply Laplacian smoothing to the shape key using the vertex group weights (run after editing mask)"""

    bl_idname = "mesh.apply_smoothing_mask"
    bl_label = "Apply Smoothing"

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        target, key = mask_target(props, context), picked_key(props)
        if not (target and key):
            return _cancel(self, "Please select target object and shape key")
        _clear_colors(target)
        if mask_name(key) not in target.vertex_groups:
            return _cancel(self, f"Vertex group '{mask_name(key)}' not found. Generate mask first.")
        # The smoothing writes key data, which needs Object Mode. Weight Paint comes back after.
        mode = context.mode
        if mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        if not _smooth(props, target, key):
            return _cancel(self, "Failed to apply smoothing")
        redraw_view3d(context)
        if mode == "PAINT_WEIGHT":
            bpy.ops.object.mode_set(mode="WEIGHT_PAINT")
        self.report(
            {"INFO"}, f"Smoothing applied successfully with {props.shapekey_smooth_iterations} iterations"
        )
        return {"FINISHED"}


class MESH_OT_apply_all_smoothing(_Undoable, Operator):
    bl_idname = "mesh.apply_all_smoothing"
    bl_label = "Apply All Smoothing"
    bl_description = (
        "Apply Laplacian smoothing using all pending Smooth_ masks across all target objects "
        "and selected shape keys"
    )

    def execute(self, context: Context) -> OpResult:
        _leave_weight_paint(context)
        props = nyarc_props(context)
        targets, keys = props.get_target_objects_list(), props.get_selected_shape_keys()
        if not (targets and keys):
            return _cancel(self, "No targets or shape keys selected")
        applied = failed = 0
        for target in targets:
            for key in keys:
                if mask_name(key) not in target.vertex_groups:
                    continue
                if _smooth(props, target, key):
                    applied += 1
                else:
                    failed += 1
                    self.report({"WARNING"}, f"Failed smoothing '{key}' on '{target.name}'")
        redraw_view3d(context)
        if not applied:
            return _cancel(self, "No smoothing masks found to apply", "WARNING")
        extra = f", {failed} failed" if failed else ""
        self.report({"INFO"}, f"Applied smoothing to {applied} shape key(s){extra}")
        return {"FINISHED"}


class MESH_OT_delete_smoothing_mask(_Undoable, Operator):
    """Delete the smoothing mask vertex group for the current shape key"""

    bl_idname = "mesh.delete_smoothing_mask"
    bl_label = "Delete Mask"

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        target, key = mask_target(props, context), picked_key(props)
        if not (target and key):
            return _cancel(self, "Please select target object and shape key")
        if mask_name(key) not in target.vertex_groups:
            return _cancel(self, f"No mask found for '{key}'", "WARNING")
        target.vertex_groups.remove(target.vertex_groups[mask_name(key)])
        self.report({"INFO"}, f"Deleted smoothing mask '{mask_name(key)}'")
        if context.mode == "PAINT_WEIGHT":
            bpy.ops.object.mode_set(mode="OBJECT")
        redraw_view3d(context)
        return {"FINISHED"}


class MESH_OT_add_target_object(_Undoable, Operator):
    """Add all selected mesh objects as targets for batch shape key transfer"""

    bl_idname = "mesh.add_target_object"
    bl_label = "Add Target Objects"

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        meshes = [obj for obj in context.selected_objects if obj.type == "MESH"]
        if not meshes:
            return _cancel(self, "No mesh objects selected")
        source = [obj.name for obj in meshes if obj == props.shapekey_source_object]
        added = [obj.name for obj in meshes if obj.name not in source and props.add_target_object(obj)]
        present = [obj.name for obj in meshes if obj.name not in source + added]
        if not added:
            both = "No new targets added - objects were source or already in list"
            alone = (
                "Cannot add source object(s) as targets"
                if source
                else "All selected objects already in target list"
            )
            return _cancel(self, both if source and present else alone, "WARNING")
        many = f"Added {len(added)} targets: {', '.join(added[:3])}"
        self.report({"INFO"}, f"Added '{added[0]}' as target" if len(added) == 1 else many)
        if source:
            self.report({"WARNING"}, f"Skipped source object(s): {', '.join(source)}")
        if present:
            self.report({"WARNING"}, f"Already in target list: {', '.join(present[:3])}")
        return {"FINISHED"}


class MESH_OT_remove_target_object(_Undoable, Operator):
    """Remove this target object from the batch transfer list"""

    bl_idname = "mesh.remove_target_object"
    bl_label = "Remove Target Object"

    if TYPE_CHECKING:
        index: int
    else:
        index: bpy.props.IntProperty(name="Index", description="Index of the target object to remove")

    def execute(self, context: Context) -> OpResult:
        if not nyarc_props(context).remove_target_object(self.index):
            return _cancel(self, "Failed to remove target object")
        self.report({"INFO"}, "Target object removed")
        return {"FINISHED"}


class MESH_OT_clear_target_objects(_Undoable, Operator):
    """Remove all target objects from the batch transfer list"""

    bl_idname = "mesh.clear_target_objects"
    bl_label = "Clear All Targets"

    def execute(self, context: Context) -> OpResult:
        nyarc_props(context).clear_target_objects()
        self.report({"INFO"}, "All target objects cleared")
        return {"FINISHED"}


class MESH_OT_update_shape_key_list(_Undoable, Operator):
    """Refresh the shape key list from the source object"""

    bl_idname = "mesh.update_shapekey_list"
    bl_label = "Update Shape Key List"

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        props.update_shape_key_selections(context)
        count = len(props.shapekey_selected_keys)
        found = f"Updated shape key list ({count} keys found)"
        self.report({"INFO"}, found if count else "No shape keys found in source object")
        return {"FINISHED"}


class MESH_OT_select_all_shape_keys(_Undoable, Operator):
    """Select or deselect all shape keys"""

    bl_idname = "mesh.select_all_shapekeys"
    bl_label = "Select All Shape Keys"

    if TYPE_CHECKING:
        select: bool
    else:
        select: bpy.props.BoolProperty(
            name="Select", description="True to select all, False to deselect all", default=True
        )

    def execute(self, context: Context) -> OpResult:
        for item in nyarc_props(context).shapekey_selected_keys:
            item.selected = self.select
        self.report({"INFO"}, f"{'Selected' if self.select else 'Deselected'} all shape keys")
        return {"FINISHED"}


class MESH_OT_prepare_mesh_compatibility(_Undoable, Operator):
    bl_idname = "mesh.prepare_mesh_compatibility"
    bl_label = "Prepare Mesh"
    bl_description = (
        "Prepare the selected mesh for Surface Deform compatibility "
        "(triangulate N-gons, fix non-manifold edges)"
    )

    def execute(self, context: Context) -> OpResult:
        obj = context.active_object
        if obj is None or obj.type != "MESH":
            return _cancel(self, "Please select a mesh object")
        with object_mode(context):
            changed, modifier = prepare_for_bind(obj)
        added = " (1 modifier(s) added)" if modifier else ""
        done = f"Mesh '{obj.name}' prepared successfully{added}"
        self.report({"INFO"}, done if changed else f"Mesh '{obj.name}' is already compatible")
        return {"FINISHED"}


def _reset_values(objects: list[Object]) -> None:
    for obj in objects:
        keys = mesh_of(obj).shape_keys
        for key in keys.key_blocks if keys else ():
            if key.name != "Basis":
                key.value = 0.0


def _reset_edit_keys(props: ShapeKeyProps) -> None:
    """Set every key except Basis to 0 on source, target dropdown and target list."""
    source = props.shapekey_source_object
    _reset_values([*([source] if source else []), *dropdown_and_list(props)])


class MESH_OT_set_quick_edit_target(_Undoable, Operator):
    """Set this mesh as the target for quick shape key editing"""

    bl_idname = "mesh.set_quick_edit_target"
    bl_label = "Set Quick Edit Target"

    if TYPE_CHECKING:
        target_name: str
    else:
        target_name: bpy.props.StringProperty(
            name="Target Name", description="Name of the target object to set"
        )

    def execute(self, context: Context) -> OpResult:
        target = bpy.data.objects.get(self.target_name)
        if target is None or target.type != "MESH":
            return _cancel(self, f"Object '{self.target_name}' not found or not a mesh")
        nyarc_props(context).shapekey_edit_target_mesh = target
        return {"FINISHED"}


class MESH_OT_enter_shapekey_edit(_Undoable, Operator):
    bl_idname = "mesh.enter_shapekey_edit"
    bl_label = "Edit Shape Key"
    bl_description = (
        "Select the target mesh, activate the chosen shape key, enter edit/sculpt mode, "
        "and optionally enable symmetry"
    )

    if TYPE_CHECKING:
        target_name: str
        shape_key_name: str
    else:
        target_name: bpy.props.StringProperty(
            name="Target Name",
            description="Target mesh name (optional, overrides selected target)",
            default="",
        )
        shape_key_name: bpy.props.StringProperty(
            name="Shape Key Name",
            description="Shape key to activate (optional, overrides active index)",
            default="",
        )

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        found = self._find(props)
        if isinstance(found, str):
            return _cancel(self, found)
        target, index = found
        keys = mesh_of(target).shape_keys
        assert keys is not None
        key = keys.key_blocks[index]
        _reset_edit_keys(props)
        # The same edit button pressed again closes the edit.
        if edit_state(props) == Editing(key.name, target.name):
            set_edit_state(props, None)
            if context.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            self.report({"INFO"}, f"Exited edit for '{key.name}'")
            return {"FINISHED"}
        set_edit_state(props, Editing(key.name, target.name))
        key.value = 1.0
        target.active_shape_key_index = index
        source = props.shapekey_source_object
        source_keys = mesh_of(source).shape_keys if source else None
        if source_keys and key.name in source_keys.key_blocks:
            source_keys.key_blocks[key.name].value = 1.0
        self._enter(context, props, target)
        axes = [axis for axis, on in zip("XYZ", _symmetry(props), strict=True) if on]
        symmetry = f" | Symmetry: {', '.join(axes)}" if axes else ""
        mode = props.shapekey_edit_mode_type
        self.report({"INFO"}, f"Editing '{key.name}' on '{target.name}' in {mode} mode{symmetry}")
        return {"FINISHED"}

    def _find(self, props: ShapeKeyProps) -> tuple[Object, int] | str:
        """Target mesh and key index, or the error text."""
        name = self.target_name
        target = bpy.data.objects.get(name) if name else props.shapekey_edit_target_mesh
        if target is None or target.type != "MESH":
            return (
                f"Object '{name}' not found or not a mesh" if name else "No target mesh selected for editing"
            )
        keys = mesh_of(target).shape_keys
        key_name = self.shape_key_name
        index = keys.key_blocks.find(key_name) if keys and key_name else target.active_shape_key_index or 0
        if keys is None or index < 0:
            return (
                f"Shape key '{key_name}' not found on '{target.name}'"
                if keys
                else f"'{target.name}' has no shape keys"
            )
        return (target, index) if index < len(keys.key_blocks) else "Invalid shape key index"

    def _enter(self, context: Context, props: ShapeKeyProps, target: Object) -> None:
        assert context.view_layer is not None
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")
        target.select_set(state=True)
        context.view_layer.objects.active = target
        context.view_layer.update()
        bpy.ops.object.mode_set(mode=props.shapekey_edit_mode_type)
        obj = context.object
        if obj and obj.type == "MESH":
            mesh = mesh_of(obj)
            mesh.use_mirror_x, mesh.use_mirror_y, mesh.use_mirror_z = _symmetry(props)


def _symmetry(props: ShapeKeyProps) -> tuple[bool, bool, bool]:
    return props.shapekey_edit_symmetry_x, props.shapekey_edit_symmetry_y, props.shapekey_edit_symmetry_z


class MESH_OT_exit_shapekey_edit(_Undoable, Operator):
    """Return to object mode from shape key editing"""

    bl_idname = "mesh.exit_shapekey_edit"
    bl_label = "Exit Shape Key Edit"

    @classmethod
    def poll(cls, context: Context) -> bool:
        return context.mode in ("EDIT_MESH", "SCULPT")

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        _reset_edit_keys(props)
        set_edit_state(props, None)
        bpy.ops.object.mode_set(mode="OBJECT")
        self.report({"INFO"}, "Exited shape key edit mode")
        return {"FINISHED"}


class MESH_OT_sync_shape_key_value(_Undoable, Operator):
    bl_idname = "mesh.sync_shape_key_value"
    bl_label = "Sync Shape Key Value"
    bl_description = (
        "Synchronize shape key value between source and target meshes "
        "(with live preview for targets without transferred keys)"
    )

    if TYPE_CHECKING:
        shape_key_name: str
        shape_key_value: float
    else:
        shape_key_name: bpy.props.StringProperty(
            name="Shape Key Name", description="Name of the shape key to sync"
        )
        shape_key_value: bpy.props.FloatProperty(
            name="Shape Key Value",
            description="Value to set for the shape key",
            default=0.0,
            min=0.0,
            max=1.0,
        )

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        source = props.shapekey_source_object
        if not props.shapekey_sync_enabled or source is None or mesh_of(source).shape_keys is None:
            return {"FINISHED"}
        assert context.view_layer is not None
        _set_value([source], self.shape_key_name, self.shape_key_value)
        context.view_layer.update()
        _set_value(list(sync_targets(props, context)), self.shape_key_name, self.shape_key_value)
        return {"FINISHED"}


def _set_value(objects: list[Object], key_name: str, value: float) -> None:
    for obj in objects:
        keys = mesh_of(obj).shape_keys
        if keys and key_name in keys.key_blocks:
            keys.key_blocks[key_name].value = value


class MESH_OT_reset_shape_key_values(_Undoable, Operator):
    """Reset all shape key values to 0.0"""

    bl_idname = "mesh.reset_shape_key_values"
    bl_label = "Reset All Values"

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        source = props.shapekey_source_object
        if source is None or mesh_of(source).shape_keys is None:
            return {"FINISHED"}
        _reset_values([source, *sync_targets(props, context)])
        self.report({"INFO"}, "All shape key values reset to 0.0")
        return {"FINISHED"}


class MESH_OT_clear_live_preview_modifiers(_Undoable, Operator):
    """Remove any temporary modifiers created during shape key preview"""

    bl_idname = "mesh.clear_live_preview_modifiers"
    bl_label = "Clear Preview Modifiers"

    def execute(self, context: Context) -> OpResult:
        cleared = 0
        for target in sync_targets(nyarc_props(context), context):
            for modifier in list(target.modifiers):
                if modifier.name.startswith(("LivePreview_", "PreviewBase_", "SurfaceDeform_")):
                    target.modifiers.remove(modifier)
                    cleared += 1
        self.report(
            {"INFO"}, f"Cleared {cleared} preview modifier(s)" if cleared else "No preview modifiers found"
        )
        return {"FINISHED"}


class MESH_OT_toggle_live_sync(_Undoable, Operator):
    """Enable/disable automatic shape key synchronization between source and targets"""

    bl_idname = "mesh.toggle_live_sync"
    bl_label = "Toggle Live Sync"

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        props.shapekey_sync_enabled = not props.shapekey_sync_enabled
        # The panel checkbox sets only the property, so the handler stays registered and reads it.
        register_handlers()
        self.report({"INFO"}, f"Live sync {'enabled' if props.shapekey_sync_enabled else 'disabled'}")
        return {"FINISHED"}


# Source key values at the last handler run. A value that moves more than 0.001 goes to the targets.
_previous_values: dict[str, float] = {}


@persistent
def shape_key_sync_handler(scene: Scene, _depsgraph: Depsgraph | None = None) -> None:
    global _previous_values
    props: ShapeKeyProps | None = getattr(scene, "nyarc_tools_props", None)
    source = props.shapekey_source_object if props and props.shapekey_sync_enabled else None
    keys = mesh_of(source).shape_keys if source else None
    targets = sync_targets(props, bpy.context) if props and keys else set[Object]()
    if not (keys and targets):
        return
    current = {key.name: key.value for key in keys.key_blocks if key.name != "Basis"}
    for name, value in current.items():
        if abs(value - _previous_values.get(name, 0.0)) > 0.001:
            _set_value(list(targets), name, value)
    _previous_values = current


def register_handlers() -> None:
    if shape_key_sync_handler not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(shape_key_sync_handler)


def unregister_handlers() -> None:
    if shape_key_sync_handler in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(shape_key_sync_handler)


CLASSES = (
    MESH_OT_transfer_shape_key,
    MESH_OT_batch_transfer_shape_keys,
    MESH_OT_transfer_shape_key_robust,
    MESH_OT_auto_tune_distance_threshold,
    robust.MESH_OT_install_robust_dependencies,
    MESH_OT_generate_smoothing_mask,
    MESH_OT_apply_smoothing_mask,
    MESH_OT_apply_all_smoothing,
    MESH_OT_delete_smoothing_mask,
    MESH_OT_add_target_object,
    MESH_OT_remove_target_object,
    MESH_OT_clear_target_objects,
    MESH_OT_update_shape_key_list,
    MESH_OT_select_all_shape_keys,
    MESH_OT_prepare_mesh_compatibility,
    MESH_OT_set_quick_edit_target,
    MESH_OT_enter_shapekey_edit,
    MESH_OT_exit_shapekey_edit,
    MESH_OT_sync_shape_key_value,
    MESH_OT_reset_shape_key_values,
    MESH_OT_clear_live_preview_modifiers,
    MESH_OT_toggle_live_sync,
)
