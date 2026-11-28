import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import jarvis_brain as brain
import jarvis_intents as intents
import jarvis_policy as policy
import jarvis_voice as voice
from jarvis_windows import ToolResult


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(intents, 'pending', None)
    monkeypatch.setattr(brain, '_history', [])
    monkeypatch.setattr(voice, '_recognized_ids', set())
    policy.clear_pending_approval()
    yield
    policy.clear_pending_approval()


@pytest.fixture
def dispatch(monkeypatch):
    execute = Mock(return_value=ToolResult(True, 'Search dispatched.'))
    monkeypatch.setattr(brain.jarvis_tools, 'execute_tool', execute)
    return execute


def test_find_latest_then_hello_clears_clarification_without_search(dispatch):
    original = 'Open YouTube and find me the latest'
    assert 'newest uploads' in brain.think(original)
    assert brain.think('Hello') == 'Hello!'
    assert intents.pending is None
    dispatch.assert_not_called()


def test_latest_videos_does_not_downgrade_to_homepage(dispatch):
    assert 'cannot currently verify' in brain.think('Show me the latest videos')
    assert intents.pending['operation'] == 'latest'
    dispatch.assert_not_called()


def test_thanks_and_silence_cannot_replay_browser_action(dispatch):
    brain.think('Search for cats on YouTube')
    dispatch.assert_called_once_with('search_youtube', {'query': 'cats'})
    assert brain.think('Thank you') == "You're welcome."
    for text in ['', ' ', '.', '...', '!?']:
        assert brain.think(text) == ''
        assert voice.handle_recognized_text(text) == ''
    assert dispatch.call_count == 1


def test_consecutive_distinct_commands(dispatch):
    brain.think('Open YouTube')
    brain.think('Find me cats on YouTube')
    assert [call.args for call in dispatch.call_args_list] == [
        ('open_website', {'url': 'https://www.youtube.com'}),
        ('search_youtube', {'query': 'cats'})]


def test_clarification_answer_and_completion(dispatch):
    brain.think('Show me the latest videos')
    assert 'What should I search' in brain.think('ordinary search')
    brain.think('astronomy')
    dispatch.assert_called_once_with('search_youtube', {'query': 'astronomy'})
    assert intents.pending is None


def test_clarification_expiry_and_cancel(dispatch, monkeypatch):
    brain.think('Show me trending videos')
    assert intents.pending['operation'] == 'trending'
    intents.pending['expires'] = 0
    brain.think('hello')
    assert intents.pending is None
    brain.think('Show me latest videos')
    brain.think('cancel')
    assert intents.pending is None
    dispatch.assert_not_called()


def test_duplicate_capture_identity_but_not_repeated_words():
    think, speak = Mock(return_value='done'), Mock()
    for identity in ['capture1', 'capture1', 'capture2']:
        voice.handle_recognized_text('open youtube', think, speak, utterance_id=identity)
    assert think.call_count == speak.call_count == 2


@pytest.mark.parametrize('confidence', [0, 0.2, float('nan'), -1])
def test_low_confidence_never_reaches_reasoning(confidence):
    think = Mock()
    assert voice.handle_recognized_text('open youtube', think, Mock(), confidence=confidence) == ''
    think.assert_not_called()


def test_google_low_confidence():
    assert voice._google_text({'alternative': [{'transcript': 'open youtube', 'confidence': .1}]}) == ''


def test_whisper_silence_probability(monkeypatch):
    result = SimpleNamespace(text='open youtube', segments=[{'no_speech_prob': .9}])
    client = Mock()
    client.audio.transcriptions.create.return_value = result
    monkeypatch.setattr(voice, '_stt_client', lambda: client)
    recognizer = Mock()
    assert voice.transcribe_audio(recognizer, Mock()) == ''
    recognizer.recognize_google.assert_not_called()


def test_turn_response_order():
    entered, release = threading.Event(), threading.Event()
    order = []
    def think(text):
        order.append(('think', text))
        if text == 'first':
            entered.set()
            assert release.wait(3)
        return text
    def speak(text):
        order.append(('speak', text))
    first = threading.Thread(target=voice.handle_recognized_text, args=('first', think, speak))
    second = threading.Thread(target=voice.handle_recognized_text, args=('hello', think, speak))
    first.start()
    assert entered.wait(3)
    second.start()
    release.set()
    first.join(3)
    second.join(3)
    assert order == [('think', 'first'), ('speak', 'first'), ('think', 'hello'), ('speak', 'hello')]


def test_model_duplicate_calls_and_uncertain_dispatch_not_retried(dispatch):
    call = SimpleNamespace(function=SimpleNamespace(name='browser_action', arguments='{}'))
    brain._execute_tool_calls([call, call])
    assert dispatch.call_count == 1
    dispatch.side_effect = RuntimeError('effect may have happened')
    assert 'not automatically repeat' in brain._execute_tool_calls([call, call])
    assert dispatch.call_count == 2


def test_ambiguous_model_turn_cannot_use_old_tool(monkeypatch):
    client = Mock()
    client.chat.completions.create.return_value = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='Please clarify.'))])
    monkeypatch.setattr(brain, '_client', client)
    brain._request_with_tools('test', [{'role': 'user', 'content': 'that one'}])
    assert 'tools' not in client.chat.completions.create.call_args.kwargs


def test_cancelled_cloud_speech_cannot_play_after_next_turn(monkeypatch):
    client, playback = Mock(), Mock()
    monkeypatch.setattr(voice, '_tts_client', lambda: client)
    monkeypatch.setattr(voice, '_play_wav', playback)
    monkeypatch.setattr(voice, '_stop_epoch', 0)
    voice._stop_event.clear()
    def late_response(**kwargs):
        voice._stop_epoch += 1
        voice._stop_event.clear()  # a new utterance has already started
        return b'late audio'
    client.audio.speech.create.side_effect = late_response
    assert voice._speak_with_orpheus('old clarification')
    playback.assert_not_called()


def test_uncertain_tool_is_not_retried_on_another_model(monkeypatch, dispatch):
    call = SimpleNamespace(function=SimpleNamespace(name='browser_action', arguments='{}'))
    client = Mock()
    client.chat.completions.create.return_value = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='', tool_calls=[call, call]))])
    monkeypatch.setattr(brain, '_client', client)
    dispatch.side_effect = RuntimeError('uncertain')
    result = brain._request_with_tools('model', [{'role': 'user', 'content': 'open browser'}])
    assert 'uncertain' in result
    assert dispatch.call_count == 1
