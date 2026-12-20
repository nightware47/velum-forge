"""Shared source-inspection helpers for Velum Forge modular vflib sub-packages.

Scans BOTH the thin public facade `engine/blender/vflib/<stem>.py` AND its internal
sub-package `engine/blender/vflib/_<stem>/*.py` (when present) so static-AST / source
contract tests remain 100% accurate across modularized engine modules.
"""
from __future__ import annotations

import ast
from pathlib import Path


def vflib_source_files(repo_root: Path, stem: str) -> list[Path]:
    """Return ordered list of source files belonging to `vflib.<stem>`."""
    vflib_dir = Path(repo_root) / "engine" / "blender" / "vflib"
    out: list[Path] = []
    facade = vflib_dir / f"{stem}.py"
    if facade.is_file():
        out.append(facade)
    sub_dir = vflib_dir / f"_{stem}"
    if sub_dir.is_dir():
        out.extend(sorted(p for p in sub_dir.glob("*.py") if p.is_file()))
    return out


def read_vflib_source(repo_root: Path, stem: str) -> str:
    """Return concatenated UTF-8 source text of `vflib.<stem>` facade + `_<stem>/*.py`."""
    parts = [p.read_text(encoding="utf-8") for p in vflib_source_files(repo_root, stem)]
    return "\n\n".join(parts)


def parse_vflib_func_args(repo_root: Path, stem: str) -> dict[str, set[str]]:
    """Return `{func_name: set_of_arg_names}` across `vflib.<stem>` facade + `_<stem>/*.py`."""
    out: dict[str, set[str]] = {}
    for p in vflib_source_files(repo_root, stem):
        tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                args = {a.arg for a in node.args.args}
                args.update(a.arg for a in node.args.kwonlyargs)
                if node.args.vararg:
                    args.add(node.args.vararg.arg)
                if node.args.kwarg:
                    args.add(node.args.kwarg.arg)
                out[node.name] = args
    return out


def parse_vflib_func_nodes(repo_root: Path, stem: str) -> dict[str, tuple[str, ast.FunctionDef]]:
    """Return `{func_name: (file_source_text, ast.FunctionDef)}` across `vflib.<stem>`."""
    out: dict[str, tuple[str, ast.FunctionDef]] = {}
    for p in vflib_source_files(repo_root, stem):
        src = p.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(p))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                out[node.name] = (src, node)
    return out


def get_vflib_func_source(repo_root: Path, stem: str, func_name: str) -> str:
    """Return exact source segment of top-level function `func_name` in `vflib.<stem>`."""
    nodes = parse_vflib_func_nodes(repo_root, stem)
    if func_name not in nodes:
        raise KeyError(f"Function {func_name!r} not found in vflib.{stem}")
    src, node = nodes[func_name]
    return ast.get_source_segment(src, node) or ""
