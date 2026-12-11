"""The window's opt-in check for a new version: GitHub's latest release, asked at most once a day. Nothing is sent
but the request itself (its User-Agent names ungrave's version). A development build (a version with `dev`, or
unknown) never checks. No Qt here: the window runs `fetch_latest` in a thread and shows the result."""
import json
import pathlib
import re
import sys
import urllib.request

RELEASES_API = 'https://api.github.com/repos/jhenin/ungrave/releases/latest'
DOWNLOAD_PAGE = 'https://jhenin.github.io/ungrave/'
ISSUES = 'https://github.com/jhenin/ungrave/issues'
DAY = 24 * 3600


def current():
    from .. import __version__
    return __version__


def parse(v):
    """(X, Y, Z) of a release version 'X.Y.Z' (a leading 'v' allowed), else None (a development or unknown build)."""
    m = re.fullmatch(r'v?(\d+)\.(\d+)(?:\.(\d+))?', (v or '').strip())
    return tuple(int(g or 0) for g in m.groups()) if m else None


def newer(latest, version=None):
    """True when `latest` is a release after `version` (default: this one); never for a development build."""
    a, b = parse(latest), parse(current() if version is None else version)
    return a is not None and b is not None and a > b


def can_check(version=None):
    """A release build checks; a development checkout doesn't."""
    return parse(current() if version is None else version) is not None


def due(settings, now):
    """The check is on (the user said yes) and the last one is a day old."""
    return settings.get('update_check') is True and now - settings.get('update_last', 0) >= DAY


def fetch_latest(timeout=5):
    """The version of GitHub's latest release ('0.6.0'), or None (offline, rate limit, an unexpected answer)."""
    req = urllib.request.Request(RELEASES_API, headers={'User-Agent': f'ungrave/{current()}',
                                                        'Accept': 'application/vnd.github+json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            tag = json.loads(r.read().decode('utf-8')).get('tag_name')
    except Exception:
        return None
    return tag.lstrip('v') if isinstance(tag, str) and parse(tag) else None


def how_to_update():
    """('url', page) for the downloadable app, else ('command', what to run) for a Python install."""
    if getattr(sys, 'frozen', False):
        return 'url', DOWNLOAD_PAGE
    prefix = pathlib.Path(sys.prefix).as_posix()
    if '/uv/tools/' in prefix:
        return 'command', 'uv tool upgrade ungrave'
    if '/uv/archive-' in prefix or '/uv/environments-' in prefix:
        return 'command', 'uvx ungrave@latest'
    return 'command', 'pip install --upgrade ungrave'
