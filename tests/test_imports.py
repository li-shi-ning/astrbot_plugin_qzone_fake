"""两个导入分支必须导出同一批符号。

`main.py` 有 `try: from .core...` / `except ImportError: from core...`
两条导入路径，很容易改一边漏一边。这里直接比对 AST。
"""

from __future__ import annotations

import ast
from pathlib import Path

MAIN = Path(__file__).resolve().parents[1] / "main.py"


def _qzone_data_imports() -> list[set[str]]:
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    blocks: list[set[str]] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.endswith("qzone_data")
        ):
            blocks.append({alias.name for alias in node.names})
    return blocks


def test_both_import_branches_match():
    blocks = _qzone_data_imports()
    assert len(blocks) == 2, f"应为 2 个导入块，实际 {len(blocks)}"
    first, second = blocks
    assert first == second, (
        f"导入不一致！仅第一块: {sorted(first - second)}，"
        f"仅第二块: {sorted(second - first)}"
    )


def test_comment_avatar_helpers_exported():
    blocks = _qzone_data_imports()
    assert blocks, "未找到 qzone_data 导入块"
    first = blocks[0]
    assert "fill_comment_avatars" in first
    assert "resolve_appid" in first
