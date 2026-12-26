"""Headless checks of Update Add-on: git pull through a link to a clone, reload with the new code.

    blender -b --factory-startup --python tests/update_smoke.py
"""

import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import types

import addon_utils
import bpy

ROOT = pathlib.Path(__file__).resolve().parent.parent
FAILS = []


def check(cond, label):
    print(("ok   " if cond else "FAIL ") + label, flush=True)
    if not cond:
        FAILS.append(label)


def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=test", "-c", "user.email=test@example.com",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


def set_version(folder, text):
    file = folder / "__init__.py"
    lines = file.read_text(encoding="utf-8").splitlines(keepends=True)
    file.write_text("".join(f'    "version": {text},\n' if '"version"' in line else line for line in lines), encoding="utf-8")


tmp = pathlib.Path(tempfile.mkdtemp())
source, clone, addons = tmp / "source", tmp / "clone", tmp / "addons"
source.mkdir()
addons.mkdir()
for item in ("core", "libs", "modules", "parts", "ui", "assets", "__init__.py", ".gitignore"):
    if (ROOT / item).is_dir():
        shutil.copytree(ROOT / item, source / item, ignore=shutil.ignore_patterns("__pycache__"))
    else:
        shutil.copy(ROOT / item, source / item)
set_version(source, "(1, 0, 0)")
git(source, "init", "-b", "dev")
git(source, "add", "-A")
git(source, "commit", "-m", "one")
subprocess.run(["git", "clone", str(source), str(clone)], check=True, capture_output=True)
os.symlink(clone, addons / "DNMTools", target_is_directory=True)
sys.path.insert(0, str(addons))


def updater():
    return sys.modules["DNMTools.core.updater"]


def prefs():
    return bpy.context.preferences.addons["DNMTools"].preferences


check(addon_utils.enable("DNMTools", default_set=True) is not None, "enabled through a link")
prefs().panel_category = "Mine"
check(updater().ROOT == clone.resolve(), "the folder behind the link")
check(updater().pull() == (True, "No new commits"), "nothing new")

time.sleep(1.1)                       # compiled files are told apart by whole seconds
set_version(source, "(1, 0, 1)")
nodes = source / "modules" / "utilities" / "nodes.py"
nodes.write_text(nodes.read_text(encoding="utf-8").replace('bl_label = "Update DNMT Nodes"', 'bl_label = "Fresh"'), encoding="utf-8")
git(source, "commit", "-am", "two")
check(bpy.ops.wm.dnmt_update_addon() == {'FINISHED'}, "the operator runs")
check((clone / "__init__.py").read_text(encoding="utf-8").count("(1, 0, 1)") == 1, "the new commit is pulled")
result = updater().reload_addon()
check(result == (True, "DNMTools 1.0.0 -> 1.0.1"), f"reloaded: {result}")
check(bpy.types.OBJECT_OT_dnmt_update_nodes.bl_label == "Fresh", "modules inside are new too")
check(prefs().panel_category == "Mine" and bpy.types.VIEW3D_PT_Develop.bl_category == "Mine", "preferences are kept")
check(updater().reload_addon() == (True, "DNMTools 1.0.1 reloaded"), "a second reload")


class Layout:
    """Collects the operators a panel draws."""
    def __init__(self, ids):
        self.ids = ids

    def operator(self, idname, **_kw):
        self.ids.append(idname)
        return types.SimpleNamespace()

    def label(self, **_kw):
        pass

    def __getattr__(self, _name):
        return lambda *_a, **_k: self


def drawn(panel):
    ids = []
    panel.draw(types.SimpleNamespace(layout=Layout(ids)), bpy.context)
    return ids


panels = sys.modules["DNMTools.ui.panels"]
develop, plain = drawn(panels.VIEW3D_PT_Develop), drawn(panels.VIEW3D_PT_Nodes)
check({"object.dnmt_update_nodes", "wm.dnmt_update_addon"} <= set(develop) and "object.dnmt_update_nodes" not in plain,
      "both updates are in Develop, not in Nodes")

set_version(source, "(1, 0, 2)")
git(source, "commit", "-am", "three")
set_version(clone, "(9, 9, 9)")
ok, message = updater().pull()
check(not ok and "(9, 9, 9)" in (clone / "__init__.py").read_text(encoding="utf-8"), f"local edits are not overwritten: {message}")
(clone / ".git").rename(clone / "no_git")
check(updater().pull() == (False, "Not a git folder, files not updated"), "a zip install")
addon_utils.disable("DNMTools", default_set=True)
check(not hasattr(bpy.types, "WM_OT_dnmt_update_addon"), "unregister")

shutil.rmtree(tmp, ignore_errors=True)
print(f"\n{len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
