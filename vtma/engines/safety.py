"""Static checks for AI-written code before it runs on your machine.

Attachments are untrusted: a PDF could contain text that tries to trick the
model into writing harmful code. So generated Manim code may only import a
small allow-list of modules, cannot touch dunder attributes, and cannot reach
files, processes or the network. This is defence in depth, together with a
timeout, a credential-free environment and the optional Docker sandbox.
"""

from __future__ import annotations

import ast
import re


class UnsafeCode(ValueError):
    pass


ALLOWED_IMPORTS = {
    "manim", "numpy", "math", "cmath", "random", "itertools", "functools", "operator", "colorsys", "dataclasses",
    "collections", "string", "fractions", "decimal", "statistics", "vtma_manim", "__future__", "enum",
}
BANNED_NAMES = {
    "open", "exec", "eval", "compile", "__import__", "globals", "locals", "vars", "getattr", "setattr", "delattr",
    "input", "breakpoint", "exit", "quit", "help", "memoryview", "__builtins__", "__loader__", "__spec__",
    "tempconfig", "SoundFile",
}
# manim re-exports these modules through `from manim import *`; they lead to os/sys/subprocess.
# They are fine as ordinary variable names, so they are only refused when the code never assigns them.
MODULE_NAMES = {
    "utils", "mobject", "renderer", "scene", "camera", "manager", "opengl", "core", "plugins", "typing",
    "data_structures", "constants", "animation", "os", "sys", "subprocess",
}
BANNED_ATTRS = {
    "os", "sys", "subprocess", "builtins", "importlib", "ctypes", "socket", "shutil", "pathlib", "Path", "glob",
    "pickle", "marshal", "system", "popen", "spawn", "fork", "execv", "execve", "environ", "getenv", "putenv",
    "load", "loads", "save", "savez", "savez_compressed", "savetxt", "loadtxt", "genfromtxt", "fromfile", "tofile",
    "fromregex", "DataSource", "memmap", "ctypeslib", "f2py", "testing", "distutils", "lib", "file_ops", "add_sound",
    "open", "write_text", "write_bytes", "read_text", "read_bytes", "unlink", "rmtree", "rmdir", "mkdir", "chmod",
    "f_globals", "f_locals", "f_back", "gi_frame", "gi_code", "co_code", "tb_frame", "func_globals", "mro",
    "renderer", "file_writer", "media_dir",
}
BANNED_KWARGS = {"file_name", "filename", "code_file", "media_dir"}


def check_python(code: str) -> None:
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise UnsafeCode(f"SyntaxError: {exc.msg} (line {exc.lineno})") from exc
    bound: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            bound.add(node.id)
        elif isinstance(node, ast.arg):
            bound.add(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)):
            bound.add(node.name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] not in ALLOWED_IMPORTS:
                    raise UnsafeCode(f"import of '{alias.name}' is not allowed (line {node.lineno})")
        elif isinstance(node, ast.ImportFrom):
            mod = (node.module or "").split(".")[0]
            if node.level or mod not in ALLOWED_IMPORTS:
                raise UnsafeCode(f"import from '{node.module}' is not allowed (line {node.lineno})")
        elif isinstance(node, ast.Name):
            if (node.id in BANNED_NAMES or (node.id in MODULE_NAMES and node.id not in bound)
                    or (node.id.startswith("__") and node.id not in ("__name__",))):
                raise UnsafeCode(f"use of '{node.id}' is not allowed (line {node.lineno})")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("__") \
                and node.name not in ("__init__",):
            # __reduce__, __getattr__ ... change how objects are copied, saved or looked up: none is needed to draw
            raise UnsafeCode(f"defining '{node.name}' is not allowed (line {node.lineno})")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") or node.attr in BANNED_ATTRS:
                raise UnsafeCode(f"attribute '.{node.attr}' is not allowed (line {node.lineno})")
        elif isinstance(node, ast.keyword):
            if node.arg in BANNED_KWARGS:
                raise UnsafeCode(f"keyword '{node.arg}=' is not allowed (line {node.value.lineno})")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "__" in node.value and ("{" in node.value or "." in node.value):
                raise UnsafeCode(f"string with '__' is not allowed (line {node.lineno})")
        elif isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                base = t
                while isinstance(base, (ast.Attribute, ast.Subscript)):
                    base = base.value
                if isinstance(base, ast.Name) and base.id == "config" and base is not t:
                    raise UnsafeCode(f"changing manim's config is not allowed (line {node.lineno})")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            pass
    # Must define the expected scene class.
    classes = [n.name for n in tree.body if isinstance(n, ast.ClassDef)]
    if "Segment" not in classes:
        raise UnsafeCode("the code must define `class Segment(LessonScene)` with a `lesson(self)` method")


JS_BANNED = [
    r"\bfetch\s*\(", r"XMLHttpRequest", r"WebSocket", r"EventSource", r"importScripts", r"sendBeacon",
    r"\bwindow\.open\b", r"document\.cookie", r"localStorage", r"sessionStorage", r"indexedDB", r"\bparent\.",
    r"\btop\.(location|postMessage|document)", r"\bopener\b", r"postMessage", r"\bimport\s*\(", r"\beval\s*\(",
    r"\bFunction\s*\(", r"setInterval", r"setTimeout", r"requestAnimationFrame", r"document\.write", r"\blocation\.",
    r"\bWorker\s*\(", r"\bnavigator\.", r"RTCPeerConnection", r"\.src\s*=",
]
_JS_RE = [re.compile(p) for p in JS_BANNED]


def check_js(code: str) -> None:
    """Cheap screen for canvas code. The real isolation is the sandboxed iframe with no network (CSP)."""
    for rx in _JS_RE:
        m = rx.search(code)
        if m:
            raise UnsafeCode(f"'{m.group(0)}' is not allowed in scene code; draw everything from draw(t)")
    if not re.search(r"function\s+draw\s*\(|\bdraw\s*=", code):
        raise UnsafeCode("the code must define function draw(t)")
