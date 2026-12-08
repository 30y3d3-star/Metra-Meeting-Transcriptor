"""Grabación de audio vía PipeWire/PulseAudio."""
from __future__ import annotations
import shutil
import subprocess
from pathlib import Path


def list_sources() -> list[tuple[str, str, str]]:
    """Devuelve [(name, label, kind)] donde kind ∈ {'system','mic'}."""
    try:
        out = subprocess.check_output(
            ["pactl", "list", "sources"], text=True, stderr=subprocess.DEVNULL)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return []

    sources: list[tuple[str, str, str]] = []
    current: dict[str, str] = {}
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("Name:"):
            current = {"name": s[5:].strip()}
        elif s.startswith("Description:"):
            current["desc"] = s[12:].strip()
            name = current.get("name", "")
            if not name:
                current = {}
                continue
            desc = current.get("desc", name)
            is_monitor = name.endswith(".monitor")
            if is_monitor:
                sources.append((name, f"Audio del sistema — {desc}", "system"))
            else:
                sources.append((name, f"Micrófono — {desc}", "mic"))
            current = {}

    sources.sort(key=lambda s: 0 if s[2] == "system" else 1)
    return sources


class Recorder:
    def __init__(self, source: str, output: Path):
        self.source = source
        self.output = Path(output)
        self.proc: subprocess.Popen | None = None

    def start(self) -> None:
        if self.proc is not None:
            raise RuntimeError("Ya hay una grabación en curso")
        if shutil.which("pw-record"):
            cmd = ["pw-record", "--target", self.source, str(self.output)]
        elif shutil.which("parec"):
            cmd = ["parec", "--device", self.source,
                   "--file-format=wav", str(self.output)]
        else:
            raise RuntimeError("Ni 'pw-record' ni 'parec' están disponibles")
        self.proc = subprocess.Popen(
            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def stop(self) -> Path:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.proc = None
        return self.output
