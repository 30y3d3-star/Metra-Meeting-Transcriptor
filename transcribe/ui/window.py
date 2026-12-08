"""Ventana principal con navegación lateral + stack de contenidos."""
from __future__ import annotations
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib

from .library import LibraryView
from .transcribe_view import TranscribeView
from .reader_view import ReaderView


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.set_default_size(1150, 750)
        self.set_title("Metra")

        # Raíz
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_content(root)

        header = Adw.HeaderBar()
        root.append(header)

        # Split view
        self.split = Adw.NavigationSplitView()
        self.split.set_min_sidebar_width(260)
        self.split.set_max_sidebar_width(340)
        self.split.set_vexpand(True)
        root.append(self.split)

        # Directorio de transcripciones: <repo>/transcriptions
        package_root = Path(__file__).resolve().parent.parent.parent
        self.transcripts_dir = package_root / "transcriptions"
        self.transcripts_dir.mkdir(parents=True, exist_ok=True)

        # Sidebar
        sidebar_page = Adw.NavigationPage(title="Transcripciones")
        self.library = LibraryView(
            self.transcripts_dir,
            on_select=self._open_transcript,
            on_new=self._show_transcribe,
        )
        sidebar_page.set_child(self.library)
        self.split.set_sidebar(sidebar_page)

        # Contenido
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self._build_welcome(), "welcome")
        self.stack.add_named(TranscribeView(on_complete=self._on_transcription_done),
                             "transcribe")
        content_page = Adw.NavigationPage(title="Metra")
        content_page.set_child(self.stack)
        self.split.set_content(content_page)
        self.stack.set_visible_child_name("welcome")

    # --- Vistas ---

    def _build_welcome(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)

        icon = Gtk.Image.new_from_icon_name("audio-input-microphone-symbolic")
        icon.set_pixel_size(72)
        icon.add_css_class("dim-label")
        box.append(icon)

        title = Gtk.Label(label="Bienvenido a Metra")
        title.add_css_class("title-1")
        box.append(title)

        sub = Gtk.Label(
            label="Graba una reunión o elige un archivo de audio para empezar.")
        sub.add_css_class("dim-label")
        box.append(sub)

        btn = Gtk.Button(label="Nueva transcripción")
        btn.add_css_class("suggested-action")
        btn.add_css_class("pill")
        btn.set_margin_top(20)
        btn.set_halign(Gtk.Align.CENTER)
        btn.connect("clicked", lambda *_: self._show_transcribe())
        box.append(btn)

        return box

    # --- Handlers ---

    def _show_transcribe(self):
        self.stack.set_visible_child_name("transcribe")

    def _open_transcript(self, json_path: Path):
        # Reemplaza el reader actual si existe
        for i in range(self.stack.get_pages().get_n_items()):
            name = self.stack.get_pages().get_item(i).get_name()
            if name == "reader":
                self.stack.remove(self.stack.get_child_by_name("reader"))
                break
        reader = ReaderView(json_path)
        self.stack.add_named(reader, "reader")
        self.stack.set_visible_child_name("reader")

    def _on_transcription_done(self, json_path: Path):
        self.library.reload()
        self._open_transcript(json_path)
