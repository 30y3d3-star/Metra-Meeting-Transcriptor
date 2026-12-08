"""Visor de transcripción con player + sincronización + edición."""
from __future__ import annotations
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib

from .utils import format_time, load_transcript, save_transcript


class ReaderView(Gtk.Box):
    def __init__(self, json_path: Path):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.json_path = Path(json_path)
        self.data = load_transcript(self.json_path)
        self.segments: list[dict] = self.data.get("segments", [])
        self._rows: list[Gtk.Box] = []
        self._current_idx: int = -1

        # Audio asociado: mismo stem, .wav
        self.audio_path = self.json_path.with_name(
            self.json_path.name.replace("_transcript.json", ".wav"))
        self.media = None
        if self.audio_path.exists():
            self.media = Gtk.MediaFile.new_for_filename(str(self.audio_path))
            self.media.connect("notify::timestamp", lambda *_: self._sync())

        # Título
        title = Gtk.Label(label=self.data.get("title", self.json_path.stem))
        title.add_css_class("title-1")
        title.set_margin_top(24)
        title.set_margin_start(32)
        title.set_margin_end(32)
        title.set_xalign(0)
        self.append(title)

        subtitle = Gtk.Label(
            label=f"Duración: {format_time(self.data.get('duration', 0))} · "
                  f"Modelo: {self.data.get('model', '?')}")
        subtitle.add_css_class("dim-label")
        subtitle.set_margin_start(32)
        subtitle.set_margin_end(32)
        subtitle.set_margin_bottom(16)
        subtitle.set_xalign(0)
        self.append(subtitle)

        # Player
        if self.media:
            self.append(self._build_player())

        # Separador
        self.append(Gtk.Separator(margin_top=8, margin_bottom=8,
                                  margin_start=32, margin_end=32))

        # Segmentos
        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        self.append(scroll)

        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self.listbox.set_margin_start(24)
        self.listbox.set_margin_end(24)
        self.listbox.set_margin_bottom(24)
        scroll.set_child(self.listbox)

        for idx, seg in enumerate(self.segments):
            row = self._build_segment_row(idx, seg)
            self.listbox.append(row)
            self._rows.append(row)

        if self.media:
            GLib.timeout_add(150, self._periodic_sync)

    # --- Player ---

    def _build_player(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_margin_start(32)
        box.set_margin_end(32)
        box.set_margin_bottom(8)

        self.play_btn = Gtk.Button(icon_name="media-playback-start-symbolic")
        self.play_btn.add_css_class("circular")
        self.play_btn.connect("clicked", self._on_play_pause)
        box.append(self.play_btn)

        self.slider = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0, self.data.get("duration", 1), 0.1)
        self.slider.set_draw_value(False)
        self.slider.set_hexpand(True)
        self.slider.set_sensitive(False)
        box.append(self.slider)

        self.time_label = Gtk.Label(label="00:00 / " + format_time(
            self.data.get("duration", 0)))
        self.time_label.add_css_class("monospace")
        box.append(self.time_label)

        # Conectar el slider para hacer seek
        self.slider.connect("change-value", self._on_seek)

        return box

    def _on_play_pause(self, *_):
        if not self.media:
            return
        if self.media.get_playing():
            self.media.pause()
            self.play_btn.set_icon_name("media-playback-start-symbolic")
        else:
            self.media.play()
            self.play_btn.set_icon_name("media-playback-pause-symbolic")

    def _on_seek(self, scale, scroll_type, value):
        if self.media:
            self.media.seek(int(value * 1_000_000))
        return False

    def _sync(self):
        if not self.media:
            return
        ts_us = self.media.get_timestamp()
        if ts_us == 0:
            return
        pos_s = ts_us / 1_000_000
        self.slider.handler_block_by_func(self._on_seek)
        self.slider.set_value(pos_s)
        self.slider.handler_unblock_by_func(self._on_seek)
        total = self.data.get("duration", 0)
        self.time_label.set_text(f"{format_time(pos_s)} / {format_time(total)}")
        self._highlight_for(pos_s)

    def _periodic_sync(self) -> bool:
        self._sync()
        return True

    def _highlight_for(self, pos_s: float):
        target = -1
        for i, seg in enumerate(self.segments):
            if seg["start"] <= pos_s < seg["end"]:
                target = i
                break
        if target != self._current_idx:
            if 0 <= self._current_idx < len(self._rows):
                self._rows[self._current_idx].remove_css_class("highlighted")
            if 0 <= target < len(self._rows):
                self._rows[target].add_css_class("highlighted")
            self._current_idx = target

    # --- Segmentos editables ---

    def _build_segment_row(self, idx: int, seg: dict) -> Gtk.Box:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.add_css_class("transcript-row")
        row.set_hexpand(True)

        ts = Gtk.Label(label=f"[{format_time(seg['start'])}]")
        ts.add_css_class("timestamp")
        ts.add_css_class("clickable")
        ts.set_cursor_from_name("pointer")
        ts.set_tooltip_text("Saltar a este punto")
        ts.set_hexpand(False)
        row.append(ts)

        # Click en el timestamp → seek
        gesture = Gtk.GestureClick()
        def _on_ts_click(_g, _n, _x, _y, s=seg):
            if self.media:
                self.media.seek(int(s["start"] * 1_000_000))
        gesture.connect("released", _on_ts_click)
        ts.add_controller(gesture)

        entry = Gtk.Entry()
        entry.add_css_class("segment-entry")
        entry.set_text(seg.get("text", ""))
        entry.set_hexpand(True)
        entry.set_has_frame(False)
        entry.connect("changed", lambda e, i=idx: self._on_text_changed(i, e.get_text()))
        row.append(entry)

        return row

    def _on_text_changed(self, idx: int, new_text: str):
        if 0 <= idx < len(self.segments):
            self.segments[idx]["text"] = new_text
            # Autoguardado silencioso
            self.data["segments"] = self.segments
            try:
                save_transcript(self.json_path, self.data)
            except Exception:
                pass
