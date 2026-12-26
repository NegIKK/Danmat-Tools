"""Silhouette: the viewport as flat shapes on a flat background, and back to exactly what it was.

Works per 3D viewport. Turning it on remembers every shading setting of the viewport (any mode:
Solid with its matcap / studio light / cavity / background, Material Preview, Rendered) and
whether overlays were shown. The remembered values live in memory by viewport; saving a file writes
them to its screens, so a file saved in the mode can leave it after loading.
"""

import json

import bpy

from ...core.preferences import get_prefs

SAVED = "dnmt_silhouette"            # screen property: {"area:space": remembered values}, JSON
DEFAULT_COLOR, DEFAULT_BACKGROUND = (1.0, 1.0, 1.0), (0.0, 0.0, 0.0)
FLAT = {"type": 'SOLID', "light": 'FLAT', "color_type": 'SINGLE', "background_type": 'VIEWPORT', "show_xray": False,
        "show_cavity": False, "show_shadows": False, "show_object_outline": False, "show_specular_highlight": False,
        "show_backface_culling": False, "use_dof": False}
FIRST = ("type", "light")            # the choices of the others depend on these
LAST = ("studio_light",)

_remembered = {}                     # space pointer -> {"shading": {...}, "overlays": bool}


def _colors():
    prefs = get_prefs()
    return (tuple(getattr(prefs, "silhouette_color", DEFAULT_COLOR)),
            tuple(getattr(prefs, "silhouette_background", DEFAULT_BACKGROUND)))


def _views():
    """(screen, "area:space", space) of every 3D viewport, also those behind another editor."""
    for screen in bpy.data.screens:
        for a, area in enumerate(screen.areas):
            for s, space in enumerate(area.spaces):
                if space.type == 'VIEW_3D':
                    yield screen, f"{a}:{s}", space


def is_on(space):
    return space is not None and space.as_pointer() in _remembered


def _looks_flat(space):
    shading = space.shading
    return shading.type == 'SOLID' and shading.light == 'FLAT' and shading.color_type == 'SINGLE' and not space.overlay.show_overlays


def capture(space):
    shading, values = space.shading, {}
    for prop in shading.bl_rna.properties:
        if prop.is_readonly or prop.type in {'POINTER', 'COLLECTION'}:
            continue
        value = getattr(shading, prop.identifier)
        if isinstance(value, set):
            value = {"set": sorted(value)}
        elif getattr(prop, "is_array", False):
            value = list(value)
        values[prop.identifier] = value
    return {"shading": values, "overlays": space.overlay.show_overlays}


def restore(space, state):
    values = state["shading"]
    names = [n for n in FIRST if n in values] + [n for n in values if n not in FIRST + LAST] + [n for n in LAST if n in values]
    for name in names:
        value = values[name]
        try:
            setattr(space.shading, name, set(value["set"]) if isinstance(value, dict) else value)
        except (TypeError, ValueError, AttributeError):      # e.g. a matcap that is not installed here
            pass
    space.overlay.show_overlays = state["overlays"]


def _paint(space):
    space.shading.single_color, space.shading.background_color = _colors()


def turn_on(space):
    if is_on(space):
        return
    if _looks_flat(space) and _remembered:                   # a viewport split from one in the mode
        state = next(reversed(_remembered.values()))
    else:
        state = capture(space)
    _remembered[space.as_pointer()] = state
    for name, value in FLAT.items():
        setattr(space.shading, name, value)
    space.overlay.show_overlays = False
    _paint(space)


def turn_off(space):
    state = _remembered.pop(space.as_pointer(), None)
    if state is not None:
        restore(space, state)


def update_colors(_prefs=None, _context=None):
    for _screen, _key, space in _views():
        if is_on(space):
            _paint(space)


# --- files ------------------------------------------------------------------------------------

@bpy.app.handlers.persistent
def _on_save(*_args):
    states = {}
    for screen, key, space in _views():
        if is_on(space):
            states.setdefault(screen, {})[key] = _remembered[space.as_pointer()]
    for screen in bpy.data.screens:
        if screen in states:
            screen[SAVED] = json.dumps(states[screen])
        elif SAVED in screen:
            del screen[SAVED]


@bpy.app.handlers.persistent
def _on_load(*_args):
    before = dict(_remembered)                               # still valid when the file came without its UI
    _remembered.clear()
    for screen, key, space in _views():
        try:
            state = json.loads(screen.get(SAVED, "{}")).get(key)
        except (TypeError, ValueError):
            state = None
        state = state or before.get(space.as_pointer())
        if state is not None and _looks_flat(space):
            _remembered[space.as_pointer()] = state


# --- UI -----------------------------------------------------------------------------------------

class VIEW3D_OT_dnmt_silhouette(bpy.types.Operator):
    bl_idname = "view3d.dnmt_silhouette"
    bl_label = "Silhouette"
    bl_description = ("Show this viewport as flat shapes: no shading, outlines or overlays. "
                      "Again: back to the view as it was, with all its settings")

    @classmethod
    def poll(cls, context):
        return context.space_data is not None and context.space_data.type == 'VIEW_3D'

    def execute(self, context):
        space = context.space_data
        (turn_off if is_on(space) else turn_on)(space)
        context.area.tag_redraw()
        return {'FINISHED'}


def draw_toggle(layout, context, text=None):
    args = {} if text is None else {"text": text}
    layout.operator(VIEW3D_OT_dnmt_silhouette.bl_idname, icon='IMAGE_ALPHA', depress=is_on(context.space_data), **args)


def draw_colors(layout):
    prefs = get_prefs()
    if prefs is not None:
        layout.prop(prefs, "silhouette_color")
        layout.prop(prefs, "silhouette_background")


class VIEW3D_PT_dnmt_silhouette(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'HEADER'
    bl_label = "Silhouette"
    bl_ui_units_x = 11

    def draw(self, _context):
        layout = self.layout
        layout.label(text="Silhouette")
        layout.use_property_split = True
        layout.use_property_decorate = False
        draw_colors(layout.column())


def draw_header(layout, context):
    row = layout.row(align=True)
    draw_toggle(row, context, text="")
    row.popover(panel=VIEW3D_PT_dnmt_silhouette.__name__, text="")


def _draw_header_end(self, context):
    draw_header(self.layout, context)


# Between the overlay and X-Ray buttons there is no place for add-ons: the header is one function. It
# draws X-Ray through a helper of its module, that helper is wrapped. Gone in some later Blender: the
# button goes to the end of the header.
_HELPER = "_toggle_xray_operator"
_hook = {"original": None, "wrapper": None}


def _hook_header():
    from bl_ui import space_view3d

    original = getattr(space_view3d, _HELPER, None)
    if original is None:
        bpy.types.VIEW3D_HT_header.append(_draw_header_end)
        return

    def wrapper(layout, context, *args, **kwargs):
        if kwargs.get("text") != "" or _hook["wrapper"] is None:      # the pie menu, or we are gone
            return original(layout, context, *args, **kwargs)
        active, layout.active = layout.active, True          # X-Ray's row is dimmed in Rendered, ours is not
        try:
            draw_header(layout, context)
        finally:
            row = layout.row()
            row.active = active
        return original(row, context, *args, **kwargs)

    _hook.update(original=original, wrapper=wrapper)
    setattr(space_view3d, _HELPER, wrapper)


def _unhook_header():
    from bl_ui import space_view3d

    if _hook["wrapper"] is None:
        bpy.types.VIEW3D_HT_header.remove(_draw_header_end)
        return
    if getattr(space_view3d, _HELPER, None) is _hook["wrapper"]:      # else wrapped by someone after us
        setattr(space_view3d, _HELPER, _hook["original"])
    _hook.update(original=None, wrapper=None)


CLASSES = (VIEW3D_OT_dnmt_silhouette, VIEW3D_PT_dnmt_silhouette)


def _first_load():
    _on_load()


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    _hook_header()
    bpy.app.handlers.save_pre.append(_on_save)
    bpy.app.handlers.load_post.append(_on_load)
    bpy.app.timers.register(_first_load, first_interval=0.1)          # the file open right now


def unregister():
    if bpy.app.timers.is_registered(_first_load):
        bpy.app.timers.unregister(_first_load)
    for handlers, function in ((bpy.app.handlers.save_pre, _on_save), (bpy.app.handlers.load_post, _on_load)):
        if function in handlers:
            handlers.remove(function)
    _unhook_header()
    try:
        for _screen, _key, space in list(_views()):          # nobody else could leave the mode
            turn_off(space)
    except Exception as error:                               # Blender is closing
        print("DNMTools silhouette:", error)
    _remembered.clear()
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
