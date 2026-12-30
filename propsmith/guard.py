"""Checks every script the AI writes before Blender runs it.

The rule is "only what modelling needs": a short list of modules, functions and parts of Blender. Anything else is refused,
and the AI is told why so it can write it another way. This is a strict filter, not a virtual machine: see SECURITY.md.
"""
import ast

MODULES = {"bpy", "bmesh", "math", "mathutils", "random"}
DATA = {"meshes", "objects", "materials", "curves", "collections"}
OPS = {"mesh", "object", "curve", "transform"}
CONTEXT = {"object", "active_object", "edit_object", "scene", "collection", "view_layer", "selected_objects", "selected_editable_objects",
           "evaluated_depsgraph_get", "mode"}
BPY = {"data": DATA, "context": CONTEXT, "ops": OPS}
BUILTINS = ("abs all any bool dict divmod enumerate filter float frozenset hasattr int isinstance iter len list map max min next "
            "pow print range repr reversed round set slice sorted str sum tuple zip ArithmeticError AssertionError AttributeError "
            "Exception IndexError KeyError RuntimeError StopIteration TypeError ValueError ZeroDivisionError True False None").split()
# never needed for modelling, and a way out to files, other programs or code that runs later
NAMES = {"open", "exec", "eval", "compile", "getattr", "setattr", "delattr", "globals", "locals", "vars", "dir", "input", "breakpoint",
         "help", "memoryview", "type", "object", "super", "classmethod", "staticmethod", "property", "exit", "quit"}
ATTRS = {"app", "utils", "types", "props", "path", "msgbus", "wm", "script", "text", "texts", "libraries", "library", "preferences",
         "window_manager", "blend_data", "driver_add", "drivers", "animation_data", "animation_data_create", "bl_rna", "rna_type",
         "filepath", "filepath_raw", "directory", "filename", "render", "node_groups", "images", "sounds", "movieclips", "cache_files",
         "fonts", "volumes", "load", "write", "save", "handlers", "timers", "path_resolve", "path_from_id", "user_map", "format_map"}
KEYWORDS = {"filepath", "directory", "filename", "files", "save_mode"}
PREFIX = ("load_", "import_", "export_", "volume_import", "bake", "script", "gi_", "cr_", "ag_", "f_", "tb_", "co_", "func_")


class Refused(Exception):
    pass


def check(code, name="script"):
    """Raise Refused if the script does something modelling doesn't need. Raises SyntaxError if it isn't valid Python."""
    compile(code, name, "exec")
    tree = ast.parse(code)
    parent = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}

    def no(node, why):
        raise Refused("line %d: %s" % (getattr(node, "lineno", 0), why))

    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name not in MODULES:
                    no(n, "import %s is not allowed. Use only %s" % (a.name, ", ".join(sorted(MODULES))))
                if a.name == "bpy" and a.asname:
                    no(n, "import bpy without renaming it")
        elif isinstance(n, ast.ImportFrom):
            if n.level or n.module not in MODULES - {"bpy", "bmesh"} or any(a.name.startswith("_") for a in n.names):
                no(n, "from %s import ... is not allowed" % n.module)
        elif isinstance(n, (ast.ClassDef, ast.Global, ast.Nonlocal, ast.AsyncFunctionDef, ast.Await)):
            no(n, "%s is not needed here" % type(n).__name__)
        elif isinstance(n, ast.Name):
            if n.id in NAMES or n.id.startswith("__"):
                if n.id != "__name__":
                    no(n, "%s is not allowed" % n.id)
            if n.id == "bpy":
                up = parent.get(n)
                if not isinstance(n.ctx, ast.Load) or not isinstance(up, ast.Attribute) or up.attr not in BPY:
                    no(n, "only bpy.data, bpy.context and bpy.ops are available")
                top = parent.get(up)
                if not isinstance(top, ast.Attribute) or top.attr not in BPY[up.attr]:
                    no(n, "from bpy.%s only %s are available" % (up.attr, ", ".join(sorted(BPY[up.attr]))))
        elif isinstance(n, ast.Attribute):
            if n.attr.startswith("_") or n.attr in ATTRS or n.attr.startswith(PREFIX):
                no(n, ".%s is not allowed" % n.attr)
        elif isinstance(n, ast.keyword) and (n.arg is None or n.arg in KEYWORDS):
            no(n.value, "%s is not allowed" % ("** in a call" if n.arg is None else n.arg + "="))
        elif isinstance(n, (ast.FunctionDef, ast.Lambda)):
            if getattr(n, "decorator_list", None):
                no(n, "decorators are not allowed")
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and "__" in n.value and n.value != "__main__":
            no(n, "double underscores are not allowed in text")


def builtins():
    """The few Python functions a script gets, plus an import that only knows the modelling modules."""
    import builtins as b

    def only(name, globals=None, locals=None, fromlist=(), level=0):
        if level or name not in MODULES:
            raise ImportError("%s is not available" % name)
        return b.__import__(name, globals, locals, fromlist, 0)
    return {**{k: getattr(b, k) for k in BUILTINS if hasattr(b, k)}, "__import__": only}
