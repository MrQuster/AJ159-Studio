"""Private, optional local media library for AJ159 Studio.

Nothing here performs HID I/O, downloads media, scans the user's media folders
or modifies a selected original. Originals are copied byte-for-byte on import;
previews use the existing dock decoder, not a second animation algorithm.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import importlib
import io
import json
import os
import re
import stat
import sys
import tempfile
import unicodedata
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path


MAX_FILE = 32 << 20             # Same as the dock decoder's local input limit.
MAX_LIBRARY_BYTES = 1 << 30    # Payload quota; no automatic eviction.
MAX_ITEMS = 256
MAX_META = 16 << 10
MAX_THUMB = 256 << 10
_EXTS = {"GIF": ".gif", "PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp", "BMP": ".bmp"}
_ID = re.compile(r"[0-9a-f]{64}\Z")


class MediaLibraryError(ValueError):
    """User-displayable local library error."""


@dataclass(frozen=True, slots=True)
class MediaItem:
    id: str
    name: str
    format: str
    width: int
    height: int
    frames: int
    size_bytes: int
    favorite: bool
    created_at: str

    @property
    def animated(self):
        return self.frames > 1


def _fail(text):
    raise MediaLibraryError(text)


def _valid_id(item_id):
    if not isinstance(item_id, str) or not _ID.fullmatch(item_id):
        _fail("Некорректный идентификатор медиа.")
    return item_id


def _unsafe_name_char(c):
    return (c in "/\\\x00" or unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp")
            or c in "\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


def _label(name):
    if not isinstance(name, str):
        _fail("Название должно быть текстом.")
    name = unicodedata.normalize("NFC", name.strip())
    if not name or len(name) > 120 or name in (".", ".."):
        _fail("Укажи название от 1 до 120 символов.")
    if any(_unsafe_name_char(c) for c in name):
        _fail("Название не может содержать путь или управляющие символы.")
    return name


def _source_label(path):
    # Preserve Unicode display names; names are never used as data-file paths.
    name = "".join(" " if _unsafe_name_char(c) else c
                   for c in path.stem).strip()[:120].strip()
    return _label(name if name and name not in (".", "..") else "Медиа")


def _regular_open(path):
    """Read only, reject symlink/non-regular file, including named pipes."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            _fail("Выбери обычный локальный файл, а не ссылку или устройство.")
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def _read_bounded(path, limit):
    with _regular_open(path) as f:
        if os.fstat(f.fileno()).st_size > limit:
            _fail("Файл библиотеки превышает допустимый размер.")
        data = f.read(limit + 1)
    if len(data) > limit:
        _fail("Файл библиотеки превышает допустимый размер.")
    return data


def _fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _safe_directory(path):
    st = path.lstat()
    if (not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid()
            or st.st_mode & 0o022):
        _fail("Папка библиотеки недоступна или небезопасна.")


def _write_metadata(directory, item, *, replace_existing=False):
    # Publish an entire JSON record, never leave a half-written record.
    path = directory / "item.json"
    data = (json.dumps(asdict(item), ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    with tempfile.NamedTemporaryFile(mode="wb", prefix=".metadata-", dir=directory, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        if replace_existing:
            os.replace(tmp, path)
        else:
            os.link(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    _fsync_dir(directory)


class MediaLibrary:
    def __init__(self, root=None):
        if root is None:
            data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
            if not data.is_absolute():
                data = Path.home() / ".local/share"
            root = data / "aj159-studio/media"
        self.root = Path(root).absolute()
        self.last_warnings = ()

    @contextlib.contextmanager
    def _locked(self, *, create=False):
        """Serialize per-library transactions across threads and instances."""
        try:
            if create:
                self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            else:
                try:
                    self.root.lstat()
                except FileNotFoundError:
                    yield False
                    return
            _safe_directory(self.root)
            fd = os.open(self.root / ".lock",
                         os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                         0o600)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    _fail("Не удалось безопасно открыть блокировку библиотеки.")
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield True
            finally:
                os.close(fd)
        except MediaLibraryError:
            raise
        except (OSError, UnicodeError) as exc:
            raise MediaLibraryError("Ошибка доступа к локальной библиотеке: " + str(exc)) from exc

    def _item_dir(self, item_id):
        directory = self.root / _valid_id(item_id)
        try:
            _safe_directory(directory)
        except FileNotFoundError as exc:
            raise MediaLibraryError("Медиа больше нет в библиотеке.") from exc
        return directory

    def _read_item(self, item_id):
        directory = self._item_dir(item_id)
        try:
            d = json.loads(_read_bounded(directory / "item.json", MAX_META))
            if not isinstance(d, dict) or set(d) != set(MediaItem.__dataclass_fields__):
                raise ValueError("metadata shape")
            item = MediaItem(**d)
            if item.id != item_id or item.format not in _EXTS or _label(item.name) != item.name:
                raise ValueError("metadata identity")
            if not all(type(x) is int and x > 0 for x in
                       (item.width, item.height, item.frames, item.size_bytes)):
                raise ValueError("metadata dimensions")
            if (item.size_bytes > MAX_FILE or item.frames > 120
                    or item.width * item.height > 12_000_000
                    or item.width * item.height * item.frames > 64_000_000
                    or type(item.favorite) is not bool
                    or not isinstance(item.created_at, str) or len(item.created_at) > 35):
                raise ValueError("metadata bounds")
            if datetime.fromisoformat(item.created_at).tzinfo is None:
                raise ValueError("metadata timestamp")
            source = directory / ("original" + _EXTS[item.format])
            st = source.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_size != item.size_bytes:
                raise ValueError("source mismatch")
            return item
        except (OSError, TypeError, ValueError, OverflowError, RecursionError) as exc:
            raise MediaLibraryError("Запись библиотеки повреждена. Исходный файл не изменён.") from exc

    def _find(self, *, tolerate_corrupt):
        items, warnings = [], []
        for entry in sorted(self.root.iterdir(), key=lambda p: p.name):
            if not _ID.fullmatch(entry.name):
                continue
            try:
                items.append(self._read_item(entry.name))
            except MediaLibraryError as exc:
                if not tolerate_corrupt:
                    raise
                warnings.append(f"{entry.name[:8]}: {exc}")
        return items, warnings

    def list_items(self, favorites_only=False):
        """Newest first. Bad records don't disappear silently: see last_warnings."""
        self.last_warnings = ()
        with self._locked() as exists:
            if not exists:
                return ()
            items, warnings = self._find(tolerate_corrupt=True)
            self.last_warnings = tuple(warnings)
        return tuple(sorted((x for x in items if not favorites_only or x.favorite),
                            key=lambda x: (x.created_at, x.id), reverse=True))

    def get_item(self, item_id):
        _valid_id(item_id)
        with self._locked() as exists:
            if not exists:
                _fail("Медиа больше нет в библиотеке.")
            return self._read_item(item_id)

    @staticmethod
    def _copy_source(source, dest):
        sha = hashlib.sha256()
        size = 0
        with _regular_open(source) as f, dest.open("xb") as out:
            before = os.fstat(f.fileno())
            if not 0 < before.st_size <= MAX_FILE:
                _fail("Выбери непустой файл размером до 32 МиБ.")
            while chunk := f.read(128 * 1024):
                size += len(chunk)
                if size > MAX_FILE:
                    _fail("Файл превышает 32 МиБ.")
                sha.update(chunk)
                out.write(chunk)
            after = os.fstat(f.fileno())
            if (size != before.st_size or after.st_size != before.st_size
                    or before.st_mtime_ns != after.st_mtime_ns
                    or before.st_ctime_ns != after.st_ctime_ns):
                _fail("Файл изменился при чтении. Выбери его повторно.")
            out.flush()
            os.fsync(out.fileno())
        return sha.hexdigest(), size

    def _source_checked(self, item):
        path = self._item_dir(item.id) / ("original" + _EXTS[item.format])
        sha = hashlib.sha256()
        size = 0
        try:
            with _regular_open(path) as f:
                while chunk := f.read(128 * 1024):
                    size += len(chunk)
                    if size > item.size_bytes:
                        _fail("Копия в библиотеке повреждена.")
                    sha.update(chunk)
        except OSError as exc:
            raise MediaLibraryError("Не удалось открыть копию в библиотеке.") from exc
        if size != item.size_bytes or sha.hexdigest() != item.id:
            _fail("Копия в библиотеке повреждена.")
        return path

    def source_path(self, item_id):
        """Verified private copy. Choosing it is not uploading it."""
        _valid_id(item_id)
        with self._locked() as exists:
            if not exists:
                _fail("Медиа больше нет в библиотеке.")
            return self._source_checked(self._read_item(item_id))

    def import_file(self, path):
        path = Path(path)
        with self._locked(create=True):
            with tempfile.TemporaryDirectory(prefix=".import-", dir=self.root) as stage:
                directory = Path(stage)
                source = directory / "selected"
                item_id, size = self._copy_source(path, source)
                target = self.root / item_id
                try:
                    target.lstat()
                except FileNotFoundError:
                    pass
                else:
                    item = self._read_item(item_id)
                    self._source_checked(item)
                    return item
                items, _ = self._find(tolerate_corrupt=False)
                if len(items) >= MAX_ITEMS or sum(x.size_bytes for x in items) + size > MAX_LIBRARY_BYTES:
                    _fail("Библиотека заполнена (до 256 файлов или 1 ГиБ). Освободи место вручную.")
                try:
                    from PIL import Image
                    # Installed launch.py puts only the UI directory on sys.path.
                    # Mirror the normal prepare workflow: load our packaged sibling,
                    # never depend on working directory or user PYTHONPATH.
                    dock_dir = str(Path(__file__).resolve().parents[1] / "dock")
                    if dock_dir not in sys.path:
                        sys.path.insert(0, dock_dir)
                    aj159_dock = importlib.import_module("aj159_dock")
                except ImportError as exc:
                    raise MediaLibraryError("Для библиотеки нужен установленный модуль обработки изображений.") from exc
                try:
                    # Pillow verification detects truncated images before we call
                    # the canonical bounded dock decoder for full frame validation.
                    with Image.open(source, formats=tuple(_EXTS)) as im:
                        if im.width * im.height > aj159_dock.MAX_PIXELS:
                            raise ValueError("Изображение превышает 12 Мп.")
                        im.verify()
                    frames, info = aj159_dock._load_media(source)
                    fmt = info["format"]
                    if fmt not in _EXTS or not frames:
                        raise ValueError("unsupported media")
                    # The first composed 128x128 frame is identical to the dock
                    # preview, including alpha, crop/letterbox and EXIF orientation.
                    with (directory / "thumbnail.png").open("xb") as thumb:
                        frames[0].save(thumb, format="PNG")
                        thumb.flush()
                        os.fsync(thumb.fileno())
                except (OSError, ValueError, SyntaxError, RuntimeError, TypeError, OverflowError,
                        Image.DecompressionBombError) as exc:
                    raise MediaLibraryError(
                        "Не удалось прочитать фото или GIF. Поддерживаются PNG, GIF, JPEG, WebP и BMP "
                        "(до 12 Мп/кадр, 120 кадров и 64 Мп суммарно). " + str(exc)
                    ) from exc
                item = MediaItem(
                    id=item_id, name=_source_label(path), format=fmt,
                    width=info["source_width"], height=info["source_height"], frames=info["frames"],
                    size_bytes=size, favorite=False,
                    created_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"))
                source.rename(directory / ("original" + _EXTS[fmt]))
                _write_metadata(directory, item)
                # Under the exclusive lock, publish original + thumbnail + metadata
                # together. No user-selected file path is ever used for a write.
                os.rename(directory, target)
                _fsync_dir(self.root)
                return item

    def thumbnail_png(self, item_id, max_size=160):
        _valid_id(item_id)
        if type(max_size) is not int or not 1 <= max_size <= 256:
            _fail("Недопустимый размер миниатюры.")
        with self._locked() as exists:
            if not exists:
                _fail("Медиа больше нет в библиотеке.")
            self._read_item(item_id)
            data = _read_bounded(self._item_dir(item_id) / "thumbnail.png", MAX_THUMB)
            try:
                from PIL import Image
            except ImportError as exc:
                raise MediaLibraryError("Для миниатюр нужен установленный модуль обработки изображений.") from exc
            try:
                with Image.open(io.BytesIO(data), formats=("PNG",)) as im:
                    if im.size != (128, 128):
                        raise ValueError("thumbnail dimensions")
                    im.load()
                    if max_size >= 128:
                        return data
                    im.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
                    out = io.BytesIO()
                    im.save(out, format="PNG")
                    return out.getvalue()
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
                raise MediaLibraryError("Миниатюра повреждена.") from exc

    def _update(self, item_id, **changes):
        _valid_id(item_id)
        with self._locked() as exists:
            if not exists:
                _fail("Медиа больше нет в библиотеке.")
            item = self._read_item(item_id)
            updated = replace(item, **changes)
            _write_metadata(self._item_dir(item_id), updated, replace_existing=True)
            return updated

    def rename(self, item_id, name):
        return self._update(item_id, name=_label(name))

    def set_favorite(self, item_id, favorite):
        if type(favorite) is not bool:
            _fail("Недопустимое значение избранного.")
        return self._update(item_id, favorite=favorite)

    def delete(self, item_id, *, confirmed=False):
        """Remove a single private copy only after explicit UI confirmation."""
        _valid_id(item_id)
        if confirmed is not True:
            _fail("Удаление требует подтверждения.")
        with self._locked() as exists:
            if not exists:
                _fail("Медиа больше нет в библиотеке.")
            directory = self._item_dir(item_id)
            item = self._read_item(item_id)
            expected = {"item.json", "thumbnail.png", "original" + _EXTS[item.format]}
            if ({p.name for p in directory.iterdir()} != expected
                    or any(not stat.S_ISREG((directory / n).lstat().st_mode) for n in expected)):
                _fail("В записи есть неизвестные файлы. Ничего не удалено.")
            # Move out of the visible library as a single transaction, then
            # remove only our known private copies (never original paths).
            tomb = self.root / (".deleted-" + uuid.uuid4().hex)
            os.rename(directory, tomb)
            _fsync_dir(self.root)
            for name in expected:
                (tomb / name).unlink()
            tomb.rmdir()
            _fsync_dir(self.root)
            return item

