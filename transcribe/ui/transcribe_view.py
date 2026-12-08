"""Vista para grabar o elegir un archivo y lanzar la transcripción."""
from __future__ import annotations
import threading
from pathlib import Path
from typing import Callable

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib, Gio

from . import settings
from .recorder import Recorder, list_sources
from .utils import format_time


class TranscribeView(Gtk.Box):
    def __init__(self, on_complete: Callable[[Path], None]):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.set_margin_top(32)
        self.set_margin_bottom(32)
        self.set_margin_start(32)
        self.set_margin_end(32)
        self.on_complete = on_complete

        self._cfg = settings.load()
        self._sources: list[tuple[str, str, str]] = []
        self._recorder: Recorder | None = None
        self._record_start: float = 0.0
        self._timer_id: int | None = None
        self._selected_file: Path | None = None

        # Título
        title = Gtk.Label(label="Nueva transcripción")
        title.add_css_class("title-1")
        title.set_halign(Gtk.Align.START)
        self.append(title)

        # Stack de estados
        self.state_stack = Gtk.Stack()
        self.state_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.append(self.state_stack)

        self.state_stack.add_named(self._build_setup_view(), "setup")
        self.state_stack.add_named(self._build_recording_view(), "recording")
        self.state_stack.add_named(self._build_progress_view(), "progress")
        self.state_stack.set_visible_child_name("setup")

    # --- Construcción de vistas ---

    def _build_setup_view(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)

        # Grupo: fuente de audio
        group = Adw.PreferencesGroup(title="Fuente de audio")

        self._sources = list_sources()
        self.source_row = Adw.ComboRow(title="Origen")
        labels = [label for _, label, _ in self._sources] or ["(Sin fuentes disponibles)"]
        self.source_row.set_model(Gtk.StringList.new(labels))
        # Restaurar última fuente
        last = self._cfg.get("last_source")
        for i, (name, _, _) in enumerate(self._sources):
            if name == last:
                self.source_row.set_selected(i)
                break
        group.add(self.source_row)

        # Archivo existente
        self.file_row = Adw.ActionRow(title="O usa un archivo existente")
        choose_btn = Gtk.Button(label="Elegir…")
        choose_btn.add_css_class("flat")
        choose_btn.connect("clicked", self._on_choose_file)
        self.file_row.add_suffix(choose_btn)
        self.file_label = Gtk.Label(label="Ninguno")
        self.file_label.add_css_class("dim-label")
        self.file_row.add_suffix(self.file_label)
        group.add(self.file_row)

        # Guardar audio
        self.save_audio_row = Adw.SwitchRow(
            title="Guardar audio",
            subtitle="Permite reproducir la transcripción más tarde")
        self.save_audio_row.set_active(self._cfg.get("save_audio", True))
        self.save_audio_row.connect("notify::active", self._on_save_audio_changed)
        group.add(self.save_audio_row)

        box.append(group)

        # Botón de acción
        self.action_btn = Gtk.Button(label="Grabar y transcribir")
        self.action_btn.add_css_class("suggested-action")
        self.action_btn.add_css_class("pill")
        self.action_btn.set_halign(Gtk.Align.CENTER)
        self.action_btn.set_margin_top(12)
        self.action_btn.connect("clicked", self._on_start)
        box.append(self.action_btn)

        return box

    def _build_recording_view(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        box.set_valign(Gtk.Align.CENTER)

        self.rec_dot = Gtk.Label(label="●")
        self.rec_dot.add_css_class("title-1")
        self.rec_dot.add_css_class("error")
        box.append(self.rec_dot)

        self.rec_time = Gtk.Label(label="00:00")
        self.rec_time.add_css_class("title-1")
        box.append(self.rec_time)

        stop_btn = Gtk.Button(label="Detener y transcribir")
        stop_btn.add_css_class("destructive-action")
        stop_btn.add_css_class("pill")
        stop_btn.set_halign(Gtk.Align.CENTER)
        stop_btn.connect("clicked", self._on_stop_recording)
        box.append(stop_btn)

        return box

    def _build_progress_view(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_valign(Gtk.Align.CENTER)

        self.progress_label = Gtk.Label(label="Transcribiendo…")
        self.progress_label.add_css_class("title-2")
        box.append(self.progress_label)

        spinner = Gtk.Spinner()
        spinner.set_size_request(48, 48)
        spinner.start()
        box.append(spinner)

        return box

    # --- Handlers ---

    def _on_choose_file(self, *_):
        dialog = Gtk.FileDialog()
        audio_filter = Gtk.FileFilter()
        audio_filter.set_name("Audio")
        for pat in ("*.wav", "*.mp3", "*.m4a", "*.ogg", "*.flac", "*.opus"):
            audio_filter.add_pattern(pat)
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(audio_filter)
        dialog.set_filters(filters)
        dialog.open(self.get_root(), None, self._on_file_chosen)

    def _on_file_chosen(self, dialog, result):
        try:
            file = dialog.open_finish(result)
        except GLib.Error:
            return
        if file:
            self._selected_file = Path(file.get_path())
            self.file_label.set_text(self._selected_file.name)
            self.action_btn.set_label("Transcribir archivo")

    def _on_save_audio_changed(self, row, _pspec):
        self._cfg["save_audio"] = row.get_active()
        settings.save(self._cfg)

    def _on_start(self, *_):
        if self._selected_file:
            self._run_transcription(self._selected_file, keep_audio=True)
            return
        # Modo grabación
        idx = self.source_row.get_selected()
        if idx == Gtk.INVALID_LIST_POSITION or not self._sources:
            self._show_error("No hay fuentes de audio disponibles.")
            return
        name, _, _ = self._sources[idx]
        self._cfg["last_source"] = name
        settings.save(self._cfg)

        # Guardar en /tmp mientras grabamos
        import tempfile
        self._tmp_wav = Path(tempfile.mkstemp(suffix=".wav")[1])
        self._recorder = Recorder(name, self._tmp_wav)
        try:
            self._recorder.start()
        except Exception as exc:
            self._show_error(f"No se pudo iniciar la grabación: {exc}")
            return
        self._record_start = GLib.get_monotonic_time() / 1e6
        self.state_stack.set_visible_child_name("recording")
        self._timer_id = GLib.timeout_add(200, self._tick)

    def _tick(self) -> bool:
        elapsed = GLib.get_monotonic_time() / 1e6 - self._record_start
        self.rec_time.set_text(format_time(elapsed))
        return True

    def _on_stop_recording(self, *_):
        if self._timer_id:
            GLib.source_remove(self._timer_id)
            self._timer_id = None
        wav = self._recorder.stop() if self._recorder else None
        self._recorder = None
        if wav and wav.exists():
            self._run_transcription(wav, keep_audio=self._cfg.get("save_audio", True),
                                    temp_source=True)

    def _run_transcription(self, audio_path: Path, keep_audio: bool,
                           temp_source: bool = False):
        self.state_stack.set_visible_child_name("progress")
        self.progress_label.set_text(f"Transcribiendo {audio_path.name}…")

        def worker():
            try:
                from ..engine import transcribe_audio
                from ..exporters import export_json, segments_to_markdown
                import json

                package_root = Path(__file__).resolve().parent.parent.parent
                out_dir = package_root / "transcriptions"
                out_dir.mkdir(parents=True, exist_ok=True)

                segments, duration = transcribe_audio(
                    audio_path, model_name="base", auto_download=False)

                stem = audio_path.stem
                md_path = out_dir / f"{stem}_transcript.md"
                js_path = out_dir / f"{stem}_transcript.json"

                md_path.write_text(
                    segments_to_markdown(segments, title=stem,
                                         model="base", duration=duration),
                    encoding="utf-8")
                export_json(segments, js_path, title=stem,
                            model="base", duration=duration)

                # Mover/borrar audio
                final_audio = out_dir / f"{stem}.wav"
                if keep_audio:
                    import shutil
                    shutil.move(str(audio_path), str(final_audio))
                else:
                    audio_path.unlink(missing_ok=True)

                GLib.idle_add(self._on_done, js_path)
            except Exception as exc:
                GLib.idle_add(self._show_error, f"Error al transcribir: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_done(self, json_path: Path):
        self.state_stack.set_visible_child_name("setup")
        self.on_complete(json_path)
        # Reset UI
        self._selected_file = None
        self.file_label.set_text("Ninguno")
        self.action_btn.set_label("Grabar y transcribir")
        return False

    def _show_error(self, msg: str):
        if self.get_root() and hasattr(self.get_root(), "add_toast"):
            self.get_root().add_toast(Adw.Toast.new(msg))
        else:
            print(f"[error] {msg}", file=__import__("sys").stderr)
        return False
