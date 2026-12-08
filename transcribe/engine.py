"""Motor de transcripción basado en whisper.cpp (pywhispercpp)."""
from __future__ import annotations

import logging
from pathlib import Path

from .models import download_model, ensure_model, find_model

logger = logging.getLogger(__name__)


def _rejects_keyword(error: TypeError, keyword: str) -> bool:
    """Return whether a TypeError specifically says a keyword is unsupported."""
    message = str(error).lower()
    quoted_keyword = f"'{keyword.lower()}'" in message or f'"{keyword.lower()}"' in message
    return quoted_keyword and (
        "unexpected keyword" in message or "invalid keyword" in message
    )


def _transcribe(model, audio_path: str | Path, language: str | None):
    """Call the pywhispercpp API across versions with differing language names."""
    audio = str(audio_path)
    if not language:
        return model.transcribe(audio)

    try:
        return model.transcribe(audio, language=language)
    except TypeError as error:
        if not _rejects_keyword(error, "language"):
            raise

    # Some releases/bindings expose the short whisper.cpp option name instead.
    try:
        return model.transcribe(audio, lang=language)
    except TypeError as error:
        if not _rejects_keyword(error, "lang"):
            raise

    # Older bindings may not allow setting the language on transcribe at all;
    # let whisper.cpp detect it rather than failing the whole transcription.
    logger.warning(
        "La versión instalada de pywhispercpp no acepta el parámetro de idioma; "
        "se usará detección automática."
    )
    return model.transcribe(audio)


def _seg_to_dict(seg) -> dict:
    # pywhispercpp puede exponer t0/t1 (centésimas) o start/end (segundos).
    if hasattr(seg, "start") and hasattr(seg, "end"):
        start = float(seg.start)
        end = float(seg.end)
        # Heurística: si parece en centésimas (> 24 h en segundos), normalizar.
        if end > 3600 * 24:
            start /= 100.0
            end /= 100.0
    else:
        start = float(getattr(seg, "t0", 0)) / 100.0
        end = float(getattr(seg, "t1", 0)) / 100.0
    text = (getattr(seg, "text", "") or "").strip()
    return {"start": round(start, 3), "end": round(end, 3), "text": text}


def transcribe_audio(
    audio_path: str | Path,
    model_name: str = "base",
    language: str | None = None,
    n_threads: int | None = None,
    auto_download: bool = False,
) -> tuple[list[dict], float]:
    """Devuelve (segments, duration_seconds)."""
    from pywhispercpp.model import Model

    model_path = find_model(model_name)
    if not model_path:
        if auto_download:
            model_path = download_model(model_name)
        else:
            model_path = ensure_model(model_name)  # lanza FileNotFoundError legible

    logger.info("Cargando modelo %s", model_path)
    kwargs: dict = {}
    if n_threads:
        kwargs["n_threads"] = int(n_threads)
    model = Model(str(model_path), **kwargs)

    raw_segments = _transcribe(model, audio_path, language)

    segments = [_seg_to_dict(s) for s in raw_segments]
    segments = [s for s in segments if s["text"]]
    duration = segments[-1]["end"] if segments else 0.0
    return segments, duration
