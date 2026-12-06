"""Viewport maths: projection, pixel sizing, view basis and x-ray state."""

import bpy
from bpy_extras import view3d_utils
from mathutils import Vector


def region_data(context):
    return getattr(context, "region_data", None)


def world_to_region_2d(context, co, clamp_behind=True):
    """Project a world-space point to region (README: region) pixels.

    Returns None when the point is behind a perspective camera.
    """
    try:
        region = context.region
        rv3d = context.region_data
        if region is None or rv3d is None:
            return None
        if region.width <= 0 or region.height <= 0:
            return None

        co = Vector(co)
        if rv3d.view_perspective != "ORTHO" and clamp_behind:
            try:
                camera = rv3d.view_matrix.inverted().translation
                forward = rv3d.view_rotation @ Vector((0.0, 0.0, -1.0))
                if (co - camera).dot(forward) <= 1e-6:
                    return None
            except Exception:
                pass

        point = view3d_utils.location_3d_to_region_2d(region, rv3d, co)
        if point is None:
            return None
        return Vector(point)
    except Exception:
        return None


def pixel_to_world(context, world_pos, pixels):
    """World-space size of ``pixels`` screen pixels at the given position.

    Uses the region's projection matrix, so it is exact in ortho, perspective
    and camera view (lens, zoom and sensor fit included).
    """
    try:
        region = context.region
        rv3d = context.region_data
        if region is None or rv3d is None or region.height <= 0:
            return 0.05

        pixels = max(0.0, float(pixels))
        scale_y = abs(float(rv3d.window_matrix[1][1]))
        if scale_y < 1e-12:
            return 0.05
        # Visible height of the view in world units at unit depth (perspective)
        # or in total (ortho); one pixel is that divided by the region height.
        height = 2.0 / scale_y
        if rv3d.is_perspective:
            view_co = rv3d.view_matrix @ Vector(world_pos)
            height *= max(1e-6, -view_co.z)
        return max(1e-9, height / float(region.height) * pixels)
    except Exception:
        return 0.05


def region_to_world_at_depth(context, coord, depth_location):
    """World point under a region pixel, at the depth of ``depth_location``."""
    try:
        point = view3d_utils.region_2d_to_location_3d(
            context.region, context.region_data, (float(coord[0]), float(coord[1])), Vector(depth_location)
        )
        return Vector(point)
    except Exception:
        return Vector(depth_location)


def view_direction(context, world_pos=None):
    """Unit vector the viewer looks along at ``world_pos`` (into the screen)."""
    try:
        rv3d = context.region_data
        forward = (rv3d.view_rotation @ Vector((0.0, 0.0, -1.0))).normalized()
        if world_pos is None or not rv3d.is_perspective:
            return forward
        camera = rv3d.view_matrix.inverted().translation
        direction = Vector(world_pos) - camera
        if direction.length < 1e-9:
            return forward
        return direction.normalized()
    except Exception:
        return Vector((0.0, 0.0, -1.0))


def is_xray_active(context):
    """True when the viewport draws geometry through other geometry."""
    try:
        space = context.space_data
        if space is None or space.type != "VIEW_3D":
            return False
        shading = space.shading
        if getattr(shading, "type", "") == "WIREFRAME":
            return True
        return bool(getattr(shading, "show_xray", False))
    except Exception:
        return False


def view_axes(context):
    """Return the (right, up) world-space unit vectors of the view plane."""
    try:
        matrix = context.region_data.view_matrix
        right = (matrix.to_3x3().inverted() @ Vector((1.0, 0.0, 0.0))).normalized()
        up = (matrix.to_3x3().inverted() @ Vector((0.0, 1.0, 0.0))).normalized()
        return right, up
    except Exception:
        return Vector((1.0, 0.0, 0.0)), Vector((0.0, 1.0, 0.0))


def billboard_basis(context, normal_hint=None):
    """Screen aligned basis: (right, up, normal) in world space."""
    right, up = view_axes(context)
    try:
        normal = context.region_data.view_rotation @ Vector((0.0, 0.0, -1.0))
    except Exception:
        normal = Vector((0.0, 0.0, 1.0))
    return right.normalized(), up.normalized(), normal.normalized()


def region_ray(context, coord):
    """World-space (origin, direction) of a region-space point."""
    try:
        region = context.region
        rv3d = context.region_data
        coord = (float(coord[0]), float(coord[1]))
        origin = Vector(view3d_utils.region_2d_to_origin_3d(region, rv3d, coord))
        direction = Vector(view3d_utils.region_2d_to_vector_3d(region, rv3d, coord))
        if direction.length < 1e-9:
            return None, None
        direction.normalize()
        return origin, direction
    except Exception:
        return None, None


def region_is_3d(context):
    try:
        return context.region is not None and context.region.type == "WINDOW" and context.space_data.type == "VIEW_3D"
    except Exception:
        return False


def ui_scale():
    try:
        return float(bpy.context.preferences.system.ui_scale)
    except Exception:
        return 1.0


def tag_redraw():
    """Mark every 3D viewport for redraw."""
    try:
        windows = bpy.context.window_manager.windows
    except Exception:
        return
    for window in windows:
        try:
            areas = window.screen.areas
        except Exception:
            continue
        for area in areas:
            if area.type == "VIEW_3D":
                try:
                    area.tag_redraw()
                except Exception:
                    pass
