"""Patterned / distance-faded face fill for previews (POST_VIEW).

- Patterns (CAD-like): hatch, cross hatch, dots, grid - in screen space from ``gl_FragCoord``,
  so they cost one branch per fragment and keep their size at any zoom.
- ``DistanceField``: distance to a host surface sampled once on a small 3D grid around the
  preview and uploaded as a 3D texture; the fragment shader reads it per pixel (manual
  trilinear filtering), so the fade follows the true proximity to the surface instead of
  being interpolated between the preview's vertices.
"""

import numpy as np

PATTERNS = ("SOLID", "HATCH", "CROSS", "DOTS", "GRID")
PATTERN_LABELS = {"SOLID": "Solid", "HATCH": "Hatch", "CROSS": "Cross Hatch", "DOTS": "Dots", "GRID": "Grid"}
STROKE_GAIN = 4.0     # pattern strokes: face alpha times this
GAP_GAIN = 0.35       # between strokes

_VERTEX = """
void main()
{
    v_color = color;
    v_field = fieldco;
    gl_Position = ModelViewProjectionMatrix * vec4(pos, 1.0);
}
"""

_FRAGMENT = """
float field_at(vec3 uvw)
{
    ivec3 size = textureSize(field, 0);
    vec3 p = clamp(uvw, 0.0, 1.0) * vec3(size) - 0.5;
    ivec3 i0 = clamp(ivec3(floor(p)), ivec3(0), size - 1);
    ivec3 i1 = min(i0 + 1, size - 1);
    vec3 f = clamp(p - vec3(i0), 0.0, 1.0);
    float c000 = texelFetch(field, ivec3(i0.x, i0.y, i0.z), 0).r;
    float c100 = texelFetch(field, ivec3(i1.x, i0.y, i0.z), 0).r;
    float c010 = texelFetch(field, ivec3(i0.x, i1.y, i0.z), 0).r;
    float c110 = texelFetch(field, ivec3(i1.x, i1.y, i0.z), 0).r;
    float c001 = texelFetch(field, ivec3(i0.x, i0.y, i1.z), 0).r;
    float c101 = texelFetch(field, ivec3(i1.x, i0.y, i1.z), 0).r;
    float c011 = texelFetch(field, ivec3(i0.x, i1.y, i1.z), 0).r;
    float c111 = texelFetch(field, ivec3(i1.x, i1.y, i1.z), 0).r;
    float x0 = mix(mix(c000, c100, f.x), mix(c010, c110, f.x), f.y);
    float x1 = mix(mix(c001, c101, f.x), mix(c011, c111, f.x), f.y);
    return mix(x0, x1, f.z);
}

void main()
{
    int pattern = int(params.x + 0.5);
    float s = max(params.y, 2.0);
    float w = max(1.0, s * 0.16);
    vec2 fc = gl_FragCoord.xy;
    float gain = 1.0;
    if (pattern == 1) {
        gain = mod(fc.x + fc.y, s) < w ? STROKE : GAP;
    }
    else if (pattern == 2) {
        gain = (mod(fc.x + fc.y, s) < w || mod(fc.x - fc.y + 4096.0, s) < w) ? STROKE : GAP;
    }
    else if (pattern == 3) {
        gain = length(mod(fc, s) - 0.5 * s) < s * 0.18 ? STROKE : GAP;
    }
    else if (pattern == 4) {
        gain = (mod(fc.x, s) < w || mod(fc.y, s) < w) ? STROKE : GAP;
    }
    float fade = 1.0;
    if (params.z > 0.5) {
        fade = mix(1.0, params.w, field_at(v_field));
    }
    vec4 c = v_color * tint;
    FragColor = vec4(c.rgb, clamp(c.a * gain, 0.0, 1.0) * fade);
}
"""

_state = {"shader": None, "dummy": None}


def shader():
    if _state["shader"] is None:
        import gpu

        info = gpu.types.GPUShaderCreateInfo()
        info.vertex_in(0, 'VEC3', "pos")
        info.vertex_in(1, 'VEC4', "color")
        info.vertex_in(2, 'VEC3', "fieldco")
        iface = gpu.types.GPUStageInterfaceInfo("dnmt_pattern_iface")
        iface.smooth('VEC4', "v_color")
        iface.smooth('VEC3', "v_field")
        info.vertex_out(iface)
        info.push_constant('MAT4', "ModelViewProjectionMatrix")
        info.push_constant('VEC4', "tint")
        info.push_constant('VEC4', "params")     # pattern, spacing px, use field, fade floor
        info.sampler(0, 'FLOAT_3D', "field")
        info.fragment_out(0, 'VEC4', "FragColor")
        info.define("STROKE", repr(float(STROKE_GAIN)))
        info.define("GAP", repr(float(GAP_GAIN)))
        info.vertex_source(_VERTEX)
        info.fragment_source(_FRAGMENT)
        _state["shader"] = gpu.shader.create_from_info(info)
    return _state["shader"]


def dummy_field():
    if _state["dummy"] is None:
        import gpu

        _state["dummy"] = gpu.types.GPUTexture((1, 1, 1), format='R32F', data=gpu.types.Buffer('FLOAT', 1, [0.0]))
    return _state["dummy"]


def release():
    """Drop the shader and the texture kept here. Call it when the add-on is disabled: Blender
    crashes on exit when Python still holds them after the GPU module is gone."""
    _state.update(shader=None, dummy=None)


def pattern_index(pattern):
    return PATTERNS.index(pattern) if pattern in PATTERNS else 0


class DistanceField:
    """Normalised distance (0 on the surface, 1 at ``falloff`` and beyond) on a grid over
    the box ``lo``..``hi``. ``surface`` is a ``meshview.SurfaceDistance``."""

    def __init__(self, surface, lo, hi, falloff, resolution=24):
        lo, hi = np.asarray(lo, np.float64), np.asarray(hi, np.float64)
        pad = np.maximum((hi - lo) * 0.02, 1e-4)
        self.lo, self.hi = lo - pad, hi + pad
        extent = self.hi - self.lo
        self.shape = tuple(int(max(2, round(resolution * e / extent.max()))) for e in extent)   # x, y, z
        nx, ny, nz = self.shape
        axes = [self.lo[i] + (np.arange(n) + 0.5) / n * extent[i] for i, n in enumerate(self.shape)]
        zz, yy, xx = np.meshgrid(axes[2], axes[1], axes[0], indexing="ij")
        points = np.stack([xx.ravel(), yy.ravel(), zz.ravel()], axis=1)   # x fastest
        d = surface.distances(points)
        self.values = np.clip(np.asarray(d, np.float32) / max(float(falloff), 1e-9), 0.0, 1.0).reshape(nz, ny, nx)
        self._texture = None

    def coords(self, points):
        """Texture coordinates of world points."""
        return ((np.asarray(points, np.float64) - self.lo) / (self.hi - self.lo)).astype(np.float32)

    def sample(self, points):
        """Trilinear CPU sample (tests, per-vertex use)."""
        nx, ny, nz = self.shape
        p = np.clip(self.coords(points), 0.0, 1.0) * np.array([nx, ny, nz]) - 0.5
        i0 = np.clip(np.floor(p).astype(int), 0, [nx - 1, ny - 1, nz - 1])
        i1 = np.minimum(i0 + 1, [nx - 1, ny - 1, nz - 1])
        f = np.clip(p - i0, 0.0, 1.0)
        v = self.values

        def at(ix, iy, iz):
            return v[iz, iy, ix]

        x00 = at(i0[:, 0], i0[:, 1], i0[:, 2]) * (1 - f[:, 0]) + at(i1[:, 0], i0[:, 1], i0[:, 2]) * f[:, 0]
        x10 = at(i0[:, 0], i1[:, 1], i0[:, 2]) * (1 - f[:, 0]) + at(i1[:, 0], i1[:, 1], i0[:, 2]) * f[:, 0]
        x01 = at(i0[:, 0], i0[:, 1], i1[:, 2]) * (1 - f[:, 0]) + at(i1[:, 0], i0[:, 1], i1[:, 2]) * f[:, 0]
        x11 = at(i0[:, 0], i1[:, 1], i1[:, 2]) * (1 - f[:, 0]) + at(i1[:, 0], i1[:, 1], i1[:, 2]) * f[:, 0]
        y0 = x00 * (1 - f[:, 1]) + x10 * f[:, 1]
        y1 = x01 * (1 - f[:, 1]) + x11 * f[:, 1]
        return (y0 * (1 - f[:, 2]) + y1 * f[:, 2]).astype(np.float32)

    def texture(self):
        if self._texture is None:
            import gpu

            flat = np.ascontiguousarray(self.values, np.float32).ravel()
            self._texture = gpu.types.GPUTexture(self.shape, format='R32F', data=gpu.types.Buffer('FLOAT', flat.size, flat))
        return self._texture
