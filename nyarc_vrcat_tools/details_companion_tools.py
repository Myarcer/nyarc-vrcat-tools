# Details & Companion Tools: links to the addon pages and to tools that work well with it.

import webbrowser
from typing import TYPE_CHECKING, ClassVar

import bpy
from bpy.types import Context, Operator, UILayout

from .common import Icon, OpResult, nyarc_props, register_classes, set_op_props, unregister_classes

if TYPE_CHECKING:
    from .props import NyarcToolsProperties

_REPO = "https://github.com/Myarcer/nyarc-vrcat-tools"
_CATS_NEONEKO = "https://git.neoneko.org/NeoNeko/Cats-Blender-Plugin/releases"
_VRM = "https://extensions.blender.org/add-ons/vrm/"
_CATS_ORIGINAL = "https://github.com/absolute-quantum/cats-blender-plugin"
_AVATAR_TOOLKIT = "https://github.com/teamneoneko/Avatar-Toolkit"
_WORKFLOW = (
    "1. Import + fix avatar with CATS (NeoNeko)",
    "2. Shape Key Transfer for expressions/visemes",
    "3. Pose Mode Bone Editor for transform presets",
    "4. Clean Export for final VRChat upload",
)


class DetailsProps:
    """Details part of NyarcToolsProperties"""

    if TYPE_CHECKING:
        bone_details_show_ui: bool
        details_deprecated_show: bool
        details_companion_show: bool
        details_workflow_show: bool
    else:
        bone_details_show_ui: bpy.props.BoolProperty(
            name="Show Details & Companion Tools",
            description="Show/hide Details and Companion Tools information panel",
            default=False,
        )
        details_deprecated_show: bpy.props.BoolProperty(
            name="Show Deprecated Tools",
            description="Expand/collapse the list of tools that are no longer developed",
            default=False,
        )
        details_companion_show: bpy.props.BoolProperty(
            name="Show Companion Tools",
            description="Expand/collapse the Recommended Companion Tools section",
            default=False,
        )
        details_workflow_show: bpy.props.BoolProperty(
            name="Show Integration Workflow",
            description="Expand/collapse the Integration Workflow section",
            default=False,
        )


class _OpenPage(Operator):
    bl_options = {"REGISTER"}

    if TYPE_CHECKING:
        url: ClassVar[str]
        opened: ClassVar[str]

    def execute(self, context: Context) -> OpResult:
        webbrowser.open(self.url)
        self.report({"INFO"}, self.opened)
        return {"FINISHED"}


class INFO_OT_open_documentation(_OpenPage):
    """Open VRCat Avatar Tools documentation in web browser"""

    bl_idname = "info.open_documentation"
    bl_label = "Open Documentation"
    url = _REPO + "#readme"
    opened = "Documentation opened in web browser"


class INFO_OT_open_support(_OpenPage):
    """Open support channels and community resources"""

    bl_idname = "info.open_support"
    bl_label = "Get Support"
    url = _REPO + "/issues"
    opened = "Support page opened in web browser"


class INFO_OT_open_nyarc_github(_OpenPage):
    """Open the Nyarc VRCat Tools GitHub repository"""

    bl_idname = "info.open_nyarc_github"
    bl_label = "GitHub Repository"
    url = _REPO
    opened = "GitHub repository opened in web browser"


def _section(layout: UILayout, props: "NyarcToolsProperties", toggle: str, title: str, icon: Icon) -> bool:
    """Draw a header with an open and close arrow. Return True when the section is open."""
    header = layout.row()
    is_open = bool(getattr(props, toggle))
    header.prop(props, toggle, icon="TRIA_DOWN" if is_open else "TRIA_RIGHT", icon_only=True)
    header.label(text=title, icon=icon)
    return is_open


def _draw_tool_link(layout: UILayout, name: str, icon: Icon, summary: str, url: str) -> None:
    """Draw a tool name as a button that opens its page, with one line of text below."""
    col = layout.column(align=True)
    set_op_props(col.operator("wm.url_open", text=name, icon=icon), url=url)
    info = col.row()
    info.scale_y = 0.8
    info.label(text=f"  {summary}")


def _draw_companions(box: UILayout, props: "NyarcToolsProperties") -> None:
    _draw_tool_link(box, "CATS Blender Plugin (NeoNeko)", "ARMATURE_DATA",
                    "Armature fix, bone merge, optimization", _CATS_NEONEKO)
    # The maintainer ended the project with 5.3.1.0, but it still works on current Blender.
    eol = box.row()
    eol.alert = True
    eol.scale_y = 0.8
    eol.label(text="End of life: final release 5.3.1.0, for Blender 5.2 LTS and 5.3", icon="ERROR")
    box.separator(factor=0.5)
    _draw_tool_link(box, "VRM Import/Export", "IMPORT",
                    "VRM format support for shape key and bone workflows", _VRM)
    box.separator(factor=0.5)
    deprecated = box.box()
    if _section(deprecated, props, "details_deprecated_show", "Deprecated (no longer developed)", "ERROR"):
        _draw_tool_link(deprecated, "CATS Blender Plugin (original)", "ARMATURE_DATA",
                        "Replaced by the NeoNeko version above", _CATS_ORIGINAL)
        deprecated.separator(factor=0.5)
        _draw_tool_link(deprecated, "Avatar Toolkit", "ARMATURE_DATA",
                        "Archived by its authors", _AVATAR_TOOLKIT)


def draw_details_ui(layout: UILayout, props: "NyarcToolsProperties") -> None:
    """Draw the Details/Information section about all modules and companion tools"""
    box = layout.box()
    if not _section(box, props, "bone_details_show_ui", "Details & Companion Tools", "INFO"):
        return
    companion = box.box()
    if _section(companion, props, "details_companion_show", "Recommended Companion Tools", "TOOL_SETTINGS"):
        _draw_companions(companion, props)
    workflow = box.box()
    if _section(workflow, props, "details_workflow_show", "Integration Workflow", "LINKED"):
        col = workflow.column(align=True)
        col.scale_y = 0.85
        for text in _WORKFLOW:
            col.label(text=text)
    # The quick actions show whenever the section is open.
    box.separator(factor=0.5)
    actions = box.row()
    actions.scale_y = 1.1
    actions.operator("info.open_documentation", text="Docs", icon="HELP")
    actions.operator("info.open_support", text="Support", icon="COMMUNITY")
    actions.operator("info.open_nyarc_github", text="GitHub", icon="URL")
    credits_col = box.column(align=True)
    credits_col.scale_y = 0.75
    credits_col.label(text="Nyarc (maintainer)  |  Claude Code (AI assist)")
    credits_col.label(text="Thanks: FluffyHellWan, Aistify, Rappy")


def draw_ui(layout: UILayout, context: Context) -> None:
    draw_details_ui(layout, nyarc_props(context))


_CLASSES = (INFO_OT_open_documentation, INFO_OT_open_support, INFO_OT_open_nyarc_github)


def register() -> None:
    register_classes(_CLASSES)


def unregister() -> None:
    unregister_classes(_CLASSES)
