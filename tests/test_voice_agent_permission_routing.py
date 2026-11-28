import pytest

import jarvis_voice as voice


@pytest.mark.parametrize("transcript", [
    "Hey Jarvis, handle all unattended projects. Yes!",
    "Commissions. Your task is to just click allow once enter.",
    "Claude cord",
    "Whenever a notification appeared on my desktop, just click that notification and give a permission,",
    "So whenever a popup appears on my desktop, like from cloudboard, addigravity or copalette, "
    "they ask me for the permissions to read the project or anything. Your task is to just click "
    "on give a permission like hello once, now you see the notification on my desktop.",
])
def test_recorded_permission_requests_get_local_guidance(transcript):
    spoken = []
    response = voice.handle_recognized_text(
        transcript, think_fn=lambda _: pytest.fail("unexpected model dispatch"), speak_fn=spoken.append)
    assert spoken == [response]
    assert "allow unattended project reads" in response
    assert "coordinates" not in response


def test_open_project_question_keeps_normal_routing():
    assert voice._approval_guidance("Can you explain this unattended project?") is None


def test_mmm_after_permission_request_is_silent():
    spoken = []
    def unexpected_model_call(command):
        pytest.fail(f"unexpected model dispatch: {command}")

    voice.handle_recognized_text("Click Allow once", think_fn=unexpected_model_call, speak_fn=spoken.append)
    assert voice.handle_recognized_text("Mmm.", think_fn=unexpected_model_call, speak_fn=spoken.append) == ""
    assert len(spoken) == 1
