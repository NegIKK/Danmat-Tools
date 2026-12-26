"""Non-Manifold: open and other non-manifold edges of the visible meshes, too thick to miss.

Edges of the evaluated meshes (after modifiers) that do not have exactly two faces are drawn as lines of
a fixed width in pixels with a glow around them, so a hole of two pixels is still a spot on the
screen. Only what is seen directly: edges inside or behind other geometry are left out, with their glow.

Three steps in textures of the viewport's size: the pixels of the edges, each tested against the depth of
the view at the edge itself; the nearest such point for every pixel around (jump flooding); the colours by
the distance to it.
"""

import colorsys
import traceback

import bpy
import numpy as np

from ...core.preferences import get_prefs

DEFAULTS = {"nonmanifold_color": (1.0, 0.0, 0.0), "nonmanifold_glow_color": (0.0, 1.0, 1.0),
            "nonmanifold_width": 4.0, "nonmanifold_glow": 24.0}
DEPTH_TOLERANCE = 1.2e-7               # rounding of the depth buffer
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
        v_p = vec2(0.0);
        v_a = v_b = vec3(0.0);
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
        return;
    }
    float t = na / (na - nb);
    if (na <= 0.0) { A = mix(A, B, min(t + 1e-4, 1.0)); }
    else if (nb <= 0.0) { B = mix(A, B, max(t - 1e-4, 0.0)); }
    v_a = (A.xyz / A.w * 0.5 + 0.5) * vec3(view.xy, 1.0);    /* pixels and depth */
    v_b = (B.xyz / B.w * 0.5 + 0.5) * vec3(view.xy, 1.0);
    vec2 along = v_b.xy - v_a.xy;
    along = length(along) > 1e-4 ? normalize(along) : vec2(1.0, 0.0);
    vec2 across = vec2(-along.y, along.x);
    v_p = (corner.x < 0.0 ? v_a.xy : v_b.xy) + (along * corner.x + across * corner.y) * view.z;
    gl_Position = vec4(v_p / view.xy * 2.0 - 1.0, 0.0, 1.0);
}
"""

# The nearest point of the edge, if it is seen: its depth against the depth of the view there. The surface
# the edge belongs to is at that depth too, so its slope inside the pixel is allowed for.
_SEED_FRAGMENT = """
float depth_at(ivec2 p)
{
    return texelFetch(scene, clamp(p, ivec2(0), ivec2(view.xy) - 1), 0).r;
}

float slope(float here, float before, float after)
{
    float back = here - before, ahead = after - here;
    return abs(back) < abs(ahead) ? back : ahead;            /* not across an outline */
}

void main()
{
    vec2 line = v_b.xy - v_a.xy;
    float t = clamp(dot(v_p - v_a.xy, line) / max(dot(line, line), 1e-8), 0.0, 1.0);
    vec3 point = mix(v_a, v_b, t);
    float d = length(v_p - point.xy);
    if (d >= view.z || point.x < 0.0 || point.y < 0.0 || point.x >= view.x || point.y >= view.y) { discard; }
    ivec2 p = ivec2(floor(point.xy));
    float here = depth_at(p);
    vec2 grad = vec2(slope(here, depth_at(p - ivec2(1, 0)), depth_at(p + ivec2(1, 0))),
                     slope(here, depth_at(p - ivec2(0, 1)), depth_at(p + ivec2(0, 1))));
    float surface = here + dot(grad, point.xy - (vec2(p) + 0.5));
    if (point.z > surface + 0.05 * (abs(grad.x) + abs(grad.y)) + view.w) { discard; }
    FragColor = vec4(point.xy, 0.0, 1.0);
    gl_FragDepth = d / view.z;
}
"""

_SCREEN_VERTEX = """
void main()
{
    gl_Position = vec4(pos, 0.0, 1.0);
}
"""

# Jump flooding: every pixel takes the nearest of the points its neighbours at ``jump`` pixels know.
_SPREAD_FRAGMENT = """
void main()
{
    ivec2 size = textureSize(points, 0);
    vec2 best = vec2(-1.0);
    float nearest = 1e20;
    for (int y = -1; y <= 1; y++) {
        for (int x = -1; x <= 1; x++) {
            ivec2 p = ivec2(gl_FragCoord.xy) + ivec2(x, y) * jump;
            if (any(lessThan(p, ivec2(0))) || any(greaterThanEqual(p, size))) { continue; }
            vec2 point = texelFetch(points, p, 0).xy;
            if (point.x < 0.0) { continue; }
            float d = distance(point, gl_FragCoord.xy);
            if (d < nearest) { nearest = d; best = point; }
        }
    }
    FragColor = vec4(best, 0.0, 1.0);
}
"""

_GLOW_FRAGMENT = """
void main()
{
    vec2 point = texelFetch(points, ivec2(gl_FragCoord.xy), 0).xy;
    float d = distance(point, gl_FragCoord.xy);
    if (point.x < 0.0 || d >= sizes.y) { discard; }
    float near = 1.0 - d / sizes.y;                          /* 1 on the edge, 0 at the end of the glow */
    float core = clamp(sizes.x + 0.5 - d, 0.0, 1.0);
    FragColor = mix(vec4(glow_color.rgb, near * near * sizes.z), vec4(color.rgb, 1.0), core);
}
"""


def _seed_shader():
    import gpu

    info = gpu.types.GPUShaderCreateInfo()
    info.vertex_in(0, 'VEC3', "a")
    info.vertex_in(1, 'VEC3', "b")
    info.vertex_in(2, 'VEC2', "corner")
    iface = gpu.types.GPUStageInterfaceInfo("dnmt_nm_seed_iface")
    iface.smooth('VEC2', "v_p")
    iface.flat('VEC3', "v_a")
    iface.flat('VEC3', "v_b")
    info.vertex_out(iface)
    info.push_constant('MAT4', "ModelViewProjectionMatrix")
    info.push_constant('VEC4', "view")                       # width, height, radius px, depth tolerance
    info.sampler(0, 'FLOAT_2D', "scene")
    info.depth_write('ANY')
    info.fragment_out(0, 'VEC4', "FragColor")
    info.vertex_source(_LINE_VERTEX)
    info.fragment_source(_SEED_FRAGMENT)
    return gpu.shader.create_from_info(info)


def _screen_shader(fragment, constants):
    import gpu

    info = gpu.types.GPUShaderCreateInfo()
    info.vertex_in(0, 'VEC2', "pos")
    for kind, name in constants:
        info.push_constant(kind, name)
    info.sampler(0, 'FLOAT_2D', "points")
    info.fragment_out(0, 'VEC4', "FragColor")
    info.vertex_source(_SCREEN_VERTEX)
    info.fragment_source(fragment)
    return gpu.shader.create_from_info(info)


def _prepare(size):
    import gpu
    from gpu_extras.batch import batch_for_shader

    if not _gpu:
        glow = _screen_shader(_GLOW_FRAGMENT, (('VEC4', "color"), ('VEC4', "glow_color"), ('VEC4', "sizes")))
        _gpu.update(seed=_seed_shader(), spread=_screen_shader(_SPREAD_FRAGMENT, (('INT', "jump"),)), glow=glow, buffers={},
                    screen=batch_for_shader(glow, 'TRI_STRIP', {"pos": ((-1, -1), (1, -1), (-1, 1), (1, 1))}))
    buffers = _gpu["buffers"]
    if size not in buffers:
        if len(buffers) >= 4:                                # a resized viewport leaves its old sizes
            buffers.pop(next(iter(buffers)))
        # not a GPUOffScreen: creating one while drawing takes the place of the viewport for that frame
        depth = gpu.types.GPUTexture(size, format='DEPTH_COMPONENT32F')
        pair = []
        for _ in range(2):
            points = gpu.types.GPUTexture(size, format='RG32F')
            pair.append((gpu.types.GPUFrameBuffer(depth_slot=depth, color_slots=points), points))
        buffers[size] = pair
    return buffers[size]


def draw_edges(items, perspective, size):
    """Edges that are seen, and their glow, into the current framebuffer; ``items``: [(matrix, batch)]."""
    import gpu

    scale = bpy.context.preferences.system.ui_scale
    radius = max(_value("nonmanifold_width") * scale * 0.5, 0.5)
    glow = radius + _value("nonmanifold_glow") * scale
    source, target = _prepare(size)
    viewport = gpu.state.viewport_get()
    x, y = viewport[:2]
    depth = gpu.state.active_framebuffer_get().read_depth(x, y, *size)
    depth.dimensions = size[0] * size[1]
    scene = gpu.types.GPUTexture(size, format='R32F', data=depth)

    try:
        gpu.state.face_culling_set('NONE')
        gpu.state.blend_set('NONE')
        with source[0].bind():
            gpu.state.viewport_set(0, 0, *size)
            source[0].clear(color=(-1.0, -1.0, 0.0, 0.0), depth=1.0)
            gpu.state.depth_test_set('LESS_EQUAL')
            gpu.state.depth_mask_set(True)
            shader = _gpu["seed"]
            shader.bind()
            shader.uniform_float("view", (*size, radius + 1.0, DEPTH_TOLERANCE))
            shader.uniform_sampler("scene", scene)
            for matrix, batch in items:
                shader.uniform_float("ModelViewProjectionMatrix", perspective @ matrix)
                batch.draw(shader)
        gpu.state.depth_test_set('NONE')
        gpu.state.depth_mask_set(False)
        shader = _gpu["spread"]
        jump = 1
        while jump * 2 < glow:
            jump *= 2
        while jump:
            with target[0].bind():
                gpu.state.viewport_set(0, 0, *size)
                shader.bind()
                shader.uniform_int("jump", jump)
                shader.uniform_sampler("points", source[1])
                _gpu["screen"].draw(shader)
            source, target = target, source
            jump //= 2
        gpu.state.viewport_set(*viewport)
        gpu.state.blend_set('ALPHA')
        shader = _gpu["glow"]
        shader.bind()
        shader.uniform_float("color", (*_value("nonmanifold_color"), 1.0))
        shader.uniform_float("glow_color", (*_value("nonmanifold_glow_color"), 1.0))
        shader.uniform_float("sizes", (radius, glow, GLOW, 0.0))
        shader.uniform_sampler("points", source[1])
        _gpu["screen"].draw(shader)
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
        layout.label(text=f"{edges} edges, {objects} objects, hidden included" if edges else "None on visible objects",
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
                     "viewport, after modifiers. Only edges seen directly, not those inside other geometry. Objects shown as wire or bounds are skipped"),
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
