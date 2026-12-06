"""Bridge to the last30days engine modules this tool reuses.

The game-research skill is an additive layer: it does not modify the engine, it
imports three of its modules (the hardened HTTP transport, the config-file
parser and the private-file helpers) from the sibling ``last30days`` skill.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

# skills/game-research/scripts/game_research/engine.py -> skills/last30days/scripts
ENGINE_SCRIPTS = Path(__file__).resolve().parents[3] / "last30days" / "scripts"


class EngineUnavailable(RuntimeError):
    """The sibling last30days engine could not be imported."""


def engine_module(name: str):
    """Import ``lib.<name>`` from the last30days engine scripts directory."""
    root = str(ENGINE_SCRIPTS)
    if root not in sys.path:
        sys.path.insert(0, root)
    try:
        return importlib.import_module(f"lib.{name}")
    except ImportError as exc:  # pragma: no cover - depends on the install layout
        raise EngineUnavailable(
            f"找不到 last30days 引擎模块 lib.{name}（预期位置：{root}）。"
            "请把 game-research 与 last30days 两个 Skill 安装在同一目录下。"
        ) from exc
