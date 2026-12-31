"""Opt-in Hyprland application profile suggestions, deliberately host-only.

No mouse calls, no process launch, no injection, no network. Only the focused
app class is sampled from the selected local compositor socket. Titles and
other window properties are discarded. Profiles remain in the local editor;
the existing explicit per-field Apply action is the only write path.
"""
from __future__ import annotations

import json
import os
import re
import socket
import stat
import struct
import tempfile
import threading
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from studio_model import profile_path, validname

MAX_BINDINGS = 128
MAX_CONFIG = 65536
MAX_REPLY = 65536
INTERVAL = 1.0
DEBOUNCE = 1.4
SELF_CLASSES = frozenset((
    'io.github.MrQuster.AJ159Studio',
    'io.github.MrQuster.AJ159StudioDemo',
    'AJ159 Studio', 'aj159-studio', 'aj159_studio.py',
))


class FocusUnavailable(RuntimeError):
    pass


def checked_class(value: str) -> str:
    if (not isinstance(value, str) or not value or value != value.strip()
            or len(value) > 128
            or any(unicodedata.category(c).startswith('C') for c in value)):
        raise ValueError('Укажи точный класс приложения (1–128 печатных знаков).')
    return value


def validate_binding(class_name, profile, enabled=False):
    class_name = checked_class(class_name)
    if class_name in SELF_CLASSES:
        raise ValueError('AJ159 Studio нельзя привязать к своему профилю.')
    profile = validname(profile)
    if any(unicodedata.category(c).startswith('C') for c in profile):
        raise ValueError('Недопустимое имя профиля.')
    if type(enabled) is not bool:
        raise ValueError('Ожидается явный выбор вкл./выкл. для привязки.')
    return class_name, {'profile': profile, 'enabled': enabled}


def validate_bindings(bindings):
    if not isinstance(bindings, dict) or len(bindings) > MAX_BINDINGS:
        raise ValueError('Не более 128 привязок приложений.')
    out = {}
    for app, row in bindings.items():
        if not isinstance(row, dict) or set(row) != {'profile', 'enabled'}:
            raise ValueError('Неизвестный формат привязки.')
        k, v = validate_binding(app, row['profile'], row['enabled'])
        out[k] = v
    return out


def bindings_path():
    return profile_path().parent / 'app-profiles.json'


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Повторяющийся ключ в JSON.')
        result[key] = value
    return result


def load_bindings(path=None):
    path = Path(path) if path is not None else bindings_path()
    if not path.exists():
        return {}
    if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_CONFIG:
        raise ValueError('Неподдерживаемый файл привязок.')
    with path.open('rb') as file:
        raw = file.read(MAX_CONFIG + 1)
    if len(raw) > MAX_CONFIG:
        raise ValueError('Файл привязок слишком большой.')
    d = json.loads(raw, object_pairs_hook=_unique_object)
    if (not isinstance(d, dict) or set(d) != {'schema', 'bindings'}
            or type(d.get('schema')) is not int or d['schema'] != 1):
        raise ValueError('Неизвестная версия формата привязок.')
    return validate_bindings(d['bindings'])


def save_bindings(bindings, path=None):
    path = Path(path) if path is not None else bindings_path()
    bindings = validate_bindings(bindings)
    payload = json.dumps({'schema': 1, 'bindings': bindings},
                         ensure_ascii=False, indent=2).encode('utf-8')
    if len(payload) > MAX_CONFIG:
        raise ValueError('Файл привязок слишком большой.')
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError('Файл привязок является ссылкой; не заменяем его.')
    fd, temp = tempfile.mkstemp(prefix='.app-profiles-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as file:
            file.write(payload)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return bindings


def parse_focus(raw: bytes) -> str | None:
    """Extract only exact app class. A valid empty object means no focused app."""
    if len(raw) > MAX_REPLY:
        raise FocusUnavailable('Слишком большой ответ Hyprland.')
    try:
        data = json.loads(raw, object_pairs_hook=_unique_object)
        if not isinstance(data, dict):
            raise ValueError('Неподдерживаемый ответ.')
        if not data or data.get('class') == '':
            return None
        return checked_class(data['class'])
    except (UnicodeError, ValueError, TypeError, KeyError, RecursionError):
        raise FocusUnavailable('Не удалось определить класс приложения Hyprland.') from None


def _socket_path():
    # Only the current non-root session. No scanning /tmp or other sessions.
    uid = os.getuid()
    signature = os.environ.get('HYPRLAND_INSTANCE_SIGNATURE', '')
    runtime = os.environ.get('XDG_RUNTIME_DIR', '')
    if (uid == 0 or not os.path.isabs(runtime) or not re.fullmatch(
            r'[A-Za-z0-9_.-]{1,160}', signature) or signature in ('.', '..')):
        raise FocusUnavailable('Этот сеанс Hyprland недоступен.')
    root = Path(runtime)
    try:
        for directory in (root, root / 'hypr', root / 'hypr' / signature):
            st = directory.lstat()
            if (not stat.S_ISDIR(st.st_mode) or st.st_uid != uid
                    or st.st_mode & 0o022):
                raise FocusUnavailable('Каталог сеанса принадлежит другому пользователю или недоверенный.')
        path = directory / '.socket.sock'
        st = path.lstat()
        if not stat.S_ISSOCK(st.st_mode) or st.st_uid != uid:
            raise FocusUnavailable('Не найден доверенный сокет текущего сеанса.')
        return path
    except OSError:
        raise FocusUnavailable('Сокет текущего сеанса Hyprland не найден.') from None


def read_focused_class() -> str | None:
    """Fixed, read-only Hyprland request with time/size limits and peer UID check.

    Equivalent to hyprctl -j activewindow. Never dispatch, evaluate or use the
    returned class/title as command syntax. No credentials or window data leave
    this process.
    """
    path = _socket_path()
    deadline = time.monotonic() + 0.65

    def remaining():
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError('deadline')
        return seconds

    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(remaining())
            sock.connect(str(path))
            _, uid, _ = struct.unpack('3i', sock.getsockopt(
                socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i')))
            if uid != os.getuid():
                raise FocusUnavailable('Сокет Hyprland принадлежит другому пользователю.')
            sock.settimeout(remaining())
            sock.sendall(b'j/activewindow')
            chunks = bytearray()
            while True:
                sock.settimeout(remaining())
                part = sock.recv(min(4096, MAX_REPLY + 1 - len(chunks)))
                if not part:
                    break
                chunks.extend(part)
                if len(chunks) > MAX_REPLY:
                    raise FocusUnavailable('Слишком большой ответ Hyprland.')
        return parse_focus(bytes(chunks))
    except (OSError, OverflowError, struct.error):
        raise FocusUnavailable('Не удалось прочитать текущий класс Hyprland.') from None


@dataclass(frozen=True)
class FocusState:
    enabled: bool
    status: str
    app_class: str | None = None
    profile: str | None = None
    detail: str = ''
    retained: bool = False


_DISABLED = FocusState(False, 'disabled', detail='Автоподбор выключен. Никакие приложения не отслеживаются.')


class FocusMatcher:
    """Pure, debounced exact-class matcher. No I/O or hardware capabilities."""

    def __init__(self, bindings, *, debounce=DEBOUNCE):
        if not 0.5 <= debounce <= 10:
            raise ValueError('Некорректная задержка.')
        self.bindings = validate_bindings(bindings)
        self.debounce = debounce
        self.pending = None
        self.since = None
        self.last = FocusState(True, 'waiting', detail='Ожидается класс приложения…')

    def observe(self, app_class, now) -> FocusState:
        if app_class is not None:
            app_class = checked_class(app_class)
        if app_class in SELF_CLASSES:
            self.pending = self.since = None
            if self.last.status == 'matched':
                self.last = FocusState(True, 'matched', self.last.app_class,
                                       self.last.profile, 'Последнее совпадение до открытия Studio; только черновик.', True)
            elif self.last.status != 'unavailable':
                self.last = FocusState(True, 'waiting', detail='Переключись из Studio в нужное приложение.')
            return self.last

        # Unmapped or changed application immediately invalidates any old
        # suggestion. Only a stable matching app is eligible.
        if self.since is None or self.pending != app_class or now < self.since:
            self.pending, self.since = app_class, now
        if now - self.since < self.debounce:
            self.last = FocusState(True, 'waiting', app_class, detail='Проверяется устойчивое совпадение…')
            return self.last
        binding = self.bindings.get(app_class)
        if binding is None or not binding['enabled']:
            self.last = FocusState(True, 'no_match', app_class, detail='Для приложения нет включённой привязки.')
        else:
            self.last = FocusState(True, 'matched', app_class, binding['profile'],
                                   'Подобран локальный профиль. На мышь ничего не отправлено.')
        return self.last

    def unavailable(self, reason='Недоступен текущий сеанс Hyprland.'):
        self.pending = self.since = None
        self.last = FocusState(True, 'unavailable', detail=reason)
        return self.last


class AutoProfileMonitor:
    """Session-only loop. Enabled only by explicit user action.

    GUI reads immutable snapshots; no GTK dependency or callback runs from the
    background worker. configure/disable invalidate in-flight samples by generation.
    """

    def __init__(self, *, reader: Callable[[], str | None] = read_focused_class,
                 interval: float = INTERVAL, debounce: float = DEBOUNCE):
        if not 0.1 <= interval <= 10:
            raise ValueError('Некорректный интервал опроса.')
        self._reader = reader
        self._interval = interval
        self._debounce = debounce
        self._lock = threading.Lock()
        self._thread = None
        self._stop = None
        self._generation = 0
        self._matcher = FocusMatcher({}, debounce=debounce)
        self._state = _DISABLED

    def configure(self, bindings):
        checked = validate_bindings(bindings)
        with self._lock:
            if self._matcher.bindings == checked:
                return
            self._generation += 1
            self._matcher = FocusMatcher(checked, debounce=self._debounce)
            if self._state.enabled:
                self._state = self._matcher.last

    def enable(self, bindings):
        self.configure(bindings)
        with self._lock:
            if self._state.enabled:
                return
            if self._thread is not None and self._thread.is_alive():
                raise RuntimeError('Предыдущий опрос ещё завершает работу.')
            self._generation += 1
            self._matcher = FocusMatcher(self._matcher.bindings, debounce=self._debounce)
            self._state = self._matcher.last
            stop = threading.Event()
            self._stop = stop
            self._thread = threading.Thread(target=self._loop, args=(stop,),
                                            name='aj159-focus', daemon=True)
            self._thread.start()

    def _loop(self, stop):
        while not stop.is_set():
            with self._lock:
                generation = self._generation
                if not self._state.enabled:
                    return
            try:
                app = self._reader()
                # Validate sample even for a test or custom reader.
                if app is not None:
                    checked_class(app)
                error = None
            except Exception:
                # Do not expose compositor response content or window titles.
                app = None
                error = 'Не удалось определить активное приложение Hyprland.'
            with self._lock:
                if (not stop.is_set() and self._state.enabled
                        and generation == self._generation):
                    self._state = (self._matcher.unavailable(error) if error
                                   else self._matcher.observe(app, time.monotonic()))
            stop.wait(self._interval)

    def snapshot(self) -> FocusState:
        with self._lock:
            return self._state

    def disable(self):
        with self._lock:
            self._generation += 1
            self._state = _DISABLED
            if self._stop is not None:
                self._stop.set()
            worker = self._thread
        if worker is not None and worker is not threading.current_thread():
            # Production reader has a 0.65-second total IO deadline. No GUI
            # callback can run from the worker during shutdown.
            worker.join(timeout=0.9)
        with self._lock:
            if self._thread is worker and (worker is None or not worker.is_alive()):
                self._thread = None
                self._stop = None
