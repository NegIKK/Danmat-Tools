import fnmatch

import bpy

from . import ADDON_ID

from ..libs.hud import hud_glyphs
from . import settings_file, theme
from ..modules.utilities import utility_highlight as highlight_methods


def update_panel_category(self, context):
    from ..ui import panels

    panels.apply_category(self.panel_category)


def _visual(module, function):
    """Update callback in modules/visual (imported when used)."""
    def changed(self, context):
        from ..modules.visual import nonmanifold, silhouette

        getattr({"silhouette": silhouette, "nonmanifold": nonmanifold}[module], function)(self, context)

    return changed


def _color(name, default, update, description=""):
    return bpy.props.FloatVectorProperty(name=name, description=description, subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0,
                                         default=default, update=update)


def highlight_lift(size):
    """World distance highlighted faces are lifted by, for an object of ``size``."""
    prefs = get_prefs()
    percent = getattr(prefs, "highlight_offset", 0.05) if prefs is not None else 0.05
    return max(size, 1e-6) * percent / 100.0


def get_prefs():
    """Add-on preferences, or None when the add-on is not enabled (tests)."""
    try:
        return bpy.context.preferences.addons[ADDON_ID].preferences
    except Exception:
        return None


# --- Utility filters ---------------------------------------------------------------

def parse_patterns(text):
    """'Mirror, Weld*, *_keep' -> ['mirror', 'weld*', '*_keep']"""
    return [part.strip().lower() for part in (text or "").split(",") if part.strip()]


def matches(names, patterns):
    """True when any name matches any pattern (case-insensitive, * and ? wildcards)."""
    return any(fnmatch.fnmatchcase(name.lower(), pattern) for name in names if name for pattern in patterns)


def modifier_is_utility_source(mod, prefs=None):
    """Whether objects referenced by ``mod`` count as utilities (prefs filters).

    Modifiers: the mask is compared with the modifier name and its type
    ("Mirror" catches every Mirror modifier). Geometry Nodes: the mask is
    compared with the node group name. An empty field filters nothing.
    """
    prefs = prefs if prefs is not None else get_prefs()
    if prefs is None:
        return True
    if mod.type == 'NODES':
        patterns = parse_patterns(prefs.utility_filter_geonodes)
        whitelist = prefs.utility_filter_geonodes_whitelist
        group = getattr(mod, "node_group", None)
        names = [group.name] if group else []
    else:
        patterns = parse_patterns(prefs.utility_filter_modifiers)
        whitelist = prefs.utility_filter_modifiers_whitelist
        names = [mod.name, mod.type, mod.type.replace("_", " ")]
    if not patterns:
        return True
    hit = matches(names, patterns)
    return hit if whitelist else not hit


_FONT_ITEMS = []


def _default_font():
    from ..libs.hud import hud_assets

    return hud_assets.font_number(hud_assets.DEFAULT_TEXT_FONT)


def _hud_font_items():
    # dynamic enum items must stay referenced from Python
    from ..libs.hud import hud_assets

    _FONT_ITEMS[:] = hud_assets.text_font_items()
    return _FONT_ITEMS


class DNMTools_prefs(bpy.types.AddonPreferences):
    bl_idname = ADDON_ID

    panel_category: bpy.props.StringProperty(
        name="N-Panel Category",
        description="Category name",
        default="DNMT",
        update=update_panel_category,
    ) # type: ignore

    utility_filter_modifiers: bpy.props.StringProperty(
        name="Modifiers",
        description=(
            "Modifiers whose objects are not utilities. Comma separated, case-insensitive, "
            "* matches anything. Compared with the modifier name and type, e.g. 'Mirror, Weld*, *_keep'"
        ),
        default="",
    ) # type: ignore
    utility_filter_modifiers_whitelist: bpy.props.BoolProperty(
        name="Whitelist",
        description="Only modifiers matching the list give utilities",
        default=False,
    ) # type: ignore
    utility_filter_geonodes: bpy.props.StringProperty(
        name="Geo Nodes",
        description=(
            "Geometry Nodes groups whose objects are not utilities. Comma separated, case-insensitive, "
            "* matches anything. Compared with the node group name, e.g. 'Boolean*, Scatter'"
        ),
        default="",
    ) # type: ignore
    utility_filter_geonodes_whitelist: bpy.props.BoolProperty(
        name="Whitelist",
        description="Only node groups matching the list give utilities",
        default=False,
    ) # type: ignore

    utility_preview_mode: bpy.props.EnumProperty(
        name="Utility Preview",
        description="How Manage Utilities shows the current utility (V cycles in the modal)",
        items=[
            ('FACES', "Wire + Faces", "Wire and translucent faces"),
            ('WIRE', "Wire", "Wire only"),
            ('SILHOUETTE', "Silhouette", "Outline and sharp edges with translucent faces"),
        ],
        default='SILHOUETTE',
    ) # type: ignore

    boolean_solver: bpy.props.EnumProperty(
        name="Default Solver",
        description="Solver of new booleans and panels (Manifold needs closed meshes; Exact is the safe one)",
        items=[
            ('MANIFOLD', "Manifold", "Fastest, needs manifold (closed) meshes"),
            ('EXACT', "Exact", "Slow, handles almost anything"),
            ('FLOAT', "Float", "Fast, fails on coplanar faces"),
        ],
        default='MANIFOLD',
    ) # type: ignore

    auto_light_move: bpy.props.BoolProperty(
        name="Auto Light Move",
        description=("G / R / S in Object Mode without lag: an object with booleans or nodes that use other objects is moved "
                     "as a light copy, a utility is detached while it moves. Everything is back when the move ends"),
        default=False,
    ) # type: ignore

    utility_display: bpy.props.EnumProperty(
        name="Utility Display",
        description="How new utilities (boolean cutters, proxies) are shown in the viewport",
        items=[
            ('WIRE', "Wire", "Wireframe"),
            ('BOUNDS', "Bounds", "Bounding box"),
            ('HIDDEN', "Hidden", "Hidden in the viewport (wire when shown)"),
        ],
        default='WIRE',
    ) # type: ignore

    utility_fade_method: bpy.props.EnumProperty(
        name="Fade Method",
        description="How the distance fade is computed (test)",
        items=[
            ('FIELD', "Field (per pixel)", "True distance to the surface per pixel: a small 3D distance field sampled in the shader"),
            ('VERTEX', "Vertex", "Distance at the preview's vertices, interpolated across faces"),
        ],
        default='FIELD',
    ) # type: ignore
    utility_highlight: bpy.props.EnumProperty(
        name="Highlight",
        description="Booleans / panels: show the host faces made by the cut instead of the cutter. H toggles in the modal",
        items=highlight_methods.METHODS,
        default='ADDED',
    ) # type: ignore

    hud_font: bpy.props.EnumProperty(
        name="HUD Font",
        description="Font of the HUD text (compact fonts bundled with the add-on); sizes and line spacing in Theme",
        items=lambda self, context: _hud_font_items(),
        default=_default_font(),
        update=lambda self, context: theme.sync_hud_style(),
    ) # type: ignore

    bevel_offset_type: bpy.props.EnumProperty(
        name="Width Type", description="Width type of a new bevel",
        items=[('OFFSET', "Offset", ""), ('WIDTH', "Width", ""), ('DEPTH', "Depth", ""),
               ('PERCENT', "Percent", ""), ('ABSOLUTE', "Absolute", "")],
        default='OFFSET',
    ) # type: ignore
    bevel_width: bpy.props.FloatProperty(
        name="Width", description="Exact width of a new bevel (Percent: the percentage)",
        default=0.002, min=0.0, soft_max=0.1, precision=4, subtype='DISTANCE', unit='LENGTH',
    ) # type: ignore
    bevel_segments: bpy.props.IntProperty(name="Segments", default=1, min=1, max=64) # type: ignore
    bevel_profile: bpy.props.FloatProperty(name="Profile", default=0.5, min=0.0, max=1.0) # type: ignore
    bevel_harden_normals: bpy.props.BoolProperty(name="Harden Normals", default=False) # type: ignore
    bevel_clamp_overlap: bpy.props.BoolProperty(name="Clamp Overlap", default=False) # type: ignore
    bevel_loop_slide: bpy.props.BoolProperty(name="Loop Slide", default=False) # type: ignore
    bevel_remember_last: bpy.props.BoolProperty(
        name="Remember Last Used",
        description="New bevels start with the values of the last bevel instead of these defaults",
        default=False,
    ) # type: ignore

    highlight_offset: bpy.props.FloatProperty(
        name="Highlight Offset",
        description="How far highlighted faces (utilities, bevels) are lifted off the surface, "
                    "% of the object's size. Raise it if the highlight flickers (z-fighting)",
        default=0.05, min=0.0, soft_max=2.0, precision=3, subtype='PERCENTAGE',
    ) # type: ignore

    hud_glyph_set: bpy.props.EnumProperty(
        name="HUD Glyphs",
        description="Nerd Font glyph set for the Manage Utilities tree (markers, proxy, print offset, hidden)",
        items=hud_glyphs.enum_items(),
        default='MATERIAL',
    ) # type: ignore

    utility_fade: bpy.props.BoolProperty(
        name="Fade by Distance",
        description="Utility preview gets more transparent further from the surface of the object being edited",
        default=False,
    ) # type: ignore
    utility_fade_distance: bpy.props.FloatProperty(
        name="Fade Distance",
        description="Distance (share of the object's size) at which the preview reaches the minimum opacity",
        default=0.3,
        min=0.01,
        soft_max=2.0,
    ) # type: ignore
    utility_fade_min: bpy.props.FloatProperty(
        name="Minimum Opacity",
        description="Opacity of the preview far from the object",
        default=0.08,
        min=0.0,
        max=1.0,
    ) # type: ignore

    silhouette_color: _color(
        "Object", (1.0, 1.0, 1.0), _visual("silhouette", "update_colors"), "Colour of the objects in Silhouette") # type: ignore
    silhouette_background: _color(
        "Background", (0.0, 0.0, 0.0), _visual("silhouette", "update_colors"), "Colour of the background in Silhouette") # type: ignore
    nonmanifold_color: _color(
        "Edges", (1.0, 0.0, 0.0), _visual("nonmanifold", "color_changed"),
        "Colour of non-manifold edges; the glow gets the complementary one") # type: ignore
    nonmanifold_glow_color: _color(
        "Glow", (0.0, 1.0, 1.0), _visual("nonmanifold", "redraw"), "Colour of the glow around non-manifold edges") # type: ignore
    nonmanifold_opacity: bpy.props.FloatProperty(
        name="Edge Opacity", description="Opacity of the line on non-manifold edges; 0 hides it", subtype='FACTOR',
        default=1.0, min=0.0, max=1.0, update=_visual("nonmanifold", "redraw")) # type: ignore
    nonmanifold_glow_opacity: bpy.props.FloatProperty(
        name="Glow Opacity", description="Opacity of the glow next to the edge; 0 hides it", subtype='FACTOR',
        default=0.8, min=0.0, max=1.0, update=_visual("nonmanifold", "redraw")) # type: ignore
    nonmanifold_width: bpy.props.FloatProperty(
        name="Edge Width", description="Width of non-manifold edges on the screen, at any zoom", subtype='PIXEL',
        default=4.0, min=1.0, max=30.0, update=_visual("nonmanifold", "redraw")) # type: ignore
    nonmanifold_glow: bpy.props.FloatProperty(
        name="Glow Size", description="How far the glow around non-manifold edges reaches", subtype='PIXEL',
        default=24.0, min=0.0, max=150.0, update=_visual("nonmanifold", "redraw")) # type: ignore

    settings_restored: bpy.props.BoolProperty(default=False, options={'HIDDEN'}) # type: ignore

    show_theme: bpy.props.BoolProperty(name="Theme", default=False) # type: ignore

    focus_frame: bpy.props.BoolProperty(
        name="Focus Frame",
        description="Draw a frame around the viewport while Focus isolates objects",
        default=True,
    ) # type: ignore
    focus_frame_color: bpy.props.FloatVectorProperty(
        name="Frame Color",
        subtype='COLOR_GAMMA',
        size=4,
        min=0.0,
        max=1.0,
        default=(1.0, 1.0, 1.0, 0.25),
    ) # type: ignore

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "panel_category")

        def pairs(box, names):
            """Two columns, one line per setting (name + field)."""
            grid = box.grid_flow(row_major=True, columns=2, even_columns=True, align=False)
            for name in names:
                split = grid.split(factor=0.42, align=True)
                split.label(text=self.bl_rna.properties[name].name)
                split.prop(self, name, text="")
            return grid

        box = layout.box()
        box.label(text="Utilities")
        for prop in ("utility_filter_modifiers", "utility_filter_geonodes"):
            row = box.row(align=True)
            row.prop(self, prop)
            row.prop(self, prop + "_whitelist", toggle=True)
        pairs(box, ("boolean_solver", "utility_display"))
        box.prop(self, "auto_light_move")

        box = layout.box()
        box.label(text="Preview")
        pairs(box, ("utility_preview_mode", "utility_highlight", "utility_fade_method", "highlight_offset"))
        row = box.row(align=True)
        row.prop(self, "utility_fade")
        sub = row.row(align=True)
        sub.active = self.utility_fade
        sub.prop(self, "utility_fade_distance")
        sub.prop(self, "utility_fade_min")

        box = layout.box()
        row = box.row()
        row.label(text="New Bevel")
        row.prop(self, "bevel_remember_last")
        sub = box.column()
        sub.active = not self.bevel_remember_last
        pairs(sub, ("bevel_offset_type", "bevel_width", "bevel_segments", "bevel_profile"))
        row = sub.row(align=True)
        for name in ("bevel_harden_normals", "bevel_clamp_overlap", "bevel_loop_slide"):
            row.prop(self, name, toggle=True)

        box = layout.box()
        box.label(text="HUD")
        pairs(box, ("hud_font", "hud_glyph_set"))
        row = box.row(align=True)
        row.prop(self, "focus_frame")
        sub = row.row(align=True)
        sub.active = self.focus_frame
        sub.prop(self, "focus_frame_color", text="")

        box = layout.box()
        box.label(text="Visual")
        pairs(box, ("silhouette_color", "silhouette_background", "nonmanifold_color", "nonmanifold_glow_color",
                    "nonmanifold_opacity", "nonmanifold_glow_opacity", "nonmanifold_width", "nonmanifold_glow"))

        box = layout.box()
        box.prop(self, "show_theme", icon='TRIA_DOWN' if self.show_theme else 'TRIA_RIGHT', emboss=False)
        if self.show_theme:
            theme.draw(self, box)

        layout.operator(DNMTOOLS_OT_reset_settings.bl_idname, icon='LOOP_BACK')


class DNMTOOLS_OT_reset_settings(bpy.types.Operator):
    """Put every DNMTools setting, the theme included, back to its default"""
    bl_idname = "dnmtools.reset_settings"
    bl_label = "Reset All Settings"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        prefs = get_prefs()
        if prefs is None:
            return {'CANCELLED'}
        for name in settings_file.collect(prefs):
            prefs.property_unset(name)
        theme.migrate(prefs)                    # marks the HUD values as current
        theme.apply(prefs)
        update_panel_category(prefs, context)
        settings_file.schedule_save()
        return {'FINISHED'}


DNMTools_prefs.__annotations__.update(theme.annotations())
settings_file.watch(DNMTools_prefs.__annotations__)

classes_to_register = [
    DNMTools_prefs,
    DNMTOOLS_OT_reset_settings,
]

def register():
    for cls in classes_to_register:
        bpy.utils.register_class(cls)
    theme.register()
    settings_file.restore(get_prefs())
    theme.migrate(get_prefs())
    theme.apply(get_prefs())

def unregister():
    settings_file.cancel_save()
    settings_file.save(get_prefs())             # Blender drops the preferences right after this
    theme.unregister()
    for cls in reversed(classes_to_register):
        bpy.utils.unregister_class(cls)
