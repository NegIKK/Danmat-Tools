"""User interface: N-panel (panels) and the pie menu (pie)."""


def register():
    from . import panels, pie
    pie.register()
    panels.register()


def unregister():
    from . import panels, pie
    panels.unregister()
    pie.unregister()
