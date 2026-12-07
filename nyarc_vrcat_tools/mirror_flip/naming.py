# Side names for mirror flip.
# Finds side markers in bone and object names and writes names for opposite side.
# No Blender import here, so rules run in plain Python.

import re
from dataclasses import dataclass
from typing import Literal

Axis = Literal["X", "Y", "Z"]


@dataclass(frozen=True)
class _Sides:
    # First entry of each pair is side at positive axis end.
    letters: tuple[str, str]
    words: tuple[str, str]
    positive: str
    negative: str


# Avatars face -Y in Blender, so +X is left hand, +Z is up and -Y is front.
_AXIS_SIDES: dict[Axis, _Sides] = {
    "X": _Sides(letters=("L", "R"), words=("Left", "Right"), positive="L", negative="R"),
    "Y": _Sides(letters=("F", "B"), words=("Front", "Back"), positive="B", negative="F"),
    "Z": _Sides(letters=("U", "D"), words=("Up", "Down"), positive="U", negative="D"),
}

_SEPARATORS = r"._\- "
_START = rf"(?:^|(?<=[{_SEPARATORS}]))"
_END = rf"(?=[{_SEPARATORS}]|$)"


def _build_rule(axis: Axis) -> tuple[re.Pattern[str], dict[str, str]]:
    """Return (compiled pattern, token -> opposite token) for one axis."""
    sides = _AXIS_SIDES[axis]
    first, second = sides.letters
    upper = f"[{first}{second}]"
    lower = f"[{first.lower()}{second.lower()}]"

    opposite: dict[str, str] = {}
    words: list[str] = []
    for word_a, word_b in (sides.words, sides.words[::-1]):
        for form in (str.capitalize, str.lower, str.upper):
            opposite[form(word_a)] = form(word_b)
            words.append(form(word_a))
    for letter_a, letter_b in ((first, second), (second, first)):
        opposite[letter_a] = letter_b
        opposite[letter_a.lower()] = letter_b.lower()

    # Side words count when they stand alone or sit on camelCase borders: "LeftArm", "Hair_Left_01",
    # "mixamorig:LeftArm", "ArmLeft". "Bright" and "Leftover" do not count.
    word_rule = rf"(?:(?<![A-Za-z])|(?<=[a-z0-9])(?=[A-Z]))(?:{'|'.join(words)})(?![a-z])"
    # Single letters between separators: "Arm.L", "L_Arm", "Hair_L_01", "Breast_L.001", "l_Ribbon".
    alone_rule = rf"{_START}(?:{upper}|{lower}){_END}"
    rules = [word_rule, alone_rule]

    if axis == "X":
        # Letter rules without separators on both sides are safe only for L and R.
        # F, B, U and D start too many other name parts ("Hair_B1" is hair variant B).
        rules += [
            # Letter, then digit or capitalized word: "Hair_side_L1", "Hips_LPre", "LHand".
            # "Hair_Root", "Leg_Lower" and "Mesh_LOD" do not count.
            rf"{_START}{upper}(?=[0-9]|[A-Z][a-z])",
            # Lower-case letter, then capital letter: "lHand", "rFoot".
            rf"{_START}{lower}(?=[A-Z])",
            # Capital letter at end of camelCase part: "EarL", "EarR_2".
            rf"(?<=[a-z0-9]){upper}{_END}",
            "[左右]",
        ]
        opposite["左"] = "右"
        opposite["右"] = "左"

    return re.compile("|".join(rules)), opposite


_RULES = {axis: _build_rule(axis) for axis in _AXIS_SIDES}

_NUMBER_SUFFIX = re.compile(r"\.\d+$")


def flip_side_name(name: str, axis: Axis = "X") -> str | None:
    """Return name for opposite side, or None when name has no side marker.

    Each side marker changes and keeps its upper or lower case:
    "Hair_side_L1.001" gives "Hair_side_R1.001", "leftArm" gives "rightArm".
    """
    pattern, opposite = _RULES[axis]
    flipped, count = pattern.subn(lambda match: opposite[match.group(0)], name)
    return flipped if count else None


def add_side_to_name(name: str, *, positive_side: bool, axis: Axis = "X") -> str:
    """Return name with side marker added, for names that have none.

    Marker goes before Blender number suffix, so "Ahoge.003" gives "Ahoge.R.003".
    positive_side is True when named bone or object is at positive axis end.
    """
    sides = _AXIS_SIDES[axis]
    marker = "." + (sides.positive if positive_side else sides.negative)
    number = _NUMBER_SUFFIX.search(name)
    if number:
        return name[: number.start()] + marker + number.group(0)
    return name + marker
