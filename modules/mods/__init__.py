"""DNMT modifiers: attribute bevels on many objects, 3D print offset.

Part of DNMTools (merged from the separate DNMT Modifiers add-on). Needs only
the shared ``dnmt_draw`` package next to it (imported as ``..dnmt_draw``);
the N-panel tab follows the DNMTools panel category.
Bevel logic is based on the ND add-on by HugeMenace (GPL-3).
"""

from . import props, print_offset, bevel_modal, bevel_ops, bevel_view, stack_edit, panels

MODULES = (props, print_offset, bevel_modal, bevel_ops, bevel_view, stack_edit, panels)


def register():
    for module in MODULES:
        module.register()


def unregister():
    for module in reversed(MODULES):
        module.unregister()
