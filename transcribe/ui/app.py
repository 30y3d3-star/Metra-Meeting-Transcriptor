"""Aplicación GTK4 + Libadwaita."""
from __future__ import annotations
import sys
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, Gdk, Gio

from .window import MainWindow


class TranscriberApp(Adw.Application):
    def __init__(self):
        super().__init__(
            application_id="io.github.Metra.OfflineMeetingTranscriptor",
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )
        self._load_css()

    def _load_css(self):
        css_path = Path(__file__).with_name("style.css")
        if not css_path.exists():
            return
        provider = Gtk.CssProvider()
        provider.load_from_path(str(css_path))
        display = Gdk.Display.get_default()
        if display:
            Gtk.StyleContext.add_provider_for_display(
                display, provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def do_activate(self):
        win = self.get_active_window() or MainWindow(application=self)
        win.present()


def main(argv=None):
    return TranscriberApp().run(argv or sys.argv)
