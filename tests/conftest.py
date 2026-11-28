"""Unit tests must not inspect the user's live desktop implicitly."""

import pytest

import jarvis_uia


@pytest.fixture(autouse=True)
def explicit_speech_test_backend(request, monkeypatch):
    """Local playback mocks must not select a configured cloud speech service."""
    module = request.node.module.__name__
    if module.startswith("test_jarvis_voice"):
        monkeypatch.setenv("JARVIS_TTS_ENGINE", "local")
    elif module == "test_jarvis_tts_orpheus":
        monkeypatch.setenv("JARVIS_TTS_ENGINE", "orpheus")


@pytest.fixture(autouse=True)
def isolated_uia_backend(monkeypatch):
    """Adapter tests install explicit fake desktops; vision tests use fallback.

    This patches only the external backend factory, not adapter matching,
    snapshot validation, policy, or native-effect guards. Tests exercising UIA
    must provide their own backend double (as the adapter tests already do).
    """
    def unavailable():
        raise RuntimeError("Unit tests require an explicit UI Automation backend double")

    monkeypatch.setattr(jarvis_uia, "_get_desktop", unavailable)
