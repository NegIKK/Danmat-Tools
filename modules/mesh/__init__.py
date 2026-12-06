"""Edit-mesh tools: Align, Symmetrize, Custom Bridge, Smart Edge."""


def register():
    from . import operators
    operators.register()


def unregister():
    from . import operators
    operators.unregister()
