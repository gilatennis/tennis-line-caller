import importlib
import pathlib
import subprocess
import sys

import linecaller.paths as paths


def test_paths_point_at_repo():
    assert (paths.REPO_ROOT / "cameras.json") == paths.CAMERAS_JSON
    assert paths.CAMERAS_JSON.is_file()
    assert (paths.REPO_ROOT / "linecaller" / "paths.py").is_file()


def test_every_module_imports():
    root = paths.REPO_ROOT / "linecaller"
    for f in sorted(root.rglob("*.py")):
        if "scripts" in f.parts:
            continue
        mod = ".".join(f.relative_to(paths.REPO_ROOT).with_suffix("").parts)
        importlib.import_module(mod.removesuffix(".__init__"))


def test_no_processing_folder_left():
    assert not (paths.REPO_ROOT / "processing").exists()


def test_package_runs_from_another_directory(tmp_path):
    r = subprocess.run(
        [sys.executable, "-c", "import linecaller.core.rig as r; print(r._DEFAULT_PATH)"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == str(paths.CAMERAS_JSON)


SCRIPTS = ["process-take", "replay-take", "calibrate-court", "review-calls", "run-eval"]


def test_console_scripts_installed():
    import shutil

    bindir = str(pathlib.Path(sys.executable).parent)
    for name in SCRIPTS:
        exe = shutil.which(name, path=bindir)
        assert exe, f"{name} not installed in {bindir}"
        r = subprocess.run([exe, "--help"], capture_output=True, text=True)
        assert r.returncode == 0, f"{name}: {r.stderr}"
