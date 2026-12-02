import fnmatch

import bpy


def make_update_func(panel_class_name: str):
    def update_category(self, context):

        from . import panels

        panel_class = getattr(panels, panel_class_name, None)
        if not panel_class:
            return

        try:
            bpy.utils.unregister_class(panel_class)
        except RuntimeError:
            pass

        new_cat = self.panel_category.strip() or "Tool"
        panel_class.bl_category = new_cat
        bpy.utils.register_class(panel_class)

    return update_category


def get_prefs():
    """Add-on preferences, or None when the add-on is not enabled (tests)."""
    try:
        return bpy.context.preferences.addons[__package__].preferences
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


class DNMTools_prefs(bpy.types.AddonPreferences):
    bl_idname = __package__

    panel_category: bpy.props.StringProperty(
        name="N-Panel Category",
        description="Category name",
        default="Tool",
        # Передаем результат вызова фабрики — это обычная функция
        update=make_update_func("VIEW3D_PT_DanmatPanel"),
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
        default='FACES',
    ) # type: ignore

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

        box = layout.box()
        box.label(text="Utilities: exclude by name (comma separated, * wildcard)")
        for prop in ("utility_filter_modifiers", "utility_filter_geonodes"):
            row = box.row(align=True)
            row.prop(self, prop)
            row.prop(self, prop + "_whitelist", toggle=True)
        box.prop(self, "utility_preview_mode")

        box = layout.box()
        row = box.row()
        row.prop(self, "focus_frame")
        sub = row.row()
        sub.active = self.focus_frame
        sub.prop(self, "focus_frame_color", text="")


classes_to_register = [
    DNMTools_prefs
]

def register():
    for cls in classes_to_register:
        bpy.utils.register_class(cls)

def unregister():
    for cls in reversed(classes_to_register):
        bpy.utils.unregister_class(cls)
