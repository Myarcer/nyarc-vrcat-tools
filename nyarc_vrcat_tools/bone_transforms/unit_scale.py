# Preset Unit Scale
# Converts preset bone locations between armatures that use different length units

import math

# A pose bone location is in armature units, but a preset is loaded on other rigs.
# An FBX rig from Unity stores bones in cm under an object scale of 0.01.
# A native Blender rig stores bones in metres at scale 1.0.
# Without this key, a 2.6 cm hip move becomes a 2.6 m move on the metre rig.
SOURCE_WORLD_SCALE_KEY = "source_world_scale"

# Object scales that differ by less than this ratio count as uniform.
_UNIFORM_TOLERANCE = 1e-4


def armature_world_scale(armature):
    """Return (scale, is_uniform) of the armature object in world space."""
    scale = armature.matrix_world.to_scale()
    values = [abs(scale.x), abs(scale.y), abs(scale.z)]
    mean = sum(values) / 3.0
    if mean <= 0.0:
        return 0.0, True
    is_uniform = (max(values) - min(values)) / mean < _UNIFORM_TOLERANCE
    return mean, is_uniform


def unit_factor(source_scale, target_scale):
    """Return the power of ten that converts source armature units to target units."""
    if source_scale <= 0.0 or target_scale <= 0.0:
        return 1.0
    # Only the power of ten tells the unit. A scale of 0.0105 is a cm rig scaled 5 % to fit.
    # So a fit scale keeps its effect on the move, as in presets saved before this key.
    exponent = round(math.log10(source_scale)) - round(math.log10(target_scale))
    return 10.0 ** exponent


def preset_location_factor(preset_data, target_armature):
    """Return (factor, message) for the preset locations on target_armature.

    The message is None when no conversion or warning is needed.
    """
    target_scale, target_uniform = armature_world_scale(target_armature)
    source_scale = preset_data.get(SOURCE_WORLD_SCALE_KEY)
    if source_scale is None:
        # Presets from older versions have no source scale, so they load unchanged.
        return 1.0, None

    if target_scale <= 0.0:
        return 1.0, f"Armature '{target_armature.name}' has zero scale, preset locations load unchanged"

    factor = unit_factor(float(source_scale), target_scale)
    message = None
    if factor != 1.0:
        message = (
            f"Converted preset locations x{factor:g} "
            f"(source armature scale {float(source_scale):g}, target {target_scale:g})"
        )
    if not target_uniform:
        warning = f"Armature '{target_armature.name}' has non-uniform scale, locations use its mean scale"
        message = f"{message}. {warning}" if message else warning
    return factor, message
