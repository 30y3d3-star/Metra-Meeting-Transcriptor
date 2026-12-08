"""Sidebar con la lista de transcripciones guardadas."""
from __future__ import annotations
from pathlib import Path
from typing import Callable

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw

from .utils import list_transcripts


class LibraryView(Gtk.Box):
    def __init__(self, transcripts_dir: Path,
                 on_select: Callable[[Path], None],
                 on_new: Callable[[], None]):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.transcripts_dir = transcripts_dir
        self.on_select = on_select
        self.on_new = on_new

        # Botón "Nueva transcripción"
        new_btn = Gtk.Button(label="Nueva transcripción")
        new_btn.add_css_class("suggested-action")
        new_btn.add_css_class("pill")
        new_btn.set_margin_top(8)
        new_btn.set_margin_bottom(8)
        new_btn.set_margin_start(8)
        new_btn.set_margin_end(8)
        new_btn.connect("clicked", lambda *_: self.on_new())
        self.append(new_btn)

        # Lista
        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.append(scroll)

        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.add_css_class("navigation-sidebar")
        self.listbox.connect("row-selected", self._on_row_selected)
        scroll.set_child(self.listbox)

        self._rows: dict[Path, Gtk.ListBoxRow] = {}
        self.reload()

    def reload(self):
        for row in list(self._rows.values()):
            self.listbox.remove(row)
        self._rows.clear()
        for json_path in list_transcripts(self.transcripts_dir):
            row = self._build_row(json_path)
            self.listbox.append(row)
            self._rows[json_path] = row

    def _build_row(self, json_path: Path) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_margin_top(8)
        box.set_margin_bottom(8)
        box.set_margin_start(10)
        box.set_margin_end(10)

        title = Gtk.Label(label=json_path.stem.replace("_transcript", ""))
        title.set_xalign(0)
        title.add_css_class("heading")
        title.set_ellipsize(3)
        box.append(title)

        meta = Gtk.Label(label=json_path.name)
        meta.set_xalign(0)
        meta.add_css_class("caption")
        meta.add_css_class("dim-label")
        meta.set_ellipsize(3)
        box.append(meta)

        row.set_child(box)
        return row

    def _on_row_selected(self, _listbox, row):
        if row is None:
            return
        for path, r in self._rows.items():
            if r is row:
                self.on_select(path)
                return
