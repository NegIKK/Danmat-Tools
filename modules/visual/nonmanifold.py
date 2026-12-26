"""Non-Manifold: open and other non-manifold edges of the visible meshes, too thick to miss.

Edges of the evaluated meshes (after modifiers) that do not have exactly two faces are drawn as lines of
a fixed width in pixels with a glow around them, so a hole of two pixels is still a spot on the
screen. Only what is outside counts: edges sunk into other geometry are normal in low poly. That is decided
by the geometry (exposure.py), not by the camera, so an edge is drawn from every side, through the model too.
It is worked out by a timer in small slices after a change; the last answer is drawn until then.

Drawing, in textures of the viewport's size: the pixels of the edges; the nearest edge point for every pixel
around (jump flooding); the colours by the distance to it.
"""

import colorsys
import time
import traceback

import bpy
import numpy as np

from ...core.preferences import get_prefs
from . import exposure

DEFAULTS = {"nonmanifold_color": (1.0, 0.0, 0.0, 1.0), "nonmanifold_glow_color": (0.0, 1.0, 1.0, 0.8),
            "nonmanifold_width": 4.0, "nonmanifold_glow": 24.0}

SLICE, PAUSE, DELAY = 0.012, 0.005, 0.15        # seconds: work, between, after the last change
KEPT = 8                              # answers kept (viewports with different isolation)

_changes = {}                         # object session_uid -> count of geometry changes
_pieces = {}                          # object session_uid -> (what it was made from, exposure.Piece)
_answers = {}                         # what was visible -> {uid: [segments, edge count, batch or None]}
_shown = {}                           # viewport -> its last answer
_job = {"wanted": None, "since": 0.0, "running": None, "key": None}
_gpu = {}                             # shaders and buffers
_state = {"handle": None, "label": (0, 0, False)}


def complement(color):
    h, s, v = colorsys.rgb_to_hsv(*color[:3])
    return colorsys.hsv_to_rgb((h + 0.5) % 1.0, s, v)


def _value(name):
    value = getattr(get_prefs(), name, DEFAULTS[name])
    return value if isinstance(value, float) else tuple(value)


# --- what is outside ------------------------------------------------------------------------------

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


def _source(obj, evaluated):
    return (evaluated.data.as_pointer(), len(evaluated.data.vertices), obj.mode == 'EDIT', _changes.get(obj.session_uid, 0))


def _key(objects, depsgraph):
    """Everything the answer depends on: the visible meshes and where they are."""
    out = []
    for obj in objects:
        evaluated = obj.evaluated_get(depsgraph)
        out.append((obj.session_uid, obj.name, _source(obj, evaluated), tuple(v for row in evaluated.matrix_world for v in row)))
    return tuple(sorted(out, key=lambda item: item[0]))


def find_outside(objects):
    """Generator; returns {uid: (segments, number of edges)} of the edges that are outside."""
    pieces = []
    for name in [o.name for o in objects]:                   # looked up again after every pause
        obj = bpy.data.objects.get(name)
        if obj is None:
            continue
        depsgraph = bpy.context.evaluated_depsgraph_get()
        evaluated = obj.evaluated_get(depsgraph)
        source, matrix = _source(obj, evaluated), evaluated.matrix_world
        kept = _pieces.get(obj.session_uid)
        if kept is None or kept[0] != source:
            editing = obj.mode == 'EDIT'                     # the edited mesh is not in ``data`` yet
            mesh = evaluated.to_mesh() if editing else evaluated.data
            try:
                kept = _pieces[obj.session_uid] = (source, exposure.Piece(obj.session_uid, mesh, matrix))
            finally:
                if editing:
                    evaluated.to_mesh_clear()
        kept[1].matrix = matrix.copy()
        pieces.append((name, kept[1]))
        yield
    if not any(len(piece.open) for _name, piece in pieces):
        return {}
    for name, piece in pieces:
        obj = bpy.data.objects.get(name)
        if piece.tree is None and obj is not None and len(piece.face_vertex):
            depsgraph = bpy.context.evaluated_depsgraph_get()
            piece.build(obj.evaluated_get(depsgraph), depsgraph)
            yield
    return (yield from exposure.classify([piece for _name, piece in pieces if piece.tree is not None]))


def _work():
    """Timer: the wanted answer, a slice at a time."""
    try:
        key = _job["wanted"]
        if key is None or key in _answers:
            _job.update(running=None, wanted=None, key=None)
            return None
        if key != _job["key"]:                               # changed: from the start, once it is quiet
            _job.update(running=None, key=key)
        if _job["running"] is None:
            wait = DELAY - (time.perf_counter() - _job["since"])
            if wait > 0.0 and _shown:
                _job["key"] = None
                return wait
            objects = [o for o in (bpy.data.objects.get(item[1]) for item in key) if o is not None]
            _job["running"] = find_outside(objects)
        end = time.perf_counter() + SLICE
        while time.perf_counter() < end:
            next(_job["running"])
        return PAUSE
    except StopIteration as done:
        while len(_answers) >= KEPT:
            _answers.pop(next(iter(_answers)))
        _answers[key] = {uid: [segments, edges, None] for uid, (segments, edges) in done.value.items()}
        _job.update(running=None, wanted=None, key=None)
        redraw()
    except Exception:
        traceback.print_exc()
        _job.update(running=None, wanted=None, key=None)
        _turn_off()
    return None


def _want(key):
    if _job["wanted"] != key:
        _job.update(wanted=key, since=time.perf_counter())
    if not bpy.app.timers.is_registered(_work):
        bpy.app.timers.register(_work, first_interval=0.0)


def _collect(context):
    """[(world matrix, batch)] for this viewport and (edges, objects, still working)."""
    depsgraph = context.evaluated_depsgraph_get()
    objects = checked_objects(context)
    key, view = _key(objects, depsgraph), context.space_data.as_pointer()
    answer = _answers.get(key)
    if answer is None:
        if _job["wanted"] is None or _job["wanted"] == key or time.perf_counter() - _job["since"] > 0.05:
            _want(key)                                       # two viewports with different objects take turns
    else:
        _shown[view] = answer
    items, edges = [], 0
    shown = _shown.get(view, {})
    for obj in objects:
        entry = shown.get(obj.session_uid)
        if entry is None:
            continue
        if entry[2] is None:
            entry[2] = _batch(entry[0])
        items.append((obj.evaluated_get(depsgraph).matrix_world.copy(), entry[2]))
        edges += entry[1]
    return items, (edges, len(items), answer is None)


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
    v_a = (A.xy / A.w * 0.5 + 0.5) * view.xy;                /* pixels */
    v_b = (B.xy / B.w * 0.5 + 0.5) * view.xy;
    vec2 along = v_b - v_a;
    along = length(along) > 1e-4 ? normalize(along) : vec2(1.0, 0.0);
    vec2 across = vec2(-along.y, along.x);
    v_p = (corner.x < 0.0 ? v_a : v_b) + (along * corner.x + across * corner.y) * view.z;
    gl_Position = vec4(v_p / view.xy * 2.0 - 1.0, 0.0, 1.0);
}
"""

_SEED_FRAGMENT = """
void main()
{
    vec2 line = v_b - v_a;
    vec2 point = v_a + line * clamp(dot(v_p - v_a, line) / max(dot(line, line), 1e-8), 0.0, 1.0);
    float d = length(v_p - point);
    if (d >= view.z) { discard; }
    FragColor = vec4(point, 0.0, 1.0);
    gl_FragDepth = d / view.z;                               /* the nearest edge stays */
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
    /* no glow under a transparent line; weighted by opacity, so an invisible one leaves no fringe */
    float glow_alpha = glow_color.a * near * near * (1.0 - core);
    float alpha = glow_alpha + color.a * core;
    if (alpha <= 0.0) { discard; }
    FragColor = vec4((glow_color.rgb * glow_alpha + color.rgb * color.a * core) / alpha, alpha);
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
    iface.flat('VEC2', "v_a")
    iface.flat('VEC2', "v_b")
    info.vertex_out(iface)
    info.push_constant('MAT4', "ModelViewProjectionMatrix")
    info.push_constant('VEC4', "view")                       # width, height, radius px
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
    """Edges and their glow into the current framebuffer; ``items``: [(matrix, batch)]."""
    import gpu

    scale = bpy.context.preferences.system.ui_scale
    radius = max(_value("nonmanifold_width") * scale * 0.5, 0.5)
    glow = radius + _value("nonmanifold_glow") * scale
    source, target = _prepare(size)
    viewport = gpu.state.viewport_get()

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
            shader.uniform_float("view", (*size, radius + 1.0, 0.0))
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
        shader.uniform_float("color", _value("nonmanifold_color"))
        shader.uniform_float("glow_color", _value("nonmanifold_glow_color"))
        shader.uniform_float("sizes", (radius, glow, 0.0, 0.0))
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
    items, label = _collect(context)
    if label != _state["label"]:
        _state["label"] = label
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
    """A new edge colour brings its complementary glow; the glow can be changed after that.

    Opacity is not a new colour: it leaves the glow alone, and the glow keeps its own."""
    color = prefs.nonmanifold_color[:3]
    if color != prefs.nonmanifold_glow_source[:]:
        prefs.nonmanifold_glow_source = color
        prefs.nonmanifold_glow_color = (*complement(color), prefs.nonmanifold_glow_color[3])
    redraw()


def _forget():
    if bpy.app.timers.is_registered(_work):
        bpy.app.timers.unregister(_work)
    _job.update(wanted=None, running=None, key=None)
    for kept in (_changes, _pieces, _answers, _shown):
        kept.clear()


def _release():
    _gpu.clear()
    _forget()


def _set(on):
    if on and _state["handle"] is None:
        _state["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw, (), 'WINDOW', 'POST_VIEW')
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    elif not on and _state["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_state["handle"], 'WINDOW')
        _state.update(handle=None, label=(0, 0, False))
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
            uid = update.id.original.session_uid
            _changes[uid] = _changes.get(uid, 0) + 1


@bpy.app.handlers.persistent
def _on_reset(*_args):
    _forget()
    _set(bpy.context.window_manager.dnmt_nonmanifold)        # a loaded file starts with it off


HANDLERS = ("load_post", "undo_post", "redo_post")


def draw_toggle(layout, context, text=None):
    args = {} if text is None else {"text": text}
    layout.prop(context.window_manager, "dnmt_nonmanifold", toggle=True, icon='MOD_EDGESPLIT', **args)


def draw_state(layout, context):
    if context.window_manager.dnmt_nonmanifold:
        edges, objects, working = _state["label"]
        text = f"{edges} edges outside, {objects} objects" if edges else "" if working else "None outside"
        layout.label(text=text + ("  Checking..." if working else ""),
                     icon='SORTTIME' if working else 'ERROR' if edges else 'CHECKMARK')


def draw_ui(layout, context):
    prefs = get_prefs()
    draw_toggle(layout, context)
    draw_state(layout, context)
    if prefs is not None:
        col = layout.column(align=True)
        row = col.row(align=True)
        row.prop(prefs, "nonmanifold_color", text="")
        row.prop(prefs, "nonmanifold_glow_color", text="")
        col.prop(prefs, "nonmanifold_width")
        col.prop(prefs, "nonmanifold_glow")


class VIEW3D_PT_dnmt_nonmanifold(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'HEADER'
    bl_label = "Non-Manifold Edges"
    bl_ui_units_x = 11

    def draw(self, context):
        layout, prefs = self.layout, get_prefs()
        layout.label(text="Non-Manifold Edges")
        draw_state(layout, context)
        layout.use_property_split = True
        layout.use_property_decorate = False
        if prefs is not None:
            col = layout.column()
            for name in ("nonmanifold_color", "nonmanifold_glow_color", "nonmanifold_width", "nonmanifold_glow"):
                col.prop(prefs, name)


def register():
    bpy.utils.register_class(VIEW3D_PT_dnmt_nonmanifold)
    bpy.types.WindowManager.dnmt_nonmanifold = bpy.props.BoolProperty(
        name="Non-Manifold Edges",
        description=("Mark open edges (holes), edges with more than two faces and loose edges of every mesh visible in the "
                     "viewport, after modifiers. Only edges that are outside, not those sunk into other geometry; drawn from every side. Objects shown as wire or bounds are skipped"),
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
    bpy.utils.unregister_class(VIEW3D_PT_dnmt_nonmanifold)
