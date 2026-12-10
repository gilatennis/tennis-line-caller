"""The package's layering, checked from the source.

tools and the app sit on top; calls, detect and live use core; core uses nothing above it.
"""

import ast

from linecaller.paths import REPO_ROOT

PKG = REPO_ROOT / "linecaller"


def _modules():
    """{dotted module name: path} for every module in the package (not the detector experiments)."""
    out = {}
    for f in sorted(PKG.rglob("*.py")):
        if "scripts" in f.parts:
            continue
        out[".".join(f.relative_to(REPO_ROOT).with_suffix("").parts).removesuffix(".__init__")] = f
    return out


def _imports(path):
    """Every module name the file imports, absolute."""
    names = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{a.name}" for a in node.names)
    return names


def _offenders(layer, banned):
    bad = []
    for mod, f in _modules().items():
        if mod.startswith(layer + ".") or mod == layer:
            hits = sorted(n for n in _imports(f) if any(n == b or n.startswith(b + ".") for b in banned))
            bad += [f"{mod} imports {h}" for h in hits]
    return bad


def test_no_sys_path_edits():
    roots = [PKG, REPO_ROOT / "tests", REPO_ROOT / "eval", REPO_ROOT / "app/server/lineapp"]
    bad = []
    for root in roots:
        for f in root.rglob("*.py"):
            for node in ast.walk(ast.parse(f.read_text())):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("insert", "append")
                    and ast.unparse(node.func.value) == "sys.path"
                ):
                    bad.append(f"{f.relative_to(REPO_ROOT)}:{node.lineno}")
    assert bad == []


def test_core_imports_only_core():
    assert (
        _offenders(
            "linecaller.core",
            ["linecaller.detect", "linecaller.calls", "linecaller.live", "linecaller.tools", "linecaller.testing"],
        )
        == []
    )


def test_calls_and_detect_do_not_import_live_or_tools():
    banned = ["linecaller.live", "linecaller.tools", "linecaller.testing"]
    assert _offenders("linecaller.calls", banned) + _offenders("linecaller.detect", banned) == []


def test_nothing_imports_the_app():
    assert _offenders("linecaller", ["lineapp"]) == []


def test_repo_paths_only_in_paths_module():
    bad = [
        str(f.relative_to(REPO_ROOT))
        for f in _modules().values()
        if f.name != "paths.py" and ("parents[" in f.read_text() or '"/home/' in f.read_text())
    ]
    assert bad == []
