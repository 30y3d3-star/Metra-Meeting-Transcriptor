"""Persistencia de preferencias de la UI."""
from __future__ import annotations
import json
from pathlib import Path


def _config_path() -> Path:
    try:
        from platformdirs import user_config_dir
        d = Path(user_config_dir("sm_meeting_transcriber"))
    except ImportError:
        d = Path.home() / ".config" / "sm_meeting_transcriber"
    d.mkdir(parents=True, exist_ok=True)
    return d / "ui.json"


_DEFAULTS = {"save_audio": True, "last_source": None}


def load() -> dict:
    p = _config_path()
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return {**_DEFAULTS, **data}
        except Exception:
            pass
    return dict(_DEFAULTS)


def save(cfg: dict) -> None:
    _config_path().write_text(json.dumps(cfg, indent=2), encoding="utf-8")
