import concurrent.futures
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dock"))
import aj159_dock as dock
import media_library as ml


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="aj159-library-test-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / "library"
        self.lib = ml.MediaLibrary(self.root)

    def photo(self, name="Снег ❄️.png", color="coral", size=(47, 32), fmt="PNG"):
        src = self.base / name
        Image.new("RGB", size, color).save(src, format=fmt)
        return src

    def gif(self, name="冬の猫🐈.gif", n=3):
        src = self.base / name
        frames = [Image.new("RGB", (30, 46), (i, 35 + i, i*2)) for i in range(n)]
        frames[0].save(src, format="GIF", save_all=True, append_images=frames[1:], duration=120, loop=0)
        return src

    def test_opt_in_empty(self):
        self.assertEqual(self.lib.list_items(), ())
        self.assertFalse(self.root.exists())
        with patch.dict(os.environ, {"XDG_DATA_HOME": str(self.base / "data")}):
            self.assertEqual(ml.MediaLibrary().root, self.base / "data/aj159-studio/media")

    def test_original_preserved_unicode_and_thumb_matches_dock(self):
        for src in [self.photo(), self.gif()]:
            original = src.read_bytes()
            before = src.stat().st_mtime_ns
            item = self.lib.import_file(src)
            self.assertEqual(item.id, hashlib.sha256(original).hexdigest())
            self.assertEqual(item.name, src.stem)
            self.assertEqual(self.lib.source_path(item.id).read_bytes(), original)
            self.assertNotEqual(self.lib.source_path(item.id), src)
            self.assertEqual(src.stat().st_mtime_ns, before)
            self.assertEqual(src.read_bytes(), original)
            expected, info = dock._load_media(src)
            self.assertEqual((item.width, item.height, item.frames),
                             (info["source_width"], info["source_height"], info["frames"]))
            with Image.open(io.BytesIO(self.lib.thumbnail_png(item.id))) as thumb:
                self.assertEqual(thumb.size, (128,128))
                self.assertEqual(thumb.convert("RGB").tobytes(), expected[0].tobytes())
            with Image.open(io.BytesIO(self.lib.thumbnail_png(item.id,48))) as thumb:
                self.assertEqual(thumb.size, (48,48))
        self.assertEqual(len(self.lib.list_items()), 2)
        self.assertTrue(self.lib.list_items()[0].animated)

    def test_formats_decoded_by_content(self):
        for fmt in ("JPEG", "BMP", "WEBP"):
            with self.subTest(fmt=fmt):
                src = self.photo(name=fmt + ".data", fmt=fmt)
                item = self.lib.import_file(src)
                self.assertEqual(item.format, fmt)
                self.assertEqual(self.lib.source_path(item.id).read_bytes(), src.read_bytes())

    def test_duplicate_by_bytes_and_favorites_reload(self):
        src = self.photo()
        item = self.lib.import_file(src)
        same = self.base / "duplicate.png"
        same.write_bytes(src.read_bytes())
        name = "🎧 Café · 楽曲 · 👨‍👩‍👧"
        self.lib.rename(item.id, name)
        self.lib.set_favorite(item.id, True)
        duplicate = self.lib.import_file(same)
        self.assertEqual(duplicate.id, item.id)
        self.assertEqual(duplicate.name, name)
        reread = ml.MediaLibrary(self.root)
        self.assertEqual(reread.list_items(), (duplicate,))
        self.assertEqual(reread.list_items(True), (duplicate,))
        reread.set_favorite(item.id, False)
        self.assertEqual(reread.list_items(True), ())

    def test_rename_rejects_paths_controls_and_invalid_names(self):
        item = self.lib.import_file(self.photo())
        for bad in ("", "..", "../x", "/tmp/x", "a\\b", "a\n", "a\x01b", "\u202e.png", "x"*121, None):
            if bad == "a\n":   # trailing whitespace is intentionally stripped
                continue
            with self.subTest(bad=bad), self.assertRaises(ml.MediaLibraryError):
                self.lib.rename(item.id, bad)
        self.assertEqual(self.lib.get_item(item.id), item)
        for bad_id in ("../anything", "/tmp", "x"*64, ""):
            with self.subTest(bad_id=bad_id), self.assertRaises(ml.MediaLibraryError):
                self.lib.source_path(bad_id)

    def test_delete_only_private_copy_requires_true(self):
        src = self.photo()
        original = src.read_bytes()
        item = self.lib.import_file(src)
        for confirmation in (False, None, "yes", 1):
            with self.assertRaises(ml.MediaLibraryError):
                self.lib.delete(item.id, confirmed=confirmation)
        self.assertTrue(self.lib.source_path(item.id).exists())
        self.lib.delete(item.id, confirmed=True)
        self.assertEqual(self.lib.list_items(), ())
        self.assertEqual(src.read_bytes(), original)
        self.assertEqual(set(p.name for p in self.root.iterdir()), {".lock"})

    def test_no_delete_unknown_files(self):
        item = self.lib.import_file(self.photo())
        unknown = self.root / item.id / "keep.txt"
        unknown.write_text("keep")
        with self.assertRaises(ml.MediaLibraryError):
            self.lib.delete(item.id, confirmed=True)
        self.assertEqual(unknown.read_text(),"keep")
        self.assertEqual(self.lib.list_items(), (item,))

    def test_source_symlink_directory_fifo_rejected(self):
        src = self.photo()
        link = self.base / "image-link"
        link.symlink_to(src)
        fifo = self.base / "fifo"
        os.mkfifo(fifo)
        for bad in (link, fifo, self.base):
            with self.subTest(bad=bad), self.assertRaises(ml.MediaLibraryError):
                self.lib.import_file(bad)
        self.assertEqual(self.lib.list_items(), ())
        self.assertEqual(set(p.name for p in self.root.iterdir()), {".lock"})

    def test_root_symlink_not_followed(self):
        other = self.base / "other"; other.mkdir()
        self.root.symlink_to(other, target_is_directory=True)
        with self.assertRaises(ml.MediaLibraryError):
            self.lib.import_file(self.photo())
        self.assertEqual(list(other.iterdir()), [])

    def test_malformed_input_and_truncated_image_cleanup(self):
        src = self.base / "bad.png"; src.write_bytes(b"not an image")
        truncated = self.base / "half.png"; truncated.write_bytes(self.photo().read_bytes()[:45])
        for path in (src, truncated):
            with self.subTest(path=path), self.assertRaises(ml.MediaLibraryError):
                self.lib.import_file(path)
        self.assertEqual(self.lib.list_items(), ())
        self.assertEqual(set(p.name for p in self.root.iterdir()), {".lock"})

    def test_file_and_pixel_and_frame_bounds(self):
        oversized = self.base / "too-big.gif"
        with oversized.open("wb") as f: f.truncate(ml.MAX_FILE+1)
        too_many_pixels = self.photo("pixels.png", size=(4000,3001))
        too_many_frames = self.gif(n=121)
        for path in (oversized,too_many_pixels,too_many_frames):
            with self.subTest(path=path), self.assertRaises(ml.MediaLibraryError):
                self.lib.import_file(path)
        self.assertEqual(self.lib.list_items(), ())
        self.assertEqual(set(p.name for p in self.root.iterdir()), {".lock"})

    def test_library_limits_no_eviction_duplicate_still_works(self):
        src = self.photo()
        item = self.lib.import_file(src)
        second = self.photo("second.png", "blue")
        with patch.object(ml,"MAX_ITEMS",1):
            self.assertEqual(self.lib.import_file(src), item)
            with self.assertRaises(ml.MediaLibraryError):
                self.lib.import_file(second)
        with patch.object(ml,"MAX_LIBRARY_BYTES",item.size_bytes):
            with self.assertRaises(ml.MediaLibraryError):
                self.lib.import_file(second)
        self.assertEqual(self.lib.list_items(), (item,))

    def test_corrupt_internal_files_skip_bad_meta_and_reject_bad_source(self):
        good = self.lib.import_file(self.photo())
        bad = self.lib.import_file(self.gif())
        bad_dir = self.root / bad.id
        mf = bad_dir / "item.json"
        mf.write_text('{"name":"broken"}')
        self.assertEqual(self.lib.list_items(), (good,))
        self.assertTrue(self.lib.last_warnings)
        with self.assertRaises(ml.MediaLibraryError):
            self.lib.source_path(bad.id)
        orig = self.lib.source_path(good.id)
        payload = orig.read_bytes()
        orig.write_bytes(b"X" + payload[1:])
        with self.assertRaisesRegex(ml.MediaLibraryError, "повреждена"):
            self.lib.source_path(good.id)

    def test_internal_original_symlink_never_read_or_deleted(self):
        src = self.photo()
        item = self.lib.import_file(src)
        copy = self.lib.source_path(item.id)
        copy.unlink()
        copy.symlink_to(src)
        self.assertEqual(self.lib.list_items(), ())
        with self.assertRaises(ml.MediaLibraryError):
            self.lib.source_path(item.id)
        with self.assertRaises(ml.MediaLibraryError):
            self.lib.delete(item.id, confirmed=True)
        self.assertTrue(src.exists())

    def test_unknown_symlink_is_not_indexed_or_deleted(self):
        src = self.photo()
        item = self.lib.import_file(src)
        external = self.base / "external"; external.mkdir()
        (external / "sentinel.txt").write_text("untouched")
        (self.root / ("a"*64)).symlink_to(external, target_is_directory=True)
        self.assertEqual(self.lib.list_items(), (item,))
        self.assertTrue(self.lib.last_warnings)
        self.assertEqual((external / "sentinel.txt").read_text(), "untouched")

    def test_duplicate_race_protected_across_instances(self):
        src = self.photo()
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            items = tuple(pool.map(lambda _: ml.MediaLibrary(self.root).import_file(src), range(8)))
        self.assertTrue(all(i == items[0] for i in items))
        self.assertEqual(self.lib.list_items(), (items[0],))

    def test_rollback_if_decoder_fails(self):
        src = self.photo()
        with patch.object(dock, "_load_media", side_effect=ValueError("forced failure")):
            with self.assertRaises(ml.MediaLibraryError):
                self.lib.import_file(src)
        self.assertEqual(self.lib.list_items(), ())
        self.assertEqual(set(p.name for p in self.root.iterdir()), {".lock"})


if __name__ == "__main__":
    unittest.main()

