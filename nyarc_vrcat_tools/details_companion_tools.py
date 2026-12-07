# Details and Companion Tools Module - Standalone
# Information about all tools and integration with other VRChat workflow tools

import bpy
from bpy.props import BoolProperty
from bpy.types import Operator


class DetailsProps:
    """Details part of NyarcToolsProperties"""

    bone_details_show_ui: BoolProperty(
        name="Show Details & Companion Tools",
        description="Show/hide Details and Companion Tools information panel",
        default=False
    )

    details_deprecated_show: BoolProperty(
        name="Show Deprecated Tools",
        description="Expand/collapse the list of tools that are no longer developed",
        default=False
    )

    details_companion_show: BoolProperty(
        name="Show Companion Tools",
        description="Expand/collapse the Recommended Companion Tools section",
        default=False
    )

    details_workflow_show: BoolProperty(
        name="Show Integration Workflow",
        description="Expand/collapse the Integration Workflow section",
        default=False
    )


class INFO_OT_open_documentation(Operator):
    """Open VRCat Avatar Tools documentation"""
    bl_idname = "info.open_documentation"
    bl_label = "Open Documentation"
    bl_description = "Open VRCat Avatar Tools documentation in web browser"
    bl_options = {'REGISTER'}
    
    def execute(self, context):
        import webbrowser
        # Open Nyarc VRCat Tools documentation/README
        webbrowser.open("https://github.com/Myarcer/nyarc-vrcat-tools#readme")
        self.report({'INFO'}, "Documentation opened in web browser")
        return {'FINISHED'}


class INFO_OT_open_support(Operator):
    """Open support and community links"""
    bl_idname = "info.open_support"
    bl_label = "Get Support"
    bl_description = "Open support channels and community resources"
    bl_options = {'REGISTER'}
    
    def execute(self, context):
        import webbrowser
        # Open GitHub issues page for support
        webbrowser.open("https://github.com/Myarcer/nyarc-vrcat-tools/issues")
        self.report({'INFO'}, "Support page opened in web browser")
        return {'FINISHED'}


class INFO_OT_open_nyarc_github(Operator):
    """Open Nyarc VRCat Tools GitHub repository"""
    bl_idname = "info.open_nyarc_github"
    bl_label = "GitHub Repository"
    bl_description = "Open the Nyarc VRCat Tools GitHub repository"
    bl_options = {'REGISTER'}
    
    def execute(self, context):
        import webbrowser
        webbrowser.open("https://github.com/Myarcer/nyarc-vrcat-tools")
        self.report({'INFO'}, "GitHub repository opened in web browser")
        return {'FINISHED'}


CATS_NEONEKO_URL = "https://git.neoneko.org/NeoNeko/Cats-Blender-Plugin/releases"
VRM_URL = "https://extensions.blender.org/add-ons/vrm/"
CATS_ORIGINAL_URL = "https://github.com/absolute-quantum/cats-blender-plugin"
AVATAR_TOOLKIT_URL = "https://github.com/teamneoneko/Avatar-Toolkit"


def _draw_tool_link(layout, name, icon, summary, url):
    """Draw a tool name as a button that opens its page, with one line of text below."""
    col = layout.column(align=True)
    col.operator("wm.url_open", text=name, icon=icon).url = url
    info = col.row()
    info.scale_y = 0.8
    info.label(text=f"  {summary}")


def draw_details_ui(layout, context, props):
    """Draw the Details/Information section about all modules and companion tools"""
    try:
        details_box = layout.box()

        # Header with toggle
        details_header = details_box.row()
        details_header.prop(
            props, "bone_details_show_ui",
            icon='TRIA_DOWN' if getattr(props, "bone_details_show_ui", False) else 'TRIA_RIGHT',
            icon_only=True
        )
        details_header.label(text="Details & Companion Tools", icon='INFO')

        if not getattr(props, "bone_details_show_ui", False):
            return

        # --- Companion Tools (collapsible) ---
        companion_box = details_box.box()
        companion_header = companion_box.row()
        companion_header.prop(
            props, "details_companion_show",
            icon='TRIA_DOWN' if getattr(props, "details_companion_show", False) else 'TRIA_RIGHT',
            icon_only=True
        )
        companion_header.label(text="Recommended Companion Tools", icon='TOOL_SETTINGS')

        if getattr(props, "details_companion_show", False):
            _draw_tool_link(companion_box, "CATS Blender Plugin (NeoNeko)", 'ARMATURE_DATA',
                            "Armature fix, bone merge, optimization", CATS_NEONEKO_URL)
            # The maintainer ended the project with 5.3.1.0, but it still works on current Blender.
            eol = companion_box.row()
            eol.alert = True
            eol.scale_y = 0.8
            eol.label(text="End of life: final release 5.3.1.0, for Blender 5.2 LTS and 5.3", icon='ERROR')
            companion_box.separator(factor=0.5)
            _draw_tool_link(companion_box, "VRM Import/Export", 'IMPORT',
                            "VRM format support for shape key and bone workflows", VRM_URL)
            companion_box.separator(factor=0.5)

            deprecated_box = companion_box.box()
            deprecated_header = deprecated_box.row()
            deprecated_header.prop(
                props, "details_deprecated_show",
                icon='TRIA_DOWN' if getattr(props, "details_deprecated_show", False) else 'TRIA_RIGHT',
                icon_only=True
            )
            deprecated_header.label(text="Deprecated (no longer developed)", icon='ERROR')

            if getattr(props, "details_deprecated_show", False):
                _draw_tool_link(deprecated_box, "CATS Blender Plugin (original)", 'ARMATURE_DATA',
                                "Replaced by the NeoNeko version above", CATS_ORIGINAL_URL)
                deprecated_box.separator(factor=0.5)
                _draw_tool_link(deprecated_box, "Avatar Toolkit", 'ARMATURE_DATA',
                                "Archived by its authors", AVATAR_TOOLKIT_URL)

        # --- Integration Workflow (collapsible) ---
        workflow_box = details_box.box()
        workflow_header = workflow_box.row()
        workflow_header.prop(
            props, "details_workflow_show",
            icon='TRIA_DOWN' if getattr(props, "details_workflow_show", False) else 'TRIA_RIGHT',
            icon_only=True
        )
        workflow_header.label(text="Integration Workflow", icon='LINKED')

        if getattr(props, "details_workflow_show", False):
            col = workflow_box.column(align=True)
            col.scale_y = 0.85
            col.label(text="1. Import + fix avatar with CATS (NeoNeko)")
            col.label(text="2. Shape Key Transfer for expressions/visemes")
            col.label(text="3. Pose Mode Bone Editor for transform presets")
            col.label(text="4. Clean Export for final VRChat upload")

        # Quick actions always visible when section is open
        details_box.separator(factor=0.5)
        actions_row = details_box.row()
        actions_row.scale_y = 1.1
        actions_row.operator("info.open_documentation", text="Docs", icon='HELP')
        actions_row.operator("info.open_support", text="Support", icon='COMMUNITY')
        actions_row.operator("info.open_nyarc_github", text="GitHub", icon='URL')

        # Credits (compact)
        cred_col = details_box.column(align=True)
        cred_col.scale_y = 0.75
        cred_col.label(text="Nyarc (maintainer)  |  Claude Code (AI assist)")
        cred_col.label(text="Thanks: FluffyHellWan, Aistify, Rappy")

    except Exception as e:
        error_box = layout.box()
        error_box.label(text="Details & Companion Tools (Error)", icon='ERROR')
        error_box.label(text=f"UI Error: {str(e)}", icon='INFO')
        print(f"Details UI Error: {e}")


def draw_ui(layout, context):
    draw_details_ui(layout, context, context.scene.nyarc_tools_props)


# Operator classes for registration
classes = (
    INFO_OT_open_documentation,
    INFO_OT_open_support,
    INFO_OT_open_nyarc_github,
)


def register():
    """Register the operators"""
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    """Unregister the operators"""
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except:
            pass