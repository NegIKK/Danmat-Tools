"""View: Focus (step-by-step isolation) and the frame drawn while it is active."""


def register():
    from . import focus_frame, operators
    focus_frame.register()
    operators.register()


def unregister():
    from . import focus_frame, operators
    operators.unregister()
    focus_frame.unregister()
