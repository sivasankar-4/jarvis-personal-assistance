"""Bounded clarification state, separate from conversation and authorization."""
import re
import time

pending = None


def meaningful(text):
    return isinstance(text, str) and any(c.isalnum() for c in text)


def conversation(text):
    text = text.lower().strip(' .,!?:;')
    if text in {'bye', 'goodbye', 'bye bye'}:
        return "I'll be here if you need me."
    if text in {'hello', 'hi', 'hey', 'hello jarvis', 'hi jarvis'}:
        return 'Hello!'
    if text in {'thank you', 'thanks', 'thanks jarvis', 'thank you jarvis'}:
        return "You're welcome."
    return None


def unsolicited_signoff(text, answer):
    """Guard a freestanding model sign-off using only this turn."""
    if re.search(r"\b(?:bye|goodbye|farewell|sign off|see you|good night)\b", text, re.I):
        return False
    return bool(re.fullmatch(r"(?:bye(?: bye)?|goodbye|see you(?: later)?|farewell)"
                             r"(?:,? (?:sir|boss))?[.! ]*", answer.strip(), re.I))


def youtube_intent(text):
    """Return a semantic operation, never silently downgrade latest to navigation."""
    text = re.sub(r'^(?:please\s+|(?:can|could|would) you\s+)', '', text.strip(), flags=re.I).rstrip('.!?')
    if re.fullmatch(r'(?:open|launch|start|visit) (?:youtube|you tube|your tube)', text, re.I):
        return ('navigate', '')
    if re.search(r'\b(?:latest|newest|recent|trending)\b', text, re.I) and re.search(r'\b(?:youtube|videos?|uploads?)\b', text, re.I):
        return ('trending' if re.search(r'\btrending\b', text, re.I) else 'latest', '')
    match = re.fullmatch(r'(?:open youtube and )?(?:search(?: for)?|find(?: me)?(?: for)?|play)\s+(.+?)(?: on youtube)?', text, re.I)
    if match and 'youtube' in text.lower():
        query = match[1].strip()
        return ('play' if re.search(r'\bplay\b', text, re.I) else 'search', query)
    return None


def route(text, execute):
    global pending
    now = time.monotonic()
    if pending and now >= pending['expires']:
        pending = None
    social = conversation(text)
    if social:
        pending = None
        return social
    normalized = text.lower().strip(' .!?')
    explicit_tab = re.fullmatch(r'open (https?://\S+) in a new tab', text.strip().rstrip('.!?'), re.I)
    if explicit_tab:
        # The browser session has one page target (file 74 D3): the URL opens
        # in the current tab; multi-tab is out of scope.
        pending = None
        return execute('browser_open', {'url': explicit_tab[1]}).message
    if re.match(r'^(?:why did you|what did you|did you)\b.*\b(?:tab|video|open|play|browser)\b', normalized):
        pending = None
        import jarvis_browser
        return jarvis_browser.explain_last_action()
    first_video = re.fullmatch(r'(play|open) (?:the )?first video(?: in (?:a )?(new|this) tab)?', normalized)
    correction = re.fullmatch(r'(play|open) it(?: in (?:a )?(new|this) tab)?(?: instead)?', normalized)
    if first_video or correction:
        # 'first video' / 'play it' clicks the first result on the current
        # results page and verifies playback (CDP play_first_result path).
        pending = None
        return execute('play_youtube', {'query': 'first'}).message
    if text.lower().strip(' .!?') in {'cancel', 'stop', 'never mind', 'cancel task'}:
        had_pending = pending is not None
        pending = None
        return 'Cancelled that clarification; no browser action was taken.' if had_pending else None
    if pending and normalized in {'ordinary search', 'normal search', 'a normal search', 'an ordinary search'}:
        pending = {'operation': 'search', 'original': pending['original'], 'expires': now + 60}
        return 'What should I search YouTube for?'
    intent = youtube_intent(text)
    if intent:
        original = pending['original'] if pending and intent[0] in {'latest', 'trending'} else text
        pending = None
        operation, query = intent
        if operation in {'latest', 'trending'}:
            pending = {'original': original, 'operation': operation, 'expires': now + 60}
            return ('Do you mean newest uploads from a channel or topic, or trending videos? '
                    'I cannot currently verify upload order or trending rankings. '
                    'You can ask for a normal YouTube search instead.')
        if re.match(r'^open youtube and (?:search|play)\b', text, re.I):
            return None  # preserve the existing validated multi-step task path
        tool, args = ('browser_open', {'url': 'https://www.youtube.com'}) if operation == 'navigate' else (
            'play_youtube' if operation == 'play' else 'search_youtube', {'query': query})
        return execute(tool, args).message
    if pending:
        if re.match(r'^(?:search|find)\b', text, re.I):
            query = re.sub(r'^(?:search(?: for)?|find(?: me)?)\s+', '', text, flags=re.I)
            pending = None
            return execute('search_youtube', {'query': query}).message
        if not re.match(r'^(?:what|how|why|when|where|who|open|launch|close|read|write|type|click|run|explain|tell|play|show|cancel|stop)\b', text, re.I):
            operation = pending['operation']
            pending = None
            if operation == 'search' and normalized not in {'yes', 'no', 'okay', 'ok'}:
                return execute('search_youtube', {'query': text}).message
            return 'No browser action was taken. You can make a new request whenever you are ready.'
        pending = None  # unrelated request supersedes clarification
    return None
