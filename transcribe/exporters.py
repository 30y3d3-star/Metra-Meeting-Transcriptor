"""Exportación de transcripciones a Markdown enriquecido (LRC/SRT-friendly), JSON, SRT y LRC."""
from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

Segment = dict[str, Any]  # {"start": float, "end": float, "text": str}


def _hhmmss(sec: float, ms: bool = True) -> str:
    sec = max(0.0, float(sec))
    td = timedelta(seconds=sec)
    total = int(td.total_seconds())
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if ms:
        frac = int(round((sec - int(sec)) * 1000))
        return f"{h:02d}:{m:02d}:{s:02d}.{frac:03d}"
    return f"{h:02d}:{m:02d}:{s:02d}"


def _srt_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    total = int(sec)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    frac = int(round((sec - total) * 1000))
    return f"{h:02d}:{m:02d}:{s:02d},{frac:03d}"


def _lrc_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    m = int(sec // 60)
    s = sec - m * 60
    return f"{m:02d}:{s:05.2f}"


def segments_to_markdown(
    segments: list[Segment],
    title: str = "Transcripción",
    model: str = "base",
    duration: float | None = None,
) -> str:
    lines: list[str] = [f"# Transcripción: {title}", ""]
    meta: list[str] = []
    if duration:
        meta.append(f"**Duración**: {_hhmmss(duration, ms=False)}")
    meta.append(f"**Modelo**: {model}")
    lines.append(" · ".join(meta))
    lines.append("")
    lines.append("---")
    lines.append("")
    for seg in segments:
        lines.append(
            f"- `[{_hhmmss(seg['start'])}]` – `[{_hhmmss(seg['end'])}]` "
            f"— {seg['text'].strip()}"
        )
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## Texto continuo")
    lines.append("")
    lines.append(" ".join(s["text"].strip() for s in segments))
    lines.append("")
    return "\n".join(lines)


def export_srt(segments: list[Segment], path: str | Path) -> None:
    lines: list[str] = []
    for i, seg in enumerate(segments, 1):
        lines.append(str(i))
        lines.append(f"{_srt_time(seg['start'])} --> {_srt_time(seg['end'])}")
        lines.append(seg["text"].strip())
        lines.append("")
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def export_lrc(segments: list[Segment], path: str | Path) -> None:
    lines = [f"[{_lrc_time(s['start'])}]{s['text'].strip()}" for s in segments]
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def export_json(
    segments: list[Segment],
    path: str | Path,
    title: str = "Transcripción",
    model: str = "base",
    duration: float | None = None,
) -> None:
    data = {"title": title, "model": model, "duration": duration, "segments": segments}
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def write_all(
    segments: list[Segment],
    out_dir: str | Path,
    base_name: str,
    title: str | None = None,
    model: str = "base",
    duration: float | None = None,
) -> tuple[Path, Path]:
    """Escribe MD enriquecido + JSON. Devuelve (md_path, json_path)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    title = title or base_name
    md = out_dir / f"{base_name}_transcript.md"
    js = out_dir / f"{base_name}_transcript.json"
    md.write_text(
        segments_to_markdown(segments, title=title, model=model, duration=duration),
        encoding="utf-8",
    )
    export_json(segments, js, title=title, model=model, duration=duration)
    return md, js
