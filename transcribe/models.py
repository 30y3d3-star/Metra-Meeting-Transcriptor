"""Resolución de rutas y descarga de modelos GGML para whisper.cpp."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

SUPPORTED_MODELS = [
    "tiny", "tiny.en", "base", "base.en", "small", "small.en",
    "medium", "medium.en", "large-v1", "large-v2", "large-v3",
]

ANDUINOS_PATH = Path("/usr/share/anduinos-whisper-framework/models")
HF_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-{name}.bin"


def _config_dir() -> Path:
    try:
        from platformdirs import user_config_dir
        return Path(user_config_dir("sm_meeting_transcriber"))
    except ImportError:
        return Path.home() / ".config" / "sm_meeting_transcriber"


def _fallback_data_dir() -> Path:
    try:
        from platformdirs import user_data_dir
        return Path(user_data_dir("sm_meeting_transcriber")) / "models"
    except ImportError:
        return Path.home() / ".local" / "share" / "sm_meeting_transcriber" / "models"


def _config_file() -> Path:
    return _config_dir() / "config.json"


def _read_config() -> dict:
    cfg = _config_file()
    if not cfg.exists():
        return {}
    try:
        return json.loads(cfg.read_text(encoding="utf-8"))
    except Exception:
        logger.warning("No se pudo leer config.json, usando defaults")
        return {}


def get_configured_path() -> Path | None:
    p = _read_config().get("models_path")
    return Path(p).expanduser() if p else None


def set_models_path(path: str | Path) -> None:
    cfg = _config_file()
    cfg.parent.mkdir(parents=True, exist_ok=True)
    data = _read_config()
    data["models_path"] = str(Path(path).expanduser())
    cfg.write_text(json.dumps(data, indent=2), encoding="utf-8")
    logger.info("Ruta de modelos guardada: %s", path)


def get_models_path() -> Path:
    """Orden: config usuario → env var → AnduinOS → fallback XDG (se crea)."""
    p = get_configured_path()
    if p and p.exists():
        return p
    env = os.environ.get("SM_TRANSCRIBER_MODELS_PATH")
    if env:
        ep = Path(env).expanduser()
        if ep.exists():
            return ep
    if ANDUINOS_PATH.exists():
        return ANDUINOS_PATH
    fb = _fallback_data_dir()
    fb.mkdir(parents=True, exist_ok=True)
    return fb


def find_model(model_name: str) -> Path | None:
    if model_name not in SUPPORTED_MODELS:
        raise ValueError(
            f"Modelo no soportado: {model_name}. Disponibles: {SUPPORTED_MODELS}"
        )
    filename = f"ggml-{model_name}.bin"
    candidates = [get_models_path(), get_configured_path(), ANDUINOS_PATH, _fallback_data_dir()]
    for cand in candidates:
        if not cand:
            continue
        f = Path(cand) / filename
        if f.exists():
            return f
    return None


def download_model(model_name: str, dest_dir: Path | str | None = None) -> Path:
    if model_name not in SUPPORTED_MODELS:
        raise ValueError(f"Modelo no soportado: {model_name}")
    dest_dir = Path(dest_dir) if dest_dir else _fallback_data_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"ggml-{model_name}.bin"
    url = HF_URL.format(name=model_name)
    logger.info("Descargando %s → %s", url, dest)
    tmp = dest.with_suffix(".part")
    req = Request(url, headers={"User-Agent": "sm-meeting-transcriber"})
    with urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        chunk = 256 * 1024
        while True:
            buf = r.read(chunk)
            if not buf:
                break
            f.write(buf)
            done += len(buf)
            if total:
                print(
                    f"\r  {done * 100 / total:5.1f}%  ({done/1e6:.1f}/{total/1e6:.1f} MB)",
                    end="", flush=True,
                )
    print()
    tmp.rename(dest)
    logger.info("Modelo descargado en %s", dest)
    return dest


def ensure_model(model_name: str, auto_download: bool = False) -> Path:
    p = find_model(model_name)
    if p:
        return p
    if auto_download:
        return download_model(model_name)
    raise FileNotFoundError(
        f"Modelo '{model_name}' no encontrado en ninguna de las rutas buscadas. "
        f"Ruta activa: {get_models_path()}. "
        f"Ejecuta download_model('{model_name}') o define una ruta con set_models_path()."
    )
