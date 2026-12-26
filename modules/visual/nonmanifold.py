"""Non-Manifold: open and other non-manifold edges of the visible meshes, too thick to miss.

Edges of the evaluated meshes (after modifiers) that do not have exactly two faces are drawn as lines of
a fixed width in pixels with a glow around them, so a hole of two pixels is still a spot on the
screen. Hidden behind geometry they are dimmer.

The glow: every edge is a quad with round ends in an offscreen buffer, its depth is the distance to the edge
- the depth test leaves the nearest one, so crossing edges do not add up. One pass colours the result.
"""

import colorsys
import traceback

import bpy
import numpy as np

from ...core.preferences import get_prefs

DEFAULTS = {"nonmanifold_color": (1.0, 0.0, 0.0), "nonmanifold_glow_color": (0.0, 1.0, 1.0),
            "nonmanifold_width": 4.0, "nonmanifold_glow": 24.0}
HIDDEN = 0.6                          # opacity of edges behind geometry
GLOW = 0.8                            # opacity of the glow next to the edge

_edges = {}                           # object session_uid -> (what it was made from, batch or None, edge count)
_gpu = {}                             # shaders and offscreen buffers
_state = {"handle": None, "total": (0, 0)}


def complement(color):
    h, s, v = colorsys.rgb_to_hsv(*color[:3])
    return colorsys.hsv_to_rgb((h + 0.5) % 1.0, s, v)


def _value(name):
    value = getattr(get_prefs(), name, DEFAULTS[name])
    return value if isinstance(value, float) else tuple(value)


# --- edges --------------------------------------------------------------------------------------

def open_edges(mesh):
    """(n, 2, 3) end points of the edges without exactly two faces."""
    count = len(mesh.edges)
    if not count or not len(mesh.polygons):                  # wire objects have no surface to have holes in
        return np.empty((0, 2, 3), np.float32)
    corners = np.empty(len(mesh.loops), np.int32)
    mesh.loops.foreach_get("edge_index", corners)
    picked = np.flatnonzero(np.bincount(corners, minlength=count) != 2)
    if not len(picked):
        return np.empty((0, 2, 3), np.float32)
    ends = np.empty(count * 2, np.int32)
    mesh.edges.foreach_get("vertices", ends)
    points = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get("co", points)
    return points.reshape(-1, 3)[ends.reshape(-1, 2)[picked]]


def object_edges(obj, depsgraph):
    evaluated = obj.evaluated_get(depsgraph)
    if obj.mode != 'EDIT':
        return open_edges(evaluated.data)
    mesh = evaluated.to_mesh()                               # the edited mesh is not in ``data`` yet
    try:
        return open_edges(mesh)
    finally:
        evaluated.to_mesh_clear()


def checked_objects(context):
    """Visible in this viewport (isolation counts), without wire and bounds: those are cutters."""
    return [o for o in context.visible_objects if o.type == 'MESH' and o.display_type not in {'WIRE', 'BOUNDS'}]


def _batch(points):
    import gpu

    count = len(points)
    layout = gpu.types.GPUVertFormat()
    layout.attr_add(id="a", comp_type='F32', len=3, fetch_mode='FLOAT')
    layout.attr_add(id="b", comp_type='F32', len=3, fetch_mode='FLOAT')
    layout.attr_add(id="corner", comp_type='F32', len=2, fetch_mode='FLOAT')
    vertices = gpu.types.GPUVertBuf(layout, count * 4)
    vertices.attr_fill("a", np.repeat(points[:, 0], 4, axis=0))
    vertices.attr_fill("b", np.repeat(points[:, 1], 4, axis=0))
    vertices.attr_fill("corner", np.tile(np.array([(-1, -1), (1, -1), (1, 1), (-1, 1)], np.float32), (count, 1)))
    triangles = (np.arange(count, dtype=np.int32)[:, None, None] * 4 + np.array([(0, 1, 2), (0, 2, 3)], np.int32)).reshape(-1, 3)
    return gpu.types.GPUBatch(type='TRIS', buf=vertices, elem=gpu.types.GPUIndexBuf(type='TRIS', seq=triangles))


def _collect(context):
    """[(world matrix, batch)] for this viewport."""
    depsgraph = context.evaluated_depsgraph_get()
    out, total = [], 0
    for obj in checked_objects(context):
        evaluated = obj.evaluated_get(depsgraph)
        source = (evaluated.data.as_pointer(), len(evaluated.data.vertices), obj.mode == 'EDIT')
        entry = _edges.get(obj.session_uid)
        if entry is None or entry[0] != source:
            points = object_edges(obj, depsgraph)
            entry = _edges[obj.session_uid] = (source, _batch(points) if len(points) else None, len(points))
        if entry[1] is not None:
            out.append((evaluated.matrix_world.copy(), entry[1]))
            total += entry[2]
    return out, (total, len(out))


# --- drawing ------------------------------------------------------------------------------------

_LINE_VERTEX = """
void main()
{
    vec4 A = ModelViewProjectionMatrix * vec4(a, 1.0);
    vec4 B = ModelViewProjectionMatrix * vec4(b, 1.0);
    float na = A.z + A.w, nb = B.z + B.w;                    /* in front of the near plane: positive */
    if (na <= 0.0 && nb <= 0.0) {
        v_p = v_a = v_b = vec2(0.0);
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
        return;
    }
    float t = na / (na - nb);
    if (na <= 0.0) { A = mix(A, B, min(t + 1e-4, 1.0)); }
    else if (nb <= 0.0) { B = mix(A, B, max(t - 1e-4, 0.0)); }
    vec2 half_size = view.xy * 0.5;
    v_a = A.xy / A.w * half_size;
    v_b = B.xy / B.w * half_size;
    vec2 along = v_b - v_a;
    along = length(along) > 1e-4 ? normalize(along) : vec2(1.0, 0.0);
    vec2 across = vec2(-along.y, along.x);
    vec4 end = corner.x < 0.0 ? A : B;
    v_p = (corner.x < 0.0 ? v_a : v_b) + (along * corner.x + across * corner.y) * view.z;
    gl_Position = vec4(v_p / half_size, end.z / end.w - view.w, 1.0);
}
"""

_DISTANCE = """
float edge_distance()
{
    vec2 line = v_b - v_a;
    float t = clamp(dot(v_p - v_a, line) / max(dot(line, line), 1e-8), 0.0, 1.0);
    return length(v_p - v_a - line * t);
}
"""

_FIELD_FRAGMENT = _DISTANCE + """
void main()
{
    float d = edge_distance() / view.z;
    if (d >= 1.0) { discard; }
    FragColor = vec4(1.0 - d, 0.0, 0.0, 1.0);
    gl_FragDepth = d;
}
"""

_LINE_FRAGMENT = _DISTANCE + """
void main()
{
    float alpha = clamp(view.z - edge_distance(), 0.0, 1.0);
    if (alpha <= 0.0) { discard; }
    FragColor = vec4(color.rgb, alpha);
}
"""

_GLOW_VERTEX = """
void main()
{
    v_uv = pos * 0.5 + 0.5;
    gl_Position = vec4(pos, 0.0, 1.0);
}
"""

_GLOW_FRAGMENT = """
void main()
{
    float near = texture(field, v_uv).r;                     /* 1 on the edge, 0 at the end of the glow */
    if (near <= 0.0) { discard; }
    float d = (1.0 - near) * sizes.y;
    float core = clamp(sizes.x + 0.5 - d, 0.0, 1.0);
    FragColor = mix(vec4(glow_color.rgb, near * near * sizes.w), vec4(color.rgb, sizes.z), core);
}
"""


def _line_shader(name, fragment, writes_depth):
    import gpu

    info = gpu.types.GPUShaderCreateInfo()
    info.vertex_in(0, 'VEC3', "a")
    info.vertex_in(1, 'VEC3', "b")
    info.vertex_in(2, 'VEC2', "corner")
    iface = gpu.types.GPUStageInterfaceInfo(name)
    iface.smooth('VEC2', "v_p")
    iface.flat('VEC2', "v_a")
    iface.flat('VEC2', "v_b")
    info.vertex_out(iface)
    info.push_constant('MAT4', "ModelViewProjectionMatrix")
    info.push_constant('VEC4', "view")                       # width, height, radius px, depth offset
    info.push_constant('VEC4', "color")
    if writes_depth:
        info.depth_write('ANY')
    info.fragment_out(0, 'VEC4', "FragColor")
    info.vertex_source(_LINE_VERTEX)
    info.fragment_source(fragment)
    return gpu.shader.create_from_info(info)


def _glow_shader():
    import gpu

    info = gpu.types.GPUShaderCreateInfo()
    info.vertex_in(0, 'VEC2', "pos")
    iface = gpu.types.GPUStageInterfaceInfo("dnmt_nm_glow_iface")
    iface.smooth('VEC2', "v_uv")
    info.vertex_out(iface)
    info.push_constant('VEC4', "color")
    info.push_constant('VEC4', "glow_color")
    info.push_constant('VEC4', "sizes")                      # edge radius, glow radius, edge opacity, glow opacity
    info.sampler(0, 'FLOAT_2D', "field")
    info.fragment_out(0, 'VEC4', "FragColor")
    info.vertex_source(_GLOW_VERTEX)
    info.fragment_source(_GLOW_FRAGMENT)
    return gpu.shader.create_from_info(info)


def _prepare(size):
    import gpu
    from gpu_extras.batch import batch_for_shader

    if not _gpu:
        glow = _glow_shader()
        _gpu.update(field=_line_shader("dnmt_nm_field_iface", _FIELD_FRAGMENT, True),
                    line=_line_shader("dnmt_nm_line_iface", _LINE_FRAGMENT, False), glow=glow, buffers={},
                    screen=batch_for_shader(glow, 'TRI_STRIP', {"pos": ((-1, -1), (1, -1), (-1, 1), (1, 1))}))
    buffers = _gpu["buffers"]
    if size not in buffers:
        if len(buffers) >= 4:                                # a resized viewport leaves its old sizes
            buffers.pop(next(iter(buffers)))
        # not a GPUOffScreen: creating one while drawing takes the place of the viewport for that frame
        field = gpu.types.GPUTexture(size, format='RGBA16F')
        depth = gpu.types.GPUTexture(size, format='DEPTH_COMPONENT32F')
        buffers[size] = (gpu.types.GPUFrameBuffer(depth_slot=depth, color_slots=field), field, depth)
    return buffers[size]


def draw_edges(items, perspective, size):
    """Glow and edges into the current framebuffer; ``items``: [(matrix, batch)]."""
    import gpu

    scale = bpy.context.preferences.system.ui_scale
    radius = max(_value("nonmanifold_width") * scale * 0.5, 0.5)
    glow = radius + _value("nonmanifold_glow") * scale
    color, glow_color = (*_value("nonmanifold_color"), 1.0), (*_value("nonmanifold_glow_color"), 1.0)
    buffer, field, _depth = _prepare(size)
    viewport = gpu.state.viewport_get()

    def lines(shader, view):
        shader.bind()
        shader.uniform_float("view", view)
        if shader is _gpu["line"]:
            shader.uniform_float("color", color)
        for matrix, batch in items:
            shader.uniform_float("ModelViewProjectionMatrix", perspective @ matrix)
            batch.draw(shader)

    try:
        gpu.state.face_culling_set('NONE')
        with buffer.bind():
            gpu.state.viewport_set(0, 0, *size)
            buffer.clear(color=(0.0, 0.0, 0.0, 0.0), depth=1.0)
            gpu.state.blend_set('NONE')
            gpu.state.depth_test_set('LESS_EQUAL')
            gpu.state.depth_mask_set(True)
            lines(_gpu["field"], (*size, glow, 0.0))
        gpu.state.viewport_set(*viewport)
        gpu.state.blend_set('ALPHA')
        gpu.state.depth_test_set('NONE')
        gpu.state.depth_mask_set(False)
        shader = _gpu["glow"]
        shader.bind()
        shader.uniform_float("color", color)
        shader.uniform_float("glow_color", glow_color)
        shader.uniform_float("sizes", (radius, glow, HIDDEN, GLOW))
        shader.uniform_sampler("field", field)
        _gpu["screen"].draw(shader)
        gpu.state.depth_test_set('LESS_EQUAL')               # in front of geometry: at full strength
        lines(_gpu["line"], (*size, radius + 0.5, 2e-5))
    finally:
        gpu.state.depth_test_set('NONE')
        gpu.state.depth_mask_set(False)
        gpu.state.blend_set('NONE')


def _turn_off():
    bpy.context.window_manager.dnmt_nonmanifold = False


def _draw():
    try:
        _draw_view(bpy.context)
    except Exception:                                        # once, not on every redraw
        traceback.print_exc()
        if not bpy.app.timers.is_registered(_turn_off):
            bpy.app.timers.register(_turn_off, first_interval=0.0)


def _draw_view(context):
    region, view = context.region, context.region_data
    if region is None or view is None:
        return
    items, total = _collect(context)
    if total != _state["total"]:
        _state["total"] = total
        for other in context.area.regions:                   # the count in the N-panel
            if other.type == 'UI':
                other.tag_redraw()
    if items:
        draw_edges(items, view.perspective_matrix.copy(), (region.width, region.height))


# --- on / off ---------------------------------------------------------------------------------------

def redraw(_self=None, _context=None):
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def color_changed(prefs, _context=None):
    """A new edge colour brings its complementary glow; the glow can be changed after that."""
    prefs.nonmanifold_glow_color = complement(prefs.nonmanifold_color)
    redraw()


def _release():
    _gpu.clear()
    _edges.clear()


def _set(on):
    if on and _state["handle"] is None:
        _state["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw, (), 'WINDOW', 'POST_VIEW')
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    elif not on and _state["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_state["handle"], 'WINDOW')
        _state.update(handle=None, total=(0, 0))
        if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
            bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
        _release()


def _toggled(self, context):
    _set(self.dnmt_nonmanifold)
    redraw()


@bpy.app.handlers.persistent
def _on_depsgraph(_scene, depsgraph):
    for update in depsgraph.updates:
        if update.is_updated_geometry and isinstance(update.id, bpy.types.Object):
            _edges.pop(update.id.original.session_uid, None)


@bpy.app.handlers.persistent
def _on_reset(*_args):
    _edges.clear()
    _set(bpy.context.window_manager.dnmt_nonmanifold)        # a loaded file starts with it off


HANDLERS = ("load_post", "undo_post", "redo_post")


def draw_ui(layout, context):
    manager, prefs = context.window_manager, get_prefs()
    layout.prop(manager, "dnmt_nonmanifold", toggle=True, icon='MOD_EDGESPLIT')
    if manager.dnmt_nonmanifold:
        edges, objects = _state["total"]
        layout.label(text=f"{edges} edges, {objects} objects" if edges else "None on visible objects",
                     icon='ERROR' if edges else 'CHECKMARK')
    if prefs is not None:
        col = layout.column(align=True)
        row = col.row(align=True)
        row.prop(prefs, "nonmanifold_color", text="")
        row.prop(prefs, "nonmanifold_glow_color", text="")
        col.prop(prefs, "nonmanifold_width")
        col.prop(prefs, "nonmanifold_glow")


def register():
    bpy.types.WindowManager.dnmt_nonmanifold = bpy.props.BoolProperty(
        name="Non-Manifold Edges",
        description=("Mark open edges (holes), edges with more than two faces and loose edges of every mesh visible in the "
                     "viewport, after modifiers. Objects shown as wire or bounds are skipped"),
        default=False, update=_toggled, options={'SKIP_SAVE'})
    for name in HANDLERS:
        getattr(bpy.app.handlers, name).append(_on_reset)


def unregister():
    for name in HANDLERS:
        handlers = getattr(bpy.app.handlers, name)
        if _on_reset in handlers:
            handlers.remove(_on_reset)
    _set(False)
    del bpy.types.WindowManager.dnmt_nonmanifold
