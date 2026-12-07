"""Settings and credential resolution.

Every knob is read from the process environment first, then from an optional
owner-only keys file. There is deliberately no setting that can enable a source
the platform registry does not approve (see ``sources``).

Environment variables
---------------------
``GAME_RESEARCH_DB_PATH``
    SQLite evidence database location.
``GAME_RESEARCH_KEYS_FILE``
    A ``KEY=VALUE`` file holding secrets (default ``~/.config/game-research/keys.env``).
    It must be readable by the owner only (mode 0600 on POSIX).
``GAME_RESEARCH_YOUTUBE_API_KEY``
    Google API key for the YouTube Data API v3. Never logged, never stored in the database.
``GAME_RESEARCH_ENABLE_KEYLOL``
    ``1`` opts in to the anonymous 其乐 source.
``GAME_RESEARCH_ENABLE_REDDIT_ARCHIVE``
    ``1`` opts in to reading Reddit discussions through the Arctic Shift
    public archive (a third-party volunteer project; Reddit deems research
    use of unauthorized third-party tools a policy violation — documented
    in PHASE1_AUDIT.md §17.11 and accepted by the user's decision).
``GAME_RESEARCH_YOUTUBE_SEARCH_BUDGET``
    Daily ``search.list`` budget; defaults to 80 of the 100-call default quota.
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

TOOL_NAME = "game-research"
TOOL_VERSION = "0.1.0"

# Honest identification: every request the tool sends uses this exact string.
USER_AGENT = f"{TOOL_NAME}/{TOOL_VERSION} (player research; anonymous; no cookies)"

ENV_DB_PATH = "GAME_RESEARCH_DB_PATH"
ENV_KEYS_FILE = "GAME_RESEARCH_KEYS_FILE"
ENV_YOUTUBE_KEY = "GAME_RESEARCH_YOUTUBE_API_KEY"
ENV_ENABLE_KEYLOL = "GAME_RESEARCH_ENABLE_KEYLOL"
ENV_ENABLE_REDDIT_ARCHIVE = "GAME_RESEARCH_ENABLE_REDDIT_ARCHIVE"
ENV_YOUTUBE_SEARCH_BUDGET = "GAME_RESEARCH_YOUTUBE_SEARCH_BUDGET"

# YouTube's default quota is 100 search.list calls per day; keep a margin.
DEFAULT_YOUTUBE_SEARCH_BUDGET = 80

SUPPORTED_LANGUAGES = ("en", "zh-CN", "zh-TW")


def _config_home(environ: dict[str, str]) -> Path:
    xdg = environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "game-research"


def _data_home(environ: dict[str, str]) -> Path:
    xdg = environ.get("XDG_DATA_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "share"
    return base / "game-research"


def default_db_path(environ: dict[str, str] | None = None) -> Path:
    return _data_home(dict(os.environ if environ is None else environ)) / "evidence.db"


def default_keys_file(environ: dict[str, str] | None = None) -> Path:
    return _config_home(dict(os.environ if environ is None else environ)) / "keys.env"


def read_keys_file(path: Path) -> dict[str, str]:
    """Parse an owner-only ``KEY=VALUE`` file with the engine's ``.env`` parser."""
    if os.name == "posix":
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode & 0o077:
            raise PermissionError(
                f"密钥文件 {path} 对其他用户可读（mode {oct(mode)}），请先执行 chmod 600。"
            )
    from .engine import engine_module

    return engine_module("env").load_env_file(path, allow_symlink=False, raise_read_errors=True)


@dataclass(frozen=True)
class Settings:
    db_path: Path
    youtube_api_key: str = ""
    keylol_enabled: bool = False
    reddit_archive_enabled: bool = False
    youtube_search_budget: int = DEFAULT_YOUTUBE_SEARCH_BUDGET
    keys_source: str = "none"  # none | env | file

    @property
    def secrets(self) -> tuple[str, ...]:
        return tuple(secret for secret in (self.youtube_api_key,) if secret)


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def load_settings(environ: dict[str, str] | None = None) -> Settings:
    """Resolve settings from ``environ`` (defaults to ``os.environ``)."""
    env = dict(os.environ if environ is None else environ)
    file_keys: dict[str, str] = {}
    key_source = "none"

    api_key = (env.get(ENV_YOUTUBE_KEY) or "").strip()
    if api_key:
        key_source = "env"
    else:
        keys_path = Path(env.get(ENV_KEYS_FILE) or default_keys_file(env)).expanduser()
        if keys_path.is_file():
            file_keys = read_keys_file(keys_path)
            api_key = (file_keys.get(ENV_YOUTUBE_KEY) or "").strip()
            key_source = "file" if api_key else "none"

    budget_raw = env.get(ENV_YOUTUBE_SEARCH_BUDGET, "").strip()
    try:
        budget = int(budget_raw) if budget_raw else DEFAULT_YOUTUBE_SEARCH_BUDGET
    except ValueError:
        budget = DEFAULT_YOUTUBE_SEARCH_BUDGET
    # The platform's default quota is 100 search calls a day; never budget more.
    budget = max(0, min(budget, 100))

    keylol = _truthy(env.get(ENV_ENABLE_KEYLOL)) or _truthy(file_keys.get(ENV_ENABLE_KEYLOL))
    reddit_archive = (_truthy(env.get(ENV_ENABLE_REDDIT_ARCHIVE))
                      or _truthy(file_keys.get(ENV_ENABLE_REDDIT_ARCHIVE)))
    db_raw = env.get(ENV_DB_PATH, "").strip()
    return Settings(
        db_path=Path(db_raw).expanduser() if db_raw else default_db_path(env),
        youtube_api_key=api_key,
        keylol_enabled=keylol,
        reddit_archive_enabled=reddit_archive,
        youtube_search_budget=budget,
        keys_source=key_source,
    )


def redact(text: str, secrets: tuple[str, ...] = ()) -> str:
    """Remove every secret from ``text`` so it can be printed or logged."""
    out = str(text)
    for secret in secrets:
        if secret:
            out = out.replace(secret, "***")
    return out
