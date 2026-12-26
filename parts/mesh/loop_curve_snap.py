"""Snapping for Loop Curve with the settings of Blender's magnet: vertices, edges, faces, increments.

Targets are the visible meshes and the edited mesh without the vertices that move. Their screen
positions are kept while the view stays the same.
"""

import math

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from ...libs.dnmt_draw import style, view

RADIUS = 14.0                    # px around the mouse
STEP_PIXELS = 12.0               # an increment is at least this long on the screen


def elements(tools):
    found = set(getattr(tools, "snap_elements_base", None) or tools.snap_elements)
    return found or {'INCREMENT'}


def step(view_context, point):
    """Increment at ``point``: a power of ten of the grid, as the grid shown at this zoom."""
    overlay = getattr(view_context.space_data, "overlay", None)
    grid = getattr(overlay, "grid_scale", 1.0) or 1.0
    pixels = view.pixel_to_world(view_context, point, STEP_PIXELS)
    return grid * 10.0 ** math.ceil(math.log10(max(pixels / grid, 1e-9)))


class Snapper:
    def __init__(self, context, obj, bm, moving):
        self.depsgraph, self.scene, self.obj = context.evaluated_depsgraph_get(), context.scene, obj
        self.matrix = obj.matrix_world.copy()
        self.objects = [o.name for o in context.visible_objects if o.type == 'MESH' and o is not obj]
        verts = [v for v in bm.verts if not v.hide and v.index not in moving]
        number = {v.index: k for k, v in enumerate(verts)}
        coords = [v.co.copy() for v in verts]
        edges = [[number[v.index] for v in e.verts] for e in bm.edges if not e.hide and all(v.index in number for v in e.verts)]
        faces = [[number[v.index] for v in f.verts] for f in bm.faces if not f.hide and all(v.index in number for v in f.verts)]
        self.tree = BVHTree.FromPolygons(coords, faces) if faces else None
        self.own = (self._world(np.array(coords, float).reshape(-1, 3), self.matrix), np.array(edges, int).reshape(-1, 2))
        self.world = self.key = None

    @staticmethod
    def _world(points, matrix):
        m = np.array(matrix)
        return points @ m[:3, :3].T + m[:3, 3]

    def _collect(self):
        points, edges, offset = [self.own[0]], [self.own[1]], len(self.own[0])
        for name in self.objects:
            obj = bpy.data.objects.get(name)
            if obj is None:
                continue
            evaluated = obj.evaluated_get(self.depsgraph)
            mesh = evaluated.data
            co = np.empty(len(mesh.vertices) * 3, np.float32)
            mesh.vertices.foreach_get("co", co)
            ends = np.empty(len(mesh.edges) * 2, np.int32)
            mesh.edges.foreach_get("vertices", ends)
            points.append(self._world(co.reshape(-1, 3).astype(float), evaluated.matrix_world))
            edges.append(ends.reshape(-1, 2) + offset)
            offset += len(mesh.vertices)
        self.world, self.edges = np.vstack(points), np.vstack(edges)

    def _project(self, view_context):
        matrix = view_context.region_data.perspective_matrix
        key = (tuple(v for row in matrix for v in row), view_context.region.width, view_context.region.height)
        if self.world is None:
            self._collect()
        if key != self.key:
            m = np.array(matrix)
            clip = self.world @ m[:, :3].T + m[:, 3]
            self.front = clip[:, 3] > 1e-9
            w = np.where(self.front, clip[:, 3], 1.0)[:, None]
            self.screen = (clip[:, :2] / w * 0.5 + 0.5) * (key[1], key[2])
            self.w, self.key = w[:, 0], key

    def ray(self, origin, direction):
        """First surface along a ray, without the faces that move."""
        best = None
        if self.tree is not None:
            inverse = self.matrix.inverted_safe()
            hit = self.tree.ray_cast(inverse @ origin, inverse.to_3x3() @ direction)[0]
            if hit is not None:
                best = self.matrix @ hit
        start = origin
        for _ in range(32):
            found, place, _normal, _index, obj, _matrix = self.scene.ray_cast(self.depsgraph, start, direction)
            if not found:
                break
            if obj.name in self.objects:
                if best is None or (place - origin).length < (best - origin).length:
                    best = place
                break
            start = place + direction * max((place - origin).length * 1e-5, 1e-6)
        return best

    def _seen(self, view_context, point):
        if view.is_xray_active(view_context):
            return True
        spot = view.world_to_region_2d(view_context, point)
        if spot is None:
            return False
        origin, direction = view.region_ray(view_context, spot)
        hit = self.ray(origin, direction) if origin is not None else None
        far = (point - origin).length if origin is not None else 0.0
        return hit is None or (hit - origin).length > far * (1.0 - 1e-3)

    def _nearest(self, view_context, distances, place):
        radius = RADIUS * style.ui_scale()
        near = np.flatnonzero(distances < radius)
        for k in near[np.argsort(distances[near])][:12]:
            point = Vector(place(int(k)))
            if self._seen(view_context, point):
                return point
        return None

    def find(self, view_context, mouse, wanted):
        """(world point, kind) under the mouse, or None."""
        mouse2 = np.array((mouse[0], mouse[1]), float)
        if wanted & {'VERTEX', 'EDGE', 'EDGE_MIDPOINT'}:
            self._project(view_context)
        if 'VERTEX' in wanted and len(self.world):
            distances = np.where(self.front, np.linalg.norm(self.screen - mouse2, axis=1), np.inf)
            point = self._nearest(view_context, distances, lambda k: self.world[k])
            if point is not None:
                return point, 'VERTEX'
        if wanted & {'EDGE', 'EDGE_MIDPOINT'} and len(self.edges):
            i, j = self.edges[:, 0], self.edges[:, 1]
            both = self.front[i] & self.front[j]
            if 'EDGE_MIDPOINT' in wanted:
                middle = (self.world[i] + self.world[j]) * 0.5
                wi, wj = self.w[i, None], self.w[j, None]
                screen = (self.screen[i] * wi + self.screen[j] * wj) / (wi + wj)
                distances = np.where(both, np.linalg.norm(screen - mouse2, axis=1), np.inf)
                point = self._nearest(view_context, distances, lambda k: middle[k])
                if point is not None:
                    return point, 'EDGE_MIDPOINT'
            if 'EDGE' in wanted:
                a, line = self.screen[i], self.screen[j] - self.screen[i]
                t = np.clip(((mouse2 - a) * line).sum(axis=1) / np.maximum((line * line).sum(axis=1), 1e-12), 0.0, 1.0)
                distances = np.where(both, np.linalg.norm(a + line * t[:, None] - mouse2, axis=1), np.inf)
                true = t / self.w[j] / np.maximum(t / self.w[j] + (1.0 - t) / self.w[i], 1e-12)     # perspective
                point = self._nearest(view_context, distances,
                                      lambda k: self.world[i[k]] + (self.world[j[k]] - self.world[i[k]]) * true[k])
                if point is not None:
                    return point, 'EDGE'
        if wanted & {'FACE', 'FACE_NEAREST', 'FACE_PROJECT'}:
            origin, direction = view.region_ray(view_context, mouse)
            hit = self.ray(origin, direction) if origin is not None else None
            if hit is not None:
                return hit, 'FACE'
        return None
