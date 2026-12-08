"""Helpers compartidos por la UI."""
from __future__ import annotations
import json
from pathlib import Path


def format_time(seconds: float) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h:d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def load_transcript(json_path: Path) -> dict:
    return json.loads(Path(json_path).read_text(encoding="utf-8"))


def save_transcript(json_path: Path, data: dict) -> None:
    Path(json_path).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def list_transcripts(transcripts_dir: Path) -> list[Path]:
    """Devuelve los .json de transcripciones, más recientes primero."""
    d = Path(transcripts_dir)
    if not d.exists():
        return []
    files = [p for p in d.glob("*_transcript.json") if p.is_file()]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return files
