"""Paths and environment for a Cloudera AI project."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "WEAVEFLOW_"
LEGACY_PREFIX = "INTELLIGENTFLOW_"


def env(name: str, default: str = "") -> str:
    """`WEAVEFLOW_<name>`, else the variable's name from before the rename, `INTELLIGENTFLOW_<name>`."""
    value = os.environ.get(PREFIX + name)
    if value is None:
        value = os.environ.get(LEGACY_PREFIX + name, default)
    return value.strip()


def env_int(name: str, default: int, low: int = 0, high: int = 1_000_000) -> int:
    try:
        return max(low, min(int(env(name, str(default))), high))
    except ValueError:
        return default


def env_flag(name: str, default: bool = False) -> bool:
    value = env(name, "on" if default else "off").lower()
    return value not in ("off", "0", "false", "no", "")


_made: set[Path] = set()


def data_dir() -> Path:
    """Directory for the SQLite databases and saved settings."""
    raw = env("DATA_DIR", "data") or "data"
    path = Path(raw)
    if not path.is_absolute():
        path = ROOT / path
    if path not in _made:
        path.mkdir(parents=True, exist_ok=True)
        _made.add(path)
    return path


def mcp_allowed_hosts() -> list[str]:
    return [item.strip() for item in env("MCP_ALLOWED_HOSTS").split(",") if item.strip()]


def reconcile_seconds() -> int:
    """Seconds between health and drift checks of every service and link. 0 turns the loop off."""
    return env_int("RECONCILE_SECONDS", 300, 0, 86_400)


def request_timeout() -> float:
    """Seconds to wait for another service's REST API or MCP endpoint."""
    return float(env_int("REQUEST_TIMEOUT", 20, 2, 600))


def token_days() -> int:
    """Lifetime of the tokens WeaveFlow mints on one service for another to use."""
    return env_int("LINK_TOKEN_DAYS", 90, 1, 365)


def cai_settings() -> dict:
    """Cloudera AI workspace details for discovering sibling applications.

    CDSW_API_URL, CDSW_DOMAIN and CDSW_PROJECT_ID are set by the platform. An API v2 key
    is needed to list applications; without one, discovery is manual.
    """
    api_url = os.environ.get("CDSW_API_URL", "").strip().rstrip("/")
    domain = os.environ.get("CDSW_DOMAIN", "").strip()
    return {
        "api_url": api_url,
        "domain": domain,
        "project_id": os.environ.get("CDSW_PROJECT_ID", "").strip(),
        "api_key": env("CAI_API_KEY") or os.environ.get("CDSW_APIV2_KEY", "").strip(),
        "scheme": env("CAI_APP_SCHEME", "https") or "https",
    }
