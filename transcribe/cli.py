"""Command-line interface and run orchestration."""

from __future__ import annotations

import argparse
import hashlib
import logging
import os
import re
import sys
from pathlib import Path

from . import __version__
from .analyse import AnalysisError, first_sentence
from .audio import AUDIO_SUFFIXES, meeting_date
from .config import (DEFAULT_GEMINI_MODELS, ConfigError, Settings,
                     config_path, default_notes_dir, load_config_file)
from .notes import save_meeting_note
from .provenance import (MANIFEST, allocate_transcript, analysis_current, analysis_owned,
                         complete_analysis, digest, index_pending, manifest_hash,
                         mark_indexed, owned_outputs, read_json, record_transcript,
                         recorded_date, recorded_source, source_signature,
                         transcript_current, transcript_hashes)
from .notify import notify, open_markdown
from .storage import (FOLDER_PREFIX, INDEX_NAME, analysis_dirs, atomic_write,
                      directory_lock, index_has_row, reserve_output_dir, write_index_row)
from .engine import transcribe_audio
from .exporters import export_json, segments_to_markdown

log = logging.getLogger("transcribe")

EXIT_OK, EXIT_FAILURE, EXIT_USAGE = 0, 1, 2
EXIT_INTERRUPTED = 130                  # the shell convention for Ctrl+C


def _bool_env(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


class _HelpFormatter(argparse.ArgumentDefaultsHelpFormatter):
    """Show a default only where it means something."""

    def _get_help_string(self, action):
        if action.nargs == 0 or action.default is None:
            return action.help
        return super()._get_help_string(action)


def build_parser(defaults: Settings) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="transcribe",
        description="Transcribe audio locally (whisper.cpp), then optionally analyse it with Gemini.",
        epilog=("Settings may also come from %s, e.g. "
                "TRANSCRIBE_WHISPER_MODEL=medium." % config_path()),
        formatter_class=_HelpFormatter,
    )
    p.add_argument("inputs", nargs="*", metavar="FILE",
                   help="audio files (or transcripts with --analyse-only); "
                        "defaults to everything in audio/")

    t = p.add_argument_group("transcription")
    t.add_argument("--model", dest="whisper_model", default=defaults.whisper_model,
                   help="Whisper model name (GGML: tiny, base, small, medium, large-v*). "
                        "Looked up first in the configured models directory, then in "
                        "/usr/share/anduinos-whisper-framework/models.")
    t.add_argument("--language", default=defaults.language,
                   help="language code, or 'auto' to detect")
    # Legacy flags kept for compatibility. whisper.cpp ignores them.
    t.add_argument("--device", default=defaults.device,
                   help="[legacy, ignored by whisper.cpp] cpu, cuda, or auto")
    t.add_argument("--compute-type", default=defaults.compute_type,
                   help="[legacy, ignored by whisper.cpp] quantisation")
    t.add_argument("--batch-size", type=int, default=defaults.batch_size,
                   help="[legacy, ignored by whisper.cpp] batched inference size")
    t.add_argument("--cpu-threads", type=int, default=defaults.cpu_threads,
                   help="CPU inference threads; 0 picks a sensible value")
    t.add_argument("--no-vad", dest="vad", action="store_false", default=defaults.vad,
                   help="[legacy, ignored by whisper.cpp] disable voice-activity filtering")
    t.add_argument("--paragraph-gap", type=float, default=defaults.paragraph_gap,
                   metavar="SECS",
                   help="[legacy, ignored] paragraphs are now per-segment with timestamps")
    t.add_argument("--timestamps", action="store_true", default=defaults.timestamps,
                   help="[legacy, always on] output always carries per-segment timestamps")
    t.add_argument("--force", action="store_true", default=defaults.force,
                   help="redo work even when the output is up to date")

    a = p.add_argument_group("analysis")
    a.add_argument("--gemini-model", dest="gemini_models", default=None, metavar="LIST",
                   help="comma-separated models to try in order (default: %s)"
                        % ",".join(defaults.gemini_models))
    a.add_argument("--no-analysis", action="store_true", default=defaults.no_analysis,
                   help="transcribe only; skip Gemini")
    a.add_argument("--analyse-only", "--analyze-only", dest="analyse_only",
                   action="store_true", default=defaults.analyse_only,
                   help="inputs are existing transcripts; (re)generate their analysis")
    a.add_argument("--gemini-timeout", type=float, default=defaults.gemini_timeout,
                   metavar="SECS", help="give up on one Gemini request after this long; "
                                        "each model is tried up to 3 times")

    o = p.add_argument_group("output")
    o.add_argument("--output-dir", type=Path, default=defaults.output_dir,
                   help="where transcripts and analyses go")
    notes = o.add_mutually_exclusive_group()
    notes.add_argument("--notes-dir", type=Path, default=defaults.notes_dir,
                       help="also save transcripts in this meeting-notes folder")
    notes.add_argument("--no-notes", dest="notes_dir", action="store_const", const=None,
                       help="skip saving a copy in the meeting-notes folder")
    o.add_argument("--no-open", dest="open_transcript", action="store_false",
                   default=defaults.open_transcript,
                   help="do not open completed Markdown transcripts")
    o.add_argument("--date", dest="meeting_date", default=defaults.meeting_date,
                   metavar="YYYY-MM-DD", help="force the meeting date")

    d = p.add_argument_group("diagnostics")
    d.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    d.add_argument("-q", "--quiet", action="store_true", help="warnings and errors only")
    d.add_argument("--log-file", type=Path, default=None, help="also append logs here")
    d.add_argument("--version", action="version", version=f"transcribe {__version__}")
    return p


def settings_from_env(default_output_dir: Path) -> Settings:
    """Defaults layered from the config file and the environment."""
    file_values = load_config_file()
    env = {**file_values, **{k: v for k, v in os.environ.items() if v != ""}}

    def get(name: str, fallback):
        return env.get(f"TRANSCRIBE_{name}") or fallback

    def number(name: str, kind, fallback):
        try:
            return kind(get(name, fallback))
        except ValueError:
            raise ConfigError(
                f"TRANSCRIBE_{name} must be a number (got {get(name, fallback)!r}); "
                f"check the environment and {config_path()}") from None

    models = get("GEMINI_MODEL", None)
    return Settings(
        whisper_model=get("WHISPER_MODEL", "small"),
        language=get("LANGUAGE", "en"),
        device=get("DEVICE", "cpu"),
        compute_type=get("COMPUTE_TYPE", "int8"),
        batch_size=number("BATCH_SIZE", int, 0),
        cpu_threads=number("CPU_THREADS", int, 0),
        vad=_bool_env(env.get("TRANSCRIBE_VAD"), True),
        paragraph_gap=number("PARAGRAPH_GAP", float, 1.5),
        timestamps=_bool_env(env.get("TRANSCRIBE_TIMESTAMPS"), False),
        force=_bool_env(env.get("TRANSCRIBE_FORCE"), False),
        gemini_models=tuple(m.strip() for m in models.split(",") if m.strip())
                      if models else DEFAULT_GEMINI_MODELS,
        gemini_timeout=number("GEMINI_TIMEOUT", float, 300.0),
        no_analysis=_bool_env(env.get("TRANSCRIBE_NO_ANALYSIS"), False),
        output_dir=Path(get("OUTPUT_DIR", default_output_dir)),
        notes_dir=Path(get("NOTES_DIR", default_notes_dir()))
                  if _bool_env(env.get("TRANSCRIBE_SAVE_NOTES"), True) else None,
        open_transcript=_bool_env(env.get("TRANSCRIBE_OPEN"), True),
        meeting_date=env.get("TRANSCRIBE_DATE") or None,
        api_key=env.get("GEMINI_API_KEY") or None,
    )


def configure_logging(settings: Settings) -> None:
    level = logging.DEBUG if settings.verbose else (
        logging.WARNING if settings.quiet else logging.INFO)
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    for handler in list(root.handlers):
        root.removeHandler(handler)

    console = logging.StreamHandler(sys.stderr)
    console.setLevel(level)
    console.setFormatter(logging.Formatter("%(message)s"))
    root.addHandler(console)

    if settings.log_file:
        try:
            settings.log_file.parent.mkdir(parents=True, exist_ok=True)
            file_handler = logging.FileHandler(settings.log_file, encoding="utf-8")
        except OSError as exc:
            raise ConfigError(f"cannot write --log-file {settings.log_file}: "
                              f"{exc.strerror or exc}") from None
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
        root.addHandler(file_handler)

    third_party_level = logging.DEBUG if settings.verbose else logging.WARNING
    for name in ("httpx", "httpcore", "urllib3", "huggingface_hub",
                 "filelock", "google.auth", "pywhispercpp"):
        logging.getLogger(name).setLevel(third_party_level)
    logging.getLogger("google_genai").setLevel(
        logging.DEBUG if settings.verbose else logging.ERROR)


def collect_inputs(settings: Settings, audio_dir: Path) -> list[Path]:
    if settings.inputs:
        joined = " ".join(settings.inputs)
        if len(settings.inputs) > 1 and Path(joined).is_file():
            return [Path(joined)]
        return [Path(i) for i in settings.inputs]
    if settings.analyse_only:
        raise ConfigError("--analyse-only needs one or more transcript .md files")
    audio_dir.mkdir(parents=True, exist_ok=True)
    return sorted(p for p in audio_dir.iterdir()
                  if p.is_file() and p.suffix.lower() in AUDIO_SUFFIXES)


def _extract_continuous_text(transcript: str) -> str:
    """Return the 'Texto continuo' section of the enriched Markdown.

    The new format has: header, ---, timestamped segments, ---, ## Texto continuo, text.
    Falls back to everything after the first '---' for legacy transcripts.
    """
    match = re.search(r"## Texto continuo[^\n]*\n\s*\n(.+?)(?=\n\s*\n---|\Z)",
                      transcript, re.DOTALL)
    if match:
        return match.group(1).strip()
    _, separator, body = transcript.partition("\n---\n")
    return (body if separator else transcript).strip()


def run_transcription(settings: Settings, inputs: list[Path]) -> tuple[list[dict], int]:
    """Transcribe audio. Returns (records, failure count)."""
    records: list[dict] = []
    failures = 0
    pending: list[tuple[Path, Path, dict, str]] = []
    seen: set[Path] = set()

    try:
        settings.output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        log.error("Cannot create output folder %s: %s", settings.output_dir,
                  exc.strerror or exc)
        return records, len(inputs)

    for audio_path in inputs:
        if audio_path.resolve() in seen:
            continue
        seen.add(audio_path.resolve())
        if audio_path.is_dir():
            log.error("%s is a folder; pass the audio files inside it instead.", audio_path)
            failures += 1
            continue
        if not audio_path.is_file():
            log.error("File not found: %s", audio_path)
            failures += 1
            continue
        try:
            signature = source_signature(audio_path, settings)
            transcript_path = allocate_transcript(audio_path, settings.output_dir,
                                                  signature["audio_sha256"])
            fresh = not settings.force and transcript_current(transcript_path, signature)
        except OSError as exc:
            log.error("Cannot prepare %s: %s", audio_path, exc)
            failures += 1
            continue
        date_str = (settings.meeting_date or recorded_date(transcript_path)
                    or meeting_date(audio_path))
        if fresh:
            log.info("[skip] %s is up to date (use --force to redo).", transcript_path.name)
            records.append({"transcript": transcript_path, "created": False,
                            "date": date_str})
            continue
        pending.append((audio_path, transcript_path, signature, date_str))

    if not pending:
        return records, failures

    for audio_path, transcript_path, signature, date_str in pending:
        try:
            segments, duration = transcribe_audio(
                audio_path,
                model_name=settings.whisper_model,
                language=None if settings.language in (None, "", "auto") else settings.language,
                n_threads=settings.cpu_threads or None,
                auto_download=False,
            )
        except Exception as exc:                     # noqa: BLE001
            log.error("Error transcribing %s: %s", audio_path.name, exc)
            failures += 1
            continue

        if duration <= 0:
            log.warning("%s has zero or unknown duration; skipping.", audio_path.name)
            failures += 1
            continue

        if not segments:
            log.warning("No speech detected in %s.", audio_path.name)

        # Enriched markdown with per-segment timestamps (compatible with SRT/LRC).
        document = segments_to_markdown(
            segments,
            title=audio_path.stem,
            model=settings.whisper_model,
            duration=duration,
        )
        # Companion JSON with structured segments (for future UI / programmatic use).
        json_path = transcript_path.with_name(transcript_path.stem + "_transcript.json")

        try:
            # Ownership first: a crash after this leaves a file the next run
            # still recognises, not an orphan that forces a "_2" re-transcription.
            record_transcript(audio_path, transcript_path, signature,
                              hashlib.sha256(document.encode("utf-8")).hexdigest(),
                              meeting_date=date_str)
            atomic_write(transcript_path, document)
        except OSError as exc:
            log.error("Error saving %s: %s", transcript_path, exc)
            failures += 1
            continue

        try:
            export_json(segments, json_path,
                        title=audio_path.stem, model=settings.whisper_model,
                        duration=duration)
        except OSError as exc:
            # JSON is auxiliary; MD is the source of truth.
            log.warning("Could not write companion JSON %s: %s", json_path, exc)

        log.info("Saved → %s  (%d segments)", transcript_path, len(segments))
        records.append({"transcript": transcript_path,
                        "created": True,
                        "date": date_str})

    return records, failures


def collect_transcripts(settings: Settings, inputs: list[Path]) -> tuple[list[dict], int]:
    """--analyse-only: the inputs are existing transcripts."""
    records, failures = [], 0
    for path in inputs:
        if not path.exists():
            log.error("Transcript not found: %s", path)
            failures += 1
            continue
        if path.suffix.lower() != ".md":
            log.error("--analyse-only expects .md transcripts, got %s", path.name)
            failures += 1
            continue
        log.info("Queued: %s", path.name)
        records.append({"transcript": path,
                        "date": (settings.meeting_date or recorded_date(path)
                                 or meeting_date(recorded_source(path) or path))})
    return records, failures


def run_analysis(settings: Settings, records: list[dict]) -> tuple[list[Path], int]:
    """Analyse each transcript. Returns (created folders, failure count)."""
    from .analyse import Analyser

    analyser = Analyser(settings.gemini_models, settings.api_key,
                        timeout=settings.gemini_timeout)
    created: list[Path] = []
    failures = 0

    for record in records:
        transcript_path: Path = record["transcript"]
        parent = transcript_path.parent

        if not settings.force:
            current = next((folder for folder in analysis_dirs(parent, transcript_path.stem)
                            if analysis_current(folder, transcript_path)), None)
            if current is not None:
                log.info("%s: analysis already exists (%s); use --force to regenerate.",
                         transcript_path.name, current.name)
                if index_pending(current):
                    add_missing_row(parent, current, record["date"])
                continue

        try:
            transcript_bytes = transcript_path.read_bytes()
            transcript = transcript_bytes.decode("utf-8")
            transcript_digest = hashlib.sha256(transcript_bytes).hexdigest()
        except (OSError, UnicodeDecodeError) as exc:
            log.error("Cannot read %s: %s", transcript_path, exc)
            failures += 1
            continue

        # Gemini reads only the continuous-text section (no timestamps).
        analysis_text = _extract_continuous_text(transcript)
        if not analysis_text:
            log.warning("%s contains no speech; skipping analysis.", transcript_path.name)
            continue

        log.info("Analysing: %s", transcript_path.name)
        try:
            analysis = analyser.analyse(analysis_text)
        except AnalysisError as exc:
            log.error("Analysis failed for %s: %s", transcript_path.name, exc)
            failures += 1
            continue
        except Exception as exc:                     # noqa: BLE001
            log.error("Gemini error for %s: %s", transcript_path.name, exc)
            failures += 1
            continue

        log.info("Model used: %s (%s)", analysis.model,
                 "structured" if analysis.structured else "markdown fallback")

        try:
            with directory_lock(parent):
                folder = analysis_folder(parent, transcript_path, transcript_digest,
                                         record["date"])
                old_outputs = owned_outputs(read_json(folder / MANIFEST)) or {}
                files = analysis.as_markdown()
                target_names = ["analysis_raw.md", "analysis_raw.json"] + [
                    f"{folder.name}_{key}.md" for key in files]
                has_content = any(path for pattern in ("*.md", "*.json")
                                  for path in folder.glob(pattern))
                preserve = has_content and not analysis_owned(folder, target_names)
                if preserve:
                    folder = reserve_output_dir(parent, record["date"], transcript_path.stem,
                                                reuse=False)
                    old_outputs = {}
                outputs = []
                raw_name = "analysis_raw.json" if analysis.structured else "analysis_raw.md"
                raw_path = folder / raw_name
                if analysis.structured:
                    atomic_write(raw_path, analysis.raw + "\n")
                else:
                    atomic_write(raw_path, f"<!-- model: {analysis.model} -->\n\n{analysis.raw}")
                outputs.append(raw_path)
                log.info("Saved → %s", raw_path)

                for key, content in files.items():
                    target = folder / f"{folder.name}_{key}.md"
                    atomic_write(target, content)
                    outputs.append(target)
                    log.info("Saved → %s", target)
                if len(files) < 4:
                    log.warning("Only %d/4 sections had content; see %s",
                                len(files), raw_path)

                current = {path.name for path in outputs}
                for name, expected in old_outputs.items():
                    stale = folder / name
                    if (name not in current and stale.is_file() and not stale.is_symlink()
                            and digest(stale) == expected):
                        stale.unlink()
                        log.debug("Removed superseded %s", name)

                complete_analysis(folder, transcript_digest, outputs)
        except (OSError, ValueError) as exc:
            log.error("Cannot save analysis for %s: %s", transcript_path.name, exc)
            failures += 1
            continue

        if update_index(parent, folder, record["date"],
                        first_sentence(analysis.executive_summary)):
            try:
                mark_indexed(folder)
            except OSError as exc:
                log.debug("Could not mark %s as indexed: %s", folder.name, exc)
        else:
            failures += 1
        created.append(folder)

    return created, failures


def folder_date(folder: Path) -> str:
    """The YYYY-MM-DD in a 'supervisor_meeting_<date>[_N]' folder name."""
    return folder.name[len(FOLDER_PREFIX):][:10]


def analysis_folder(parent: Path, transcript: Path, transcript_digest: str,
                    date_str: str) -> Path:
    """The folder this analysis goes to. Callers hold `directory_lock(parent)`."""
    folders = analysis_dirs(parent, transcript.stem)
    hashes = transcript_hashes(transcript) | {transcript_digest}
    for folder in folders:
        if manifest_hash(folder) in hashes:
            return folder
    if folders and folder_date(folders[0]) == date_str:
        return folders[0]
    return reserve_output_dir(parent, date_str, transcript.stem, reuse=False)


def update_index(parent: Path, folder: Path, date_str: str,
                 summary: str | None = None) -> bool:
    """Add or refresh the folder's row in meetings_index.md. False on failure."""
    index = parent / INDEX_NAME
    try:
        with directory_lock(parent):
            if summary is None:
                summary = saved_summary(folder)
            new = write_index_row(index, folder.name, date_str, summary)
    except (OSError, ValueError) as exc:
        log.error("The analysis is saved, but %s could not be updated: %s", index, exc)
        return False
    if new:
        log.info("Updated index → %s", index)
    else:
        log.info("Index row for %s refreshed.", folder.name)
    return True


def add_missing_row(parent: Path, folder: Path, date_str: str) -> None:
    """Finish an index update an earlier run never made. Warns, never fails."""
    index = parent / INDEX_NAME
    try:
        if not index_has_row(index, folder.name):
            with directory_lock(parent):
                write_index_row(index, folder.name, date_str, saved_summary(folder))
            log.info("Added the missing row for %s to %s", folder.name, index)
        mark_indexed(folder)
    except (OSError, ValueError) as exc:
        log.warning("Could not add the row for %s to %s: %s", folder.name, index, exc)


def saved_summary(folder: Path) -> str:
    """First sentence of a saved executive summary, for repairing the index."""
    try:
        text = (folder / f"{folder.name}_executive_summary.md").read_text(encoding="utf-8")
    except (OSError, ValueError):
        text = ""
    return first_sentence("\n".join(line for line in text.splitlines()
                                     if not line.startswith("## ")))


def publish_transcripts(settings: Settings, records: list[dict]) -> tuple[list[Path], int]:
    """Save notes even when analysis is disabled or fails; select files to open."""
    completed: list[Path] = []
    failures = 0
    for record in records:
        source = record["transcript"]
        target = source
        if settings.notes_dir is not None:
            try:
                target = save_meeting_note(source, settings.notes_dir)
                log.info("Meeting note → %s", target)
            except OSError as exc:
                log.error("Cannot save meeting note for %s: %s", source, exc)
                failures += 1
        if (settings.inputs or record.get("created", True)) and target not in completed:
            completed.append(target)
    return completed, failures


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    except KeyboardInterrupt:
        log.error("\nInterrupted. Completed transcripts are saved; "
                  "re-run the same command to continue.")
        return EXIT_INTERRUPTED


def _main(argv: list[str] | None) -> int:
    package_root = Path(__file__).resolve().parent.parent
    try:
        defaults = settings_from_env(package_root / "transcriptions")
    except ConfigError as exc:
        print(f"transcribe: error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    parser = build_parser(defaults)
    args = parser.parse_args(argv)

    settings = Settings(
        inputs=args.inputs,
        whisper_model=args.whisper_model, language=args.language,
        device=args.device, compute_type=args.compute_type,
        batch_size=args.batch_size, cpu_threads=args.cpu_threads, vad=args.vad,
        paragraph_gap=args.paragraph_gap, timestamps=args.timestamps,
        force=args.force,
        gemini_models=tuple(m.strip() for m in args.gemini_models.split(",") if m.strip())
                      if args.gemini_models else defaults.gemini_models,
        gemini_timeout=args.gemini_timeout,
        no_analysis=args.no_analysis, analyse_only=args.analyse_only,
        api_key=defaults.api_key,
        output_dir=args.output_dir.expanduser(), meeting_date=args.meeting_date,
        notes_dir=args.notes_dir, open_transcript=args.open_transcript,
        verbose=args.verbose, quiet=args.quiet,
        log_file=args.log_file.expanduser() if args.log_file else None,
    )

    try:
        settings.validate()
        configure_logging(settings)
        inputs = collect_inputs(settings, package_root / "audio")
    except ConfigError as exc:
        parser.error(str(exc))
        return EXIT_USAGE

    if not inputs:
        log.error("No audio files found. Pass paths, or put files in %s.",
                  package_root / "audio")
        return EXIT_FAILURE

    if settings.analyse_only:
        records, failures = collect_transcripts(settings, inputs)
    else:
        records, failures = run_transcription(settings, inputs)

    if not records:
        log.error("No transcripts were produced; nothing to analyse.")
        return EXIT_FAILURE

    created: list[Path] = []
    completed, save_failures = publish_transcripts(settings, records)
    failures += save_failures
    if settings.no_analysis:
        log.info("--no-analysis given; skipping Gemini.")
    elif not settings.api_key and settings.analyse_only:
        log.error("--analyse-only needs GEMINI_API_KEY; add it to %s.", config_path())
        failures += 1
    elif not settings.api_key:
        log.warning("GEMINI_API_KEY is not set; skipping analysis. "
                    "Add it to %s to enable it.", config_path())
    else:
        created, analyse_failures = run_analysis(settings, records)
        failures += analyse_failures

    if created:
        notify("Transcription complete",
               "Analysis saved to " + ", ".join(f.name for f in created))
    elif any(record.get("created") for record in records):
        notify("Transcription complete",
               f"Transcript(s) saved to {settings.output_dir.name}/")

    if settings.open_transcript:
        for transcript in completed:
            open_markdown(transcript)

    if failures:
        log.error("Finished with %d failure(s).", failures)
        return EXIT_FAILURE
    log.info("All files processed.")
    return EXIT_OK
