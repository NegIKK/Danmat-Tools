"""Update Add-on (the Develop panel): git pull in the add-on's own folder, then a reload without
restarting Blender. Works through a symlink / junction to a git clone. When git brought the files
some other way (GitHub Desktop, a zip) the pull has nothing to do and the reload picks them up."""

import glob
import importlib
import os
import pathlib
import shutil
import subprocess
import sys

import bpy

from . import ADDON_ID

ROOT = pathlib.Path(__file__).resolve().parent.parent      # the real folder behind a link
TIMEOUT = 120                                              # seconds; a sign-in window may be open


def find_git():
    """git from PATH, or the one inside GitHub Desktop (Windows); None without any."""
    found = shutil.which("git")
    if found or os.name != 'nt':
        return found
    inside = os.path.join(os.environ.get("LOCALAPPDATA", ""), "GitHubDesktop", "app-*", "resources", "app", "git", "cmd", "git.exe")
    return max(glob.glob(inside), key=os.path.getmtime, default=None)


def _git(git, root, *args):
    done = subprocess.run(
        [git, "-C", str(root), *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=TIMEOUT, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode:
        lines = [line.strip() for line in done.stderr.splitlines() if line.strip() and not line.startswith("hint:")]
        raise RuntimeError(" ".join(lines[:3]) or f"git {args[0]} failed")
    return done.stdout.strip()


def pull(root=ROOT):
    """(went well, message). Only fast-forward: local commits and edits are never touched."""
    if not (pathlib.Path(root) / ".git").exists():
        return False, "Not a git folder, files not updated"
    git = find_git()
    if git is None:
        return False, "git not found, files not updated"
    try:
        before = _git(git, root, "rev-parse", "HEAD")
        _git(git, root, "pull", "--ff-only")
        count = _git(git, root, "rev-list", "--count", f"{before}..HEAD")
    except subprocess.TimeoutExpired:
        return False, "git pull: no answer, files not updated"
    except (OSError, RuntimeError) as error:
        return False, f"git pull: {error}"
    return True, f"{count} new commit(s)" if count != "0" else "No new commits"


def _version(module):
    return ".".join(str(n) for n in getattr(module, "bl_info", {}).get("version", ()))


def current_version():
    return _version(sys.modules.get(ADDON_ID))


def reload_addon():
    """Turn the add-on off and on with the code from the disk; its preferences stay.
    Returns (went well, message)."""
    import addon_utils

    before = current_version()
    persistent = getattr(sys.modules.get(ADDON_ID), "__addon_persistent__", True)
    errors = []
    addon_utils.disable(ADDON_ID)                          # default_set off: the preferences are kept
    for name in [n for n in sys.modules if n == ADDON_ID or n.startswith(ADDON_ID + ".")]:
        del sys.modules[name]
    importlib.invalidate_caches()                          # files that came with the pull

    def failed(error):
        import traceback
        traceback.print_exception(error)
        errors.append(f"{type(error).__name__}: {error}")

    module = addon_utils.enable(ADDON_ID, persistent=persistent, handle_error=failed)
    addon_utils.modules_refresh()                          # the version shown in Preferences
    if module is None:
        return False, "Add-on not loaded: " + (errors[0] if errors else "see the console")
    after = _version(module)
    return True, f"DNMTools {before} -> {after}" if after != before else f"DNMTools {after} reloaded"


def _popup(lines, ok):
    windows = bpy.context.window_manager.windows
    if bpy.app.background or not windows:
        return

    def draw(menu, _context):
        for line in lines:
            menu.layout.label(text=line)

    with bpy.context.temp_override(window=windows[0]):
        bpy.context.window_manager.popup_menu(draw, title="Update Add-on", icon='CHECKMARK' if ok else 'ERROR')


def _tool_running(context):
    """One of our modal tools is active: its class must not go away under it."""
    for window in context.window_manager.windows:
        for operator in window.modal_operators:
            cls = getattr(bpy.types, operator.bl_idname, None)
            if getattr(cls, "__module__", "").startswith(ADDON_ID + "."):
                return True
    return False


class WM_OT_dnmt_update_addon(bpy.types.Operator):
    bl_idname = "wm.dnmt_update_addon"
    bl_label = "Update Add-on"
    bl_description = ("Get the new version from git (git pull in the add-on's folder) and reload the add-on "
                      "without restarting Blender. Preferences are kept")

    def execute(self, context):
        if _tool_running(context):
            self.report({'WARNING'}, "Finish the running DNMT tool first")
            return {'CANCELLED'}
        if context.window is not None:
            context.window.cursor_set('WAIT')
        try:
            pulled, message = pull()
        finally:
            if context.window is not None:
                context.window.cursor_set('DEFAULT')
        self.report({'INFO'} if pulled else {'WARNING'}, message)

        def later():                                       # not from inside: this class is unregistered too
            loaded, result = reload_addon()
            _popup([message, result], pulled and loaded)

        bpy.app.timers.register(later, first_interval=0.1)
        return {'FINISHED'}


def register():
    bpy.utils.register_class(WM_OT_dnmt_update_addon)


def unregister():
    bpy.utils.unregister_class(WM_OT_dnmt_update_addon)
