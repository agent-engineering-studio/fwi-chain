"""What the package promises about itself: limen-common only, no sister library, no clock."""

from __future__ import annotations

import ast
import tomllib
from importlib import metadata
from pathlib import Path

import fwi_chain

SRC = Path(fwi_chain.__file__).parent
ROOT = Path(__file__).parent.parent

#: Sister libraries, Limen and limen-core. limen-core pins all of them: if one
#: imported another, it would get a circular dependency and pins in conflict.
FORBIDDEN = {
    "copernicus_ems",
    "dpc_radar",
    "effis_client",
    "egms_client",
    "glofas_ewds",
    "ispra_idrogeo",
    "limen",
    "limen_core",
    "rainfall_thresholds",
}
#: The standard library modules the package may use. Anything else is a dependency.
ALLOWED = {
    "__future__",
    "collections",
    "dataclasses",
    "datetime",
    "importlib",
    "itertools",
    "math",
    "re",
    "typing",
    "fwi_chain",
    # The shared building blocks of the Limen libraries, with no dependency of
    # their own: the one dependency, and not a sister library (it imports none).
    "limen_common",
}


def imports() -> list[tuple[str, str]]:
    found = []
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            found += [(path.name, n.split(".")[0]) for n in names]
    return found


def test_version_is_exposed() -> None:
    assert fwi_chain.__version__


def test_the_project_declares_only_limen_common() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["dependencies"] == ["limen-common>=0.1.1,<0.2"]
    assert "optional-dependencies" not in project and "scripts" not in project


def test_limen_common_brings_no_dependency_of_its_own() -> None:
    """Without extras, limen-common requires nothing: no third-party package arrives."""
    requires = metadata.requires("limen-common") or []
    assert [r for r in requires if "extra ==" not in r] == []


def test_the_package_imports_no_sister_library() -> None:
    assert [f"{file}: {name}" for file, name in imports() if name in FORBIDDEN] == []


def test_the_package_imports_only_the_standard_library() -> None:
    outside = {(file, name) for file, name in imports() if name not in ALLOWED}
    assert outside == set()


def test_nothing_reads_a_clock_or_a_file() -> None:
    """No ``today()``, ``now()`` or ``open()``: the day is always an argument."""
    found = []
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if name in {"today", "now", "utcnow", "open", "read_text", "write_text"}:
                    found.append(f"{path.name}:{node.lineno} {name}()")
    assert found == []
