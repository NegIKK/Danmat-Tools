"""Theme settings for everything DNMTools draws.

Each entry becomes a property of the add-on preferences (``theme_*``) whose
default is the current built-in value; changing it writes the value into the
drawing modules (dnmt_draw.style, screen_overlay's OverlayConfig, bake groups)
so the next redraw uses it. "Reset Theme" puts every value back.
"""

import bpy

from ..modules.naming import bake_groups
from . import settings_file
from .config_visual import OverlayConfig
from ..libs.dnmt_draw import style

# (property, section, label, target module, target attribute)
_TARGETS = {"style": style, "overlay": OverlayConfig, "bake": bake_groups}
ENTRIES = [
    ("theme_axis_use_blender", "Axis Gizmo", "Use Blender Axis Colours", None, None),
    ("theme_axis_x", "Axis Gizmo", "X", None, None),
    ("theme_axis_y", "Axis Gizmo", "Y", None, None),
    ("theme_axis_z", "Axis Gizmo", "Z", None, None),
    ("theme_gizmo_ring", "Axis Gizmo", "Flick Circle", "style", "COLOR_FLICK_RING"),
    ("theme_gizmo_vector", "Axis Gizmo", "Mouse Line", "style", "COLOR_FLICK_VECTOR"),
    ("theme_gizmo_centre", "Axis Gizmo", "Centre", "style", "COLOR_CENTRE"),
    ("theme_gizmo_negative_alpha", "Axis Gizmo", "Negative Axis Opacity", "style", "AXIS_NEGATIVE_ALPHA"),
    ("theme_gizmo_axis_pixels", "Axis Gizmo", "Axis Length (px)", "style", "AXIS_PIXELS"),
    ("theme_gizmo_radius", "Axis Gizmo", "Flick Radius (px)", "style", "FLICK_RADIUS"),
    ("theme_preview_wire", "Utility Preview", "Wire", "style", "COLOR_PREVIEW_WIRE"),
    ("theme_preview_face", "Utility Preview", "Faces", "style", "COLOR_PREVIEW_FACE"),
    ("theme_preview_occluded", "Utility Preview", "Hidden Parts Opacity", "style", "PREVIEW_OCCLUDED_ALPHA"),
    ("theme_preview_width", "Utility Preview", "Line Width", "style", "PREVIEW_WIDTH"),
    ("theme_frame_width", "Focus Frame", "Frame Width", "style", "FRAME_WIDTH"),
    ("theme_frame_text", "Focus Frame", "Title", "style", "COLOR_FRAME_TEXT_OVERRIDE"),
    ("theme_hud_header", "HUD Text", "Header", "overlay", "COLOR_HEADER"),
    ("theme_hud_description", "HUD Text", "Description", "overlay", "COLOR_DESCRIPTION"),
    ("theme_hud_text", "HUD Text", "List", "overlay", "COLOR_TEXT"),
    ("theme_hud_active", "HUD Text", "Active Item", "overlay", "COLOR_ACTIVE"),
    ("theme_hud_outline", "HUD Text", "Outline (alpha 0 = off)", "overlay", "COLOR_OUTLINE"),
    ("theme_hud_key", "HUD Text", "Shortcut Key", "overlay", "COLOR_KEY"),
    ("theme_hud_background", "HUD Text", "Background (alpha 0 = off)", "overlay", "COLOR_BACKGROUND"),
    ("theme_hud_background_fade", "HUD Text", "Background Fade (0 = flat)", "overlay", "BACKGROUND_FADE"),
    ("theme_hud_line_spacing", "HUD Text", "Line Spacing", "overlay", "LINE_SPACING"),
    ("theme_hud_header_size", "HUD Text", "Header Size", "overlay", "FONT_SIZE_HEADER"),
    ("theme_hud_text_size", "HUD Text", "List Size", "overlay", "FONT_SIZE_MAIN"),
    ("theme_hud_description_size", "HUD Text", "Description Size", "overlay", "FONT_SIZE_DESCRIPTION"),
    ("theme_bake_translucent", "Bake Groups", "Translucent LP Opacity", "bake", "TRANSLUCENT_ALPHA"),
]

_DEFAULTS = {
    "theme_axis_use_blender": True,
    "theme_axis_x": style._AXIS_FALLBACK["X"],
    "theme_axis_y": style._AXIS_FALLBACK["Y"],
    "theme_axis_z": style._AXIS_FALLBACK["Z"],
    "theme_frame_text": (1.0, 1.0, 1.0, 0.8),
    # DNMTools' own look of the utility preview (dnmt_draw.style keeps the DNMT Dimensions values)
    "theme_preview_wire": (1.0, 1.0, 1.0, 1.0),
    "theme_preview_face": (1.0, 0.958, 0.888, 0.125),
    "theme_preview_occluded": 0.05,
    "theme_preview_width": 2.0,
}
for _name, _section, _label, _target, _attr in ENTRIES:
    if _target is not None and _name not in _DEFAULTS:
        _DEFAULTS[_name] = getattr(_TARGETS[_target], _attr)


def _update(self, context):
    apply(self)


def annotations():
    """Property definitions to add to the AddonPreferences class."""
    result = {}
    for name, _section, label, _target, _attr in ENTRIES:
        default = _DEFAULTS[name]
        if isinstance(default, bool):
            prop = bpy.props.BoolProperty(name=label, default=default, update=_update)
        elif isinstance(default, int):
            prop = bpy.props.IntProperty(name=label, default=default, min=6, max=72, update=_update)
        elif isinstance(default, float):
            soft_max = 1.0 if "alpha" in name or "opacity" in label.lower() or "occluded" in name or "translucent" in name \
                or "fade" in name else 400.0
            prop = bpy.props.FloatProperty(name=label, default=default, min=0.0, soft_max=soft_max, update=_update)
        else:
            prop = bpy.props.FloatVectorProperty(
                name=label, default=tuple(default), size=4, subtype='COLOR_GAMMA', min=0.0, max=1.0, update=_update
            )
        result[name] = prop
    # look of the HUD the stored values belong to; older ones are moved to the new defaults once
    result["theme_hud_style_version"] = bpy.props.IntProperty(default=0, options={'HIDDEN'})
    return result


HUD_STYLE_VERSION = 3        # 2: minimal HUD (gradient, no outline); 3: its sizes 32 / 16 / 11, white active row


def migrate(prefs):
    """Stored HUD Text values of an older look go back to the defaults of the current one
    (once); other theme values stay. Returns True when something was reset."""
    if prefs is None or getattr(prefs, "theme_hud_style_version", HUD_STYLE_VERSION) >= HUD_STYLE_VERSION:
        return False
    for name, section, *_rest in ENTRIES:
        if section == "HUD Text":
            prefs.property_unset(name)
    prefs.theme_hud_style_version = HUD_STYLE_VERSION
    return True


def sync_hud_style():
    """One look for every modal HUD: the parameter HUD of dnmt_draw (bevels) takes the colours,
    sizes and font of the DNMTools HUD (Theme > HUD Text, prefs HUD Font)."""
    style.COLOR_HUD_BACKGROUND = tuple(OverlayConfig.COLOR_BACKGROUND)
    style.COLOR_HUD_TITLE = tuple(OverlayConfig.COLOR_HEADER)
    style.COLOR_HUD_KEY = tuple(OverlayConfig.COLOR_KEY)
    style.COLOR_HUD_TEXT = tuple(OverlayConfig.COLOR_DESCRIPTION)
    style.COLOR_HUD_ACTIVE = tuple(OverlayConfig.COLOR_ACTIVE)
    # sizes: the parameter HUD keeps its compact ones (the big header is for the list HUD)
    style.HUD_TITLE_SIZE, style.HUD_TEXT_SIZE, style.HUD_SMALL_SIZE = map(float, OverlayConfig.PANEL_HUD_SIZES)
    try:
        from ..libs.hud import hud_assets

        style.HUD_FONT_ID = hud_assets.text_font_id()
    except Exception:
        style.HUD_FONT_ID = 0


def apply(prefs):
    """Write the preference values into the drawing modules."""
    if prefs is None:
        return
    for name, _section, _label, target, attr in ENTRIES:
        if target is None:
            continue
        value = getattr(prefs, name)
        if not isinstance(value, (bool, int, float)):
            value = tuple(value)
        setattr(_TARGETS[target], attr, value)
    sync_hud_style()
    if prefs.theme_axis_use_blender:
        style.AXIS_COLOR_OVERRIDE = None
    else:
        style.AXIS_COLOR_OVERRIDE = {axis: tuple(getattr(prefs, "theme_axis_" + axis.lower())) for axis in "XYZ"}
    for window in getattr(bpy.context.window_manager, "windows", []):
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def draw(prefs, layout):
    """Compact: one line per entry (name + field), two columns per section."""
    current = None
    grid = None
    for name, section, label, _target, _attr in ENTRIES:
        if section != current:
            current = section
            box = layout.box()
            box.label(text=section)
            grid = box.grid_flow(row_major=True, columns=2, even_columns=True, even_rows=False, align=False)
        row = grid.row(align=True)
        if name in {"theme_axis_x", "theme_axis_y", "theme_axis_z"}:
            row.active = not prefs.theme_axis_use_blender
        if isinstance(getattr(prefs, name), bool):
            row.prop(prefs, name)
            continue
        split = row.split(factor=0.55, align=True)
        split.label(text=label)
        split.prop(prefs, name, text="")
    layout.operator("dnmtools.reset_theme", icon='LOOP_BACK')


class DNMTOOLS_OT_reset_theme(bpy.types.Operator):
    """Put every DNMTools theme colour and size back to the built-in value"""
    bl_idname = "dnmtools.reset_theme"
    bl_label = "Reset Theme"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        from .preferences import get_prefs

        prefs = get_prefs()
        if prefs is None:
            return {'CANCELLED'}
        for name, *_rest in ENTRIES:
            prefs.property_unset(name)
        apply(prefs)
        settings_file.schedule_save()
        return {'FINISHED'}


def register():
    bpy.utils.register_class(DNMTOOLS_OT_reset_theme)


def unregister():
    bpy.utils.unregister_class(DNMTOOLS_OT_reset_theme)
