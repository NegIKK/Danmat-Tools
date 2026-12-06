"""Bundled HUD assets: Blender's modifier icons (texture atlas) and the Nerd Font subset.

Built by ``tools/build_hud_assets.py``. The atlas is loaded with numpy straight into a GPU
texture (no bpy.data image, nothing ends up in the .blend); the texture is made on the first
draw, when a GPU context exists.
"""

import json
import pathlib
import zlib

import bpy

from . import hud_glyphs

ASSETS = pathlib.Path(__file__).resolve().parent / "assets"
FONT_PATH = ASSETS / "dnmt_symbols.ttf"
DIM_ALPHA = 0.35      # icon / text opacity of a modifier hidden in the viewport

_state = {"font": None, "index": None, "pixels": None, "texture": None, "shader": None}


# --- icons ----------------------------------------------------------------------------------

def _load_index():
    if _state["index"] is None:
        try:
            _state["index"] = json.loads((ASSETS / "modifier_icons.json").read_text())
        except Exception:
            _state["index"] = {"size": 32, "icons": {}, "types": {}}
    return _state["index"]


def icon_name(mod):
    """Blender's icon of the modifier type (as in the modifier stack), e.g. MOD_BOOLEAN."""
    index = _load_index()
    name = index["types"].get(mod.type)
    if name is None:
        try:
            name = mod.bl_rna.properties['type'].enum_items[mod.type].icon
        except Exception:
            name = 'MODIFIER'
    return name


def has_icon(name):
    return name in _load_index()["icons"]


def atlas_pixels():
    """(count, size, float32 array (count * size, size, 4) bottom-up) or None."""
    if _state["pixels"] is None:
        import numpy as np

        index = _load_index()
        size, count = index["size"], len(index["icons"])
        try:
            raw = zlib.decompress((ASSETS / "modifier_icons.bin").read_bytes())
            pixels = np.frombuffer(raw, dtype=np.uint8).reshape(count * size, size, 4)
        except Exception:
            return None
        _state["pixels"] = (count, size, np.ascontiguousarray(pixels[::-1]).astype(np.float32) / 255.0)
    return _state["pixels"]


def _texture():
    if _state["texture"] is None:
        import gpu

        data = atlas_pixels()
        if data is None:
            return None
        count, size, pixels = data
        buf = gpu.types.Buffer('FLOAT', pixels.size, pixels.ravel())
        _state["texture"] = gpu.types.GPUTexture((size, count * size), format='RGBA32F', data=buf)
        _state["shader"] = gpu.shader.from_builtin('IMAGE_COLOR')
    return _state["texture"]


def icon_uv(name):
    index = _load_index()
    i, count = index["icons"][name], len(index["icons"])
    v0 = (count - 1 - i) / count
    return v0, v0 + 1.0 / count


def draw_icons(items, size):
    """``items``: (icon name, x, y, color) - bottom-left corner in region pixels."""
    if not items:
        return
    texture = _texture()
    if texture is None:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader

    by_color = {}
    for name, x, y, color in items:
        if not has_icon(name):
            name = 'MODIFIER' if has_icon('MODIFIER') else None
            if name is None:
                continue
        v0, v1 = icon_uv(name)
        pos = [(x, y), (x + size, y), (x + size, y + size), (x, y), (x + size, y + size), (x, y + size)]
        uv = [(0, v0), (1, v0), (1, v1), (0, v0), (1, v1), (0, v1)]
        entry = by_color.setdefault(tuple(color), ([], []))
        entry[0].extend(pos)
        entry[1].extend(uv)
    shader = _state["shader"]
    gpu.state.blend_set('ALPHA')
    shader.bind()
    shader.uniform_sampler("image", texture)
    for color, (pos, uv) in by_color.items():
        shader.uniform_float("color", color)
        batch_for_shader(shader, 'TRIS', {"pos": pos, "texCoord": uv}).draw(shader)
    gpu.state.blend_set('NONE')


# --- symbol font ----------------------------------------------------------------------------

def font_id():
    """blf id of the bundled symbol font, or None when it cannot be loaded."""
    if _state["font"] is None:
        import blf

        fid = blf.load(str(FONT_PATH)) if FONT_PATH.exists() else -1
        _state["font"] = fid if fid != -1 else False
    return _state["font"] or None


def glyph(role):
    """(text, blf font id) of a HUD glyph from the set chosen in prefs."""
    from .preferences import get_prefs

    prefs = get_prefs()
    set_id = getattr(prefs, "hud_glyph_set", 'CODICONS') if prefs is not None else 'CODICONS'
    text, symbol = hud_glyphs.glyph(set_id, role)
    fid = font_id() if symbol else None
    if symbol and fid is None:
        return hud_glyphs.FALLBACK.get(role, "?"), 0
    return text, (fid if symbol else 0)


def unregister():
    if _state["font"]:
        import blf

        try:
            blf.unload(str(FONT_PATH))
        except Exception:
            pass
    _state.update(font=None, texture=None, shader=None)
