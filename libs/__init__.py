"""Shared code without operators or registration.

- dnmt_draw/  drawing package shared with DaSerbia (copy: tools/sync_dnmt_draw.py, edit only there)
- hud/        screen HUD: text overlay, icons / fonts, axis flick picker
- main_tools  utilities lookup, naming, collections, focus, alignment helpers
- mesh_tools  orientation / axis / alignment math for the mesh operators
- bridge      custom bridge geometry
"""


def release_gpu():
    """Drop every GPU object kept in a module (add-on disabled). A shader or texture still held when a
    script ends Blender with sys.exit crashes it (segfault in Py_Exit); a normal quit was fine."""
    from .dnmt_draw import patterns
    from .hud import hud_assets, screen_overlay

    patterns.release()
    hud_assets.release()
    screen_overlay._SHADER.clear()
