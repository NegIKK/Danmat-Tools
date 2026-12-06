"""Viewport dots of bevels and clicks on them.

Every connected chain of a bevel's edges gets a small dot in the bevel's
colour, next to the middle of the chain, pushed a few pixels outwards along
the face normals. Dots are drawn for the selected objects only (and the
objects in Edit Mode). Near the cursor a dot grows into a circle with the
bevel name; a click on it opens the bevel modal for that bevel - in Edit
Mode and in Object Mode.

Placement (scene setting ``dots_placement``): on the geometry, or one dot per bevel in a column
beside the object's screen box. Hovering a dot also fills the faces the bevel made
(libs.added_geometry, analysed by a timer outside the draw, cached by the stack's signature).

Clicks go through an invisible gizmo (as in DNMT Dimensions): Blender asks
highlighted gizmos before the active tool, and ``test_select`` reports a hit
only over a dot, so every other click falls through to the tool.
"""

import bmesh
import bpy
from bpy.app.handlers import persistent
from mathutils import Vector

from . import bevel_data, pure
from ...libs.dnmt_draw import prims, style, view

DOT_RADIUS = 3.5
DOT_OUTLINE = 1.2
HOVER_RADIUS = 14.0        # cursor this close (px) to a dot: hover
HOVER_DOT_RADIUS = 8.0
NORMAL_PUSH = 12.0         # dot offset from the edge along the projected normal, px
SPREAD_DISTANCE = 11.0
SPREAD_STEP = 12.0
HIGHLIGHT_WIDTH = 3.0
COLOR_OUTLINE = (0.0, 0.0, 0.0, 0.75)
COLOR_RING = (1.0, 1.0, 1.0, 0.95)
LABEL_SIZE = 11.0

_cache = {}                 # object name -> entry (see _compute)
_faces = {}                 # object name -> (signature, AddedFaces in local space)
SIDE_GAP = 18.0             # px from the object's screen box to the column of dots
SIDE_STEP = 18.0            # px between dots in the column
FACE_ALPHA = 0.35
_buttons = {}               # region pointer -> [(Vector pos, object name, attr)]
state = {
    "hover": None,          # (region pointer, object name, attr)
    "modal": None,          # attr being edited by the modal, dots hidden
    "highlight": [],        # [(object name, attr)] whose edges are drawn (modal)
}
_handlers = []


# Data -----------------------------------------------------------------------------------
def invalidate(name=None):
    """Dot data only: the bevel faces are keyed by the stack's signature instead (analysing
    them updates the depsgraph itself)."""
    if name is None:
        _cache.clear()
    else:
        _cache.pop(name, None)


def _compute(obj):
    mods = bevel_data.bevel_mods(obj)
    entry = {"mode": obj.mode, "mesh": obj.data.name, "bevels": {}}
    if not mods:
        return entry
    members = bevel_data.membership(obj, list(mods))
    if not any(members.values()):
        return entry
    owned = None
    if bevel_data.is_edit(obj):
        bm = bmesh.from_edit_mesh(obj.data)
    else:
        bm = owned = bmesh.new()
        bm.from_mesh(obj.data)
    try:
        bm.edges.ensure_lookup_table()
        bm.verts.ensure_lookup_table()
        for name, edges in members.items():
            if not edges:
                continue
            if bevel_data.domain_of(obj, name) == "POINT":
                entry["bevels"][name] = _vertex_entry(bm, edges)
                continue
            edge_list = [bm.edges[i] for i in sorted(edges) if i < len(bm.edges)]
            if not edge_list:
                continue
            mids = {e.index: tuple((e.verts[0].co + e.verts[1].co) * 0.5) for e in edge_list}
            by_index = {e.index: e for e in edge_list}
            anchors = []
            for chain in pure.chains((e.index, e.verts[0].index, e.verts[1].index) for e in edge_list):
                index = pure.chain_anchor(chain, mids)
                edge = by_index[index]
                normal = Vector()
                for face in edge.link_faces:
                    normal += face.normal
                if normal.length < 1e-9:
                    normal = edge.verts[0].normal + edge.verts[1].normal
                anchors.append((Vector(mids[index]), normal.normalized() if normal.length > 1e-9 else Vector()))
            segments = []
            for e in edge_list:
                segments.append(e.verts[0].co.copy())
                segments.append(e.verts[1].co.copy())
            entry["bevels"][name] = {"anchors": anchors, "segments": segments}
    finally:
        if owned is not None:
            owned.free()
    return entry


def _vertex_entry(bm, indices):
    """Dots and highlight of a vertex bevel: one dot per connected group of its vertices
    (the vertex nearest the group's middle), short strokes along the edges of every vertex."""
    verts = [bm.verts[i] for i in sorted(indices) if i < len(bm.verts)]
    members = {v.index for v in verts}
    seen, anchors = set(), []
    for start in verts:
        if start.index in seen:
            continue
        group, todo = [], [start]
        seen.add(start.index)
        while todo:
            vert = todo.pop()
            group.append(vert)
            for edge in vert.link_edges:
                other = edge.other_vert(vert)
                if other.index in members and other.index not in seen:
                    seen.add(other.index)
                    todo.append(other)
        centre = sum((v.co for v in group), Vector()) / len(group)
        anchor = min(group, key=lambda v: (v.co - centre).length)
        normal = anchor.normal.copy()
        anchors.append((anchor.co.copy(), normal.normalized() if normal.length > 1e-9 else Vector()))
    segments = []
    for vert in verts:
        for edge in vert.link_edges:
            other = edge.other_vert(vert)
            segments.append(vert.co.copy())
            segments.append(vert.co.lerp(other.co, 0.25))
    return {"anchors": anchors, "segments": segments}


def get(obj):
    entry = _cache.get(obj.name)
    if entry is None or entry["mode"] != obj.mode or entry["mesh"] != obj.data.name:
        try:
            entry = _compute(obj)
        except Exception:
            entry = {"mode": obj.mode, "mesh": obj.data.name, "bevels": {}}
        _cache[obj.name] = entry
    return entry


def target_objects(context):
    """Selected mesh objects with bevels, plus everything in Edit Mode."""
    seen = {}
    for obj in list(getattr(context, "selected_objects", []) or []) + list(getattr(context, "objects_in_mode", []) or []):
        if obj is not None and obj.type == "MESH" and obj.name not in seen and obj.visible_get():
            seen[obj.name] = obj
    return [o for o in seen.values() if bevel_data.bevel_mods(o)]


@persistent
def _on_depsgraph(scene, depsgraph):
    try:
        for update in depsgraph.updates:
            data = update.id
            if isinstance(data, bpy.types.Object):
                if update.is_updated_geometry:
                    invalidate(data.original.name)
            elif isinstance(data, bpy.types.Mesh):
                mesh_name = data.original.name
                for name in [n for n, e in _cache.items() if e["mesh"] == mesh_name]:
                    invalidate(name)
    except Exception:
        _cache.clear()


@persistent
def _on_load(*_args):
    _cache.clear()
    _faces.clear()
    _buttons.clear()
    state["hover"] = None
    state["modal"] = None
    state["highlight"] = []


# Drawing ---------------------------------------------------------------------------------
def _enabled(context):
    try:
        return context.scene.dnmt_mods.show_dots and state["modal"] is None
    except Exception:
        return False


def _placement(context):
    try:
        return context.scene.dnmt_mods.dots_placement
    except Exception:
        return "GEOMETRY"


def _side_dots(context, obj, scale):
    """One dot per bevel, top to bottom in stack order, right of the object's screen box."""
    names = [n for n in bevel_data.bevel_mods(obj) if n in get(obj)["bevels"]]
    if not names:
        return []
    corners = [view.world_to_region_2d(context, obj.matrix_world @ Vector(c)) for c in obj.bound_box]
    corners = [c for c in corners if c is not None]
    if not corners:
        return []
    right = max(c.x for c in corners) + SIDE_GAP * scale
    top = max(c.y for c in corners)
    return [(Vector((right, top - i * SIDE_STEP * scale)), obj.name, name) for i, name in enumerate(names)]


def _dots(context):
    scale = style.ui_scale()
    dots = []
    if _placement(context) == "SIDE":
        for obj in target_objects(context):
            dots.extend(_side_dots(context, obj, scale))
        return dots
    for obj in target_objects(context):
        matrix = obj.matrix_world
        normal_matrix = matrix.to_3x3().inverted_safe().transposed()
        for name, data in get(obj)["bevels"].items():
            for mid, normal in data["anchors"]:
                world = matrix @ mid
                point = view.world_to_region_2d(context, world)
                if point is None:
                    continue
                push = Vector((0.0, 0.0))
                if normal.length > 0.0:
                    step = view.pixel_to_world(context, world, 10.0)
                    tip = view.world_to_region_2d(context, world + (normal_matrix @ normal).normalized() * step)
                    if tip is not None and (tip - point).length > 1e-3:
                        push = (tip - point).normalized() * NORMAL_PUSH * scale
                dots.append((point + push, obj.name, name))
    placed = pure.spread([tuple(d[0]) for d in dots], SPREAD_DISTANCE * scale, SPREAD_STEP * scale)
    return [(Vector(p), d[1], d[2]) for p, d in zip(placed, dots)]


def _draw_px():
    context = bpy.context
    region = context.region
    if region is None:
        return
    key = region.as_pointer()
    if not _enabled(context):
        _buttons.pop(key, None)
        return
    try:
        dots = _dots(context)
    except Exception:
        dots = []
    _buttons[key] = dots
    if not dots:
        return
    scale = style.ui_scale()
    hover = state["hover"]
    batches = prims.Batches()
    label = None
    for pos, obj_name, name in dots:
        color = pure.bevel_color(name)
        if hover is not None and hover[0] == key and hover[1] == obj_name and hover[2] == name:
            radius = HOVER_DOT_RADIUS * scale
            batches.add(COLOR_OUTLINE, prims.dot(pos, radius + 2.5 * scale, 24))
            batches.add(COLOR_RING, prims.ring(pos, radius, radius + 1.5 * scale, 24))
            batches.add(color, prims.dot(pos, radius - 0.5 * scale, 24))
            label = (pos, name)
        else:
            radius = DOT_RADIUS * scale
            batches.add(COLOR_OUTLINE, prims.dot(pos, radius + DOT_OUTLINE * scale, 12))
            batches.add(color, prims.dot(pos, radius, 12))
    batches.draw()
    if label is not None:
        _draw_label(label[0] + Vector(((HOVER_DOT_RADIUS + 6.0) * scale, -4.0 * scale)), pure.display_name(label[1]), scale)


def _draw_label(pos, text, scale):
    try:
        import blf

        font = style.HUD_FONT_ID
        blf.size(font, LABEL_SIZE * scale)
        width, height = blf.dimensions(font, text)
        batches = prims.Batches()
        pad = 4.0 * scale
        centre = (pos.x + width * 0.5, pos.y + height * 0.5)
        batches.add(style.COLOR_HUD_BACKGROUND, prims.round_rect(centre, width + pad * 2, height + pad * 2, 4.0 * scale))
        batches.draw()
        blf.color(font, *style.COLOR_HUD_TITLE)
        blf.position(font, pos.x, pos.y, 0)
        blf.draw(font, text)
    except Exception:
        pass


def _highlight_pairs(context):
    pairs = list(state["highlight"])
    hover = state["hover"]
    if hover is not None and state["modal"] is None:
        pairs.append((hover[1], hover[2]))
    return pairs


def _signature(obj):
    mods = tuple((m.name, m.type, m.show_viewport, round(getattr(m, "width", 0.0), 6), getattr(m, "segments", 0))
                 for m in obj.modifiers)
    return (obj.data.name, len(obj.data.vertices), len(obj.data.edges), mods)


def bevel_faces(obj, name):
    """Local-space (coords, tris) of the faces bevel ``name`` made, or None (not analysed yet)."""
    cached = _faces.get(obj.name)
    if cached is None or cached[0] != _signature(obj):
        return None
    mod = bevel_data.find_mod(obj, name)
    tris = cached[1].faces_of(mod.name) if mod is not None else None
    return None if tris is None else (cached[1].coords, tris)


def request_faces(obj):
    """Analyse ``obj`` later (a timer: not allowed while drawing) unless the cache is current."""
    if obj is None or obj.type != "MESH" or bevel_data.is_edit(obj):
        return
    cached = _faces.get(obj.name)
    if cached is not None and cached[0] == _signature(obj):
        return
    name = obj.name

    def run():
        from ...libs import added_geometry

        target = bpy.data.objects.get(name)
        if target is None:
            return
        mods = [m.name for m in bevel_data.bevel_mods(target).values()]
        result = added_geometry.analyse(target, mods)
        inverse = target.matrix_world.inverted()
        if len(result.coords):
            import numpy as np

            m = np.array(inverse, np.float64)
            result.coords = (result.coords.astype(np.float64) @ m[:3, :3].T + m[:3, 3]).astype("float32")
        _faces[name] = (_signature(target), result)
        view.tag_redraw()

    _defer(run)


def _draw_faces(obj, name, color):
    data = bevel_faces(obj, name)
    if data is None:
        return
    import gpu
    import numpy as np
    from gpu_extras.batch import batch_for_shader

    from ...core.preferences import highlight_lift

    coords, tris = data
    m = np.array(obj.matrix_world, np.float64)
    world = coords.astype(np.float64) @ m[:3, :3].T + m[:3, 3]
    # lift off the surface along vertex normals (prefs Highlight Offset): no z-fighting
    a, b, c = (world[tris[:, i]] for i in range(3))
    normals = np.cross(b - a, c - a)
    vertex_normals = np.zeros_like(world)
    for i in range(3):
        np.add.at(vertex_normals, tris[:, i], normals)
    length = np.maximum(np.linalg.norm(vertex_normals, axis=1), 1e-20)
    size = float(np.linalg.norm(world.max(axis=0) - world.min(axis=0)))
    world = (world + vertex_normals / length[:, None] * highlight_lift(size)).astype(np.float32)
    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    batch = batch_for_shader(shader, "TRIS", {"pos": world[tris].reshape(-1, 3)})
    gpu.state.depth_test_set("LESS_EQUAL")
    shader.bind()
    shader.uniform_float("color", (color[0], color[1], color[2], FACE_ALPHA))
    batch.draw(shader)
    gpu.state.depth_test_set("NONE")


def _draw_view():
    context = bpy.context
    pairs = _highlight_pairs(context)
    if not pairs or bpy.app.background:
        return
    try:
        import gpu
        from gpu_extras.batch import batch_for_shader

        shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
        region = context.region
        gpu.state.blend_set("ALPHA")
        gpu.state.depth_test_set("NONE")
        for obj_name, name in pairs:
            obj = bpy.data.objects.get(obj_name)
            if obj is None or obj.type != "MESH":
                continue
            data = get(obj)["bevels"].get(name)
            if not data or not data["segments"]:
                continue
            _draw_faces(obj, name, pure.bevel_color(name, 0.9))
            gpu.state.blend_set("ALPHA")
            matrix = obj.matrix_world
            coords = [matrix @ co for co in data["segments"]]
            batch = batch_for_shader(shader, "LINES", {"pos": coords})
            shader.bind()
            shader.uniform_float("viewportSize", (region.width, region.height))
            shader.uniform_float("lineWidth", HIGHLIGHT_WIDTH * style.ui_scale())
            shader.uniform_float("color", pure.bevel_color(name, 0.9))
            batch.draw(shader)
        gpu.state.blend_set("NONE")
    except Exception:
        pass


# Clicks ---------------------------------------------------------------------------------
def button_at(region, location):
    dots = _buttons.get(region.as_pointer()) or []
    best = None
    limit = HOVER_RADIUS * style.ui_scale()
    point = Vector(location)
    for pos, obj_name, name in dots:
        distance = (pos - point).length
        if distance <= limit and (best is None or distance < best[0]):
            best = (distance, obj_name, name)
    return None if best is None else (best[1], best[2])


def _set_hover(value):
    if state["hover"] != value:
        state["hover"] = value
        if value is not None:
            request_faces(bpy.data.objects.get(value[1]))
        view.tag_redraw()


def _defer(function):
    def run():
        try:
            function()
        except Exception:
            import traceback

            traceback.print_exc()
        return None

    bpy.app.timers.register(run, first_interval=0.0)


def open_bevel(obj_name, name, window, area, region, screen):
    """Start the bevel modal on ``name`` as if the user clicked its dot."""
    obj = bpy.data.objects.get(obj_name)
    if obj is not None and obj.mode != "EDIT":
        try:
            window.view_layer.objects.active = obj
        except Exception:
            pass
    override = {"window": window, "area": area, "region": region, "screen": screen}
    with bpy.context.temp_override(**override):
        bpy.ops.dnmt_mods.bevel("INVOKE_DEFAULT", target=name, edit_only=True)


class DNMTMODS_GT_dots(bpy.types.Gizmo):
    bl_idname = "DNMTMODS_GT_dots"

    __slots__ = ("item",)

    def setup(self):
        self.item = None

    def draw(self, context):
        pass

    def test_select(self, context, location):
        try:
            if not _enabled(context):
                _set_hover(None)
                return -1
            item = button_at(context.region, location)
            if item is None:
                _set_hover(None)
                return -1
            _set_hover((context.region.as_pointer(), item[0], item[1]))
            return 0
        except Exception:
            return -1

    def invoke(self, context, event):
        self.item = button_at(context.region, (event.mouse_region_x, event.mouse_region_y))
        return {"RUNNING_MODAL"} if self.item is not None else {"CANCELLED"}

    def modal(self, context, event, tweak):
        return {"RUNNING_MODAL"}

    def exit(self, context, cancel):
        item, self.item = self.item, None
        if item is None or cancel:
            return
        window, area, region, screen = context.window, context.area, context.region, context.screen
        _set_hover(None)
        _defer(lambda: open_bevel(item[0], item[1], window, area, region, screen))


class DNMTMODS_GGT_dots(bpy.types.GizmoGroup):
    bl_idname = "DNMTMODS_GGT_dots"
    bl_label = "DNMT Bevel Dots"
    bl_space_type = "VIEW_3D"
    bl_region_type = "WINDOW"
    bl_options = {"PERSISTENT", "SHOW_MODAL_ALL"}

    @classmethod
    def poll(cls, context):
        return getattr(context.scene, "dnmt_mods", None) is not None

    def setup(self, context):
        self.gizmos.new(DNMTMODS_GT_dots.bl_idname)


CLASSES = (DNMTMODS_GT_dots, DNMTMODS_GGT_dots)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    _handlers.append(bpy.types.SpaceView3D.draw_handler_add(_draw_px, (), "WINDOW", "POST_PIXEL"))
    _handlers.append(bpy.types.SpaceView3D.draw_handler_add(_draw_view, (), "WINDOW", "POST_VIEW"))
    bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    bpy.app.handlers.load_post.append(_on_load)


def unregister():
    for handler in _handlers:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(handler, "WINDOW")
        except Exception:
            pass
    _handlers.clear()
    for handlers, function in (
        (bpy.app.handlers.depsgraph_update_post, _on_depsgraph),
        (bpy.app.handlers.load_post, _on_load),
    ):
        if function in handlers:
            handlers.remove(function)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
    _on_load()
