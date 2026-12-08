"""Compatibility tests for pywhispercpp's changing transcribe keyword API."""
from types import ModuleType, SimpleNamespace
import sys

import pytest

from transcribe import engine


class Segment:
    start = 0.0
    end = 1.25
    text = " hello "


def run_with_model(monkeypatch, model):
    """Install a tiny fake pywhispercpp module and run the public engine API."""
    package = ModuleType("pywhispercpp")
    package.__path__ = []
    model_module = ModuleType("pywhispercpp.model")
    model_module.Model = lambda *args, **kwargs: model
    monkeypatch.setitem(sys.modules, "pywhispercpp", package)
    monkeypatch.setitem(sys.modules, "pywhispercpp.model", model_module)
    monkeypatch.setattr(engine, "find_model", lambda name: "/tmp/model.bin")
    return engine.transcribe_audio("audio.wav", language="es")


def test_transcribe_uses_language_keyword_when_supported(monkeypatch):
    calls = []

    class Model:
        def transcribe(self, audio, language=None):
            calls.append((audio, language))
            return [Segment()]

    segments, duration = run_with_model(monkeypatch, Model())

    assert calls == [("audio.wav", "es")]
    assert segments == [{"start": 0.0, "end": 1.25, "text": "hello"}]
    assert duration == 1.25


def test_transcribe_tries_lang_alias_when_language_is_unsupported(monkeypatch):
    calls = []

    class Model:
        def transcribe(self, audio, **kwargs):
            calls.append(kwargs)
            if "language" in kwargs:
                raise TypeError("unexpected keyword argument 'language'")
            assert kwargs == {"lang": "es"}
            return [Segment()]

    run_with_model(monkeypatch, Model())

    assert calls == [{"language": "es"}, {"lang": "es"}]


def test_transcribe_falls_back_to_auto_detection_if_language_keywords_unsupported(
    monkeypatch, caplog
):
    calls = []

    class Model:
        def transcribe(self, audio, **kwargs):
            calls.append(kwargs)
            if kwargs:
                key = next(iter(kwargs))
                raise TypeError(f"unexpected keyword argument '{key}'")
            return [Segment()]

    run_with_model(monkeypatch, Model())

    assert calls == [{"language": "es"}, {"lang": "es"}, {}]
    assert "detección automática" in caplog.text


def test_transcribe_does_not_hide_unrelated_type_error(monkeypatch):
    class Model:
        def transcribe(self, audio, **kwargs):
            raise TypeError("internal decoding failure")

    with pytest.raises(TypeError, match="internal decoding failure"):
        run_with_model(monkeypatch, Model())
