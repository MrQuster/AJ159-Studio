#!/usr/bin/env python3
"""AJ159 Apex offline firmware inspection. No updater or HID transport is included."""
import argparse
import hashlib
import json
import os
import re
import stat
import sys

PRODUCT = 'AJAZZ AJ159 APEX'
TARGETS = ('mouse', 'dock')
WEB = 'https://qmk.top/'
DOWNLOADS = 'https://ajazzstore.com/blogs/software/ajazz-aj159-series-driver'
DIRECTORY = 'https://www.a-jazz.com/en/h-col-160.html'
MAX_MANIFEST = 16 * 1024
MAX_IMAGE = 32 * 1024 * 1024  # An inspection policy limit, not an asserted flash size.
FIELDS = {'schema', 'model', 'target', 'version', 'size', 'sha256'}


def status(target):
    if target not in TARGETS:
        raise ValueError('unknown target')
    return {
        'schema': 1, 'model': PRODUCT, 'target': target,
        'can_flash': False, 'status': 'blocked', 'device_io': False,
        'installed_firmware_version': None,
        # Snapshot of first-party metadata, not a live check or an installed version.
        'vendor_catalog_snapshot': {
            'checked_date': '2026-12-31', 'live': False,
            'catalog_ids': ([1755, 2349, 3346, 3806] if target == 'mouse' else [1759, 2350, 3347]),
            'result': 'record_not_found_http_500',
        },
        'official_web_url': WEB, 'official_downloads_url': DOWNLOADS,
        'official_directory_url': DIRECTORY,
        'blockers': ['no_verified_image_for_exact_hardware',
                     'no_validated_native_update_transport',
                     'no_verified_recovery_for_this_target'],
        'target_scope': ('mouse MCU only' if target == 'mouse' else
                         '8K receiver/dock; separate display-controller applicability is unknown'),
    }


def _read_regular(path, limit, digest=False):
    # Avoid hangs on FIFO or devices. A file chosen by the user must be a regular,
    # non-symlink file; reading it never changes configuration or accesses HID.
    if not stat.S_ISREG(os.lstat(path).st_mode):
        raise ValueError('not_regular_file')
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or not (1 <= st.st_size <= limit):
            raise ValueError('file_type_or_size_out_of_policy')
        total = 0
        out = hashlib.sha256() if digest else bytearray()
        while True:
            block = f.read(min(65536, limit + 1 - total))
            if not block:
                break
            total += len(block)
            if total > limit:
                raise ValueError('file_too_large')
            if digest:
                out.update(block)
            else:
                out.extend(block)
        final = os.fstat(f.fileno())
        if total != st.st_size or st.st_size != final.st_size or st.st_mtime_ns != final.st_mtime_ns:
            raise ValueError('file_changed')
        return (total, out.hexdigest()) if digest else bytes(out)


def _unique(pairs):
    result = {}
    for key, val in pairs:
        if key in result:
            raise ValueError('duplicate_manifest_key')
        result[key] = val
    return result


def inspect(target, manifest_path, image_path):
    report = status(target)
    report.update({'integrity': 'not_checked', 'vendor_authentication': 'not_established'})
    try:
        m = json.loads(_read_regular(manifest_path, MAX_MANIFEST).decode('utf-8'), object_pairs_hook=_unique)
        if (not isinstance(m, dict) or set(m) != FIELDS or type(m['schema']) is not int
                or m['schema'] != 1):
            raise ValueError('invalid_manifest_schema')
        if m['model'] != PRODUCT or m['target'] != target:
            raise ValueError('declared_model_or_target_mismatch')
        version = m['version']
        if not isinstance(version, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]{0,39}', version):
            raise ValueError('invalid_version_label')
        if type(m['size']) is not int or not (1 <= m['size'] <= MAX_IMAGE):
            raise ValueError('invalid_declared_size')
        if not isinstance(m['sha256'],str) or not re.fullmatch(r'[0-9a-fA-F]{64}', m['sha256']):
            raise ValueError('invalid_declared_digest')
        size, digest = _read_regular(image_path, MAX_IMAGE, digest=True)
        report.update({'image_size': size, 'image_sha256': digest, 'declared_version': version})
        report['integrity'] = ('matches_supplied_manifest_only' if
            (size == m['size'] and digest == m['sha256'].lower()) else 'mismatch')
    except (ValueError, OSError, RecursionError) as e:
        # Do not print arbitrary file contents or local pathnames into the report.
        report['inspection_error'] = (str(e) if type(e) is ValueError and str(e).isidentifier()
                                      else 'invalid_or_unreadable_input')
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description='Inspect AJ159 firmware offline. Never writes devices.')
    p.add_argument('--version', action='version', version='aj159-update (preflight schema 1)')
    sp = p.add_subparsers(dest='action', required=True)
    for cmd in ('status','check'):
        c = sp.add_parser(cmd)
        c.add_argument('--target', required=True, choices=TARGETS)
        c.add_argument('--json', action='store_true', help='machine-readable JSON')
        if cmd == 'check':
            c.add_argument('--manifest', required=True); c.add_argument('--image', required=True)
    a = p.parse_args(argv)
    result = status(a.target) if a.action == 'status' else inspect(a.target, a.manifest, a.image)
    if a.json:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    else:
        print(f'{PRODUCT} ({a.target}): запись отключена. Версия прошивки не подтверждена.')
        if a.action == 'check':
            print('Сопоставление с локальным описанием:', result['integrity'])
            if 'inspection_error' in result: print('Ошибка:', result['inspection_error'])
        print('Официальная страница модели:', DOWNLOADS)
    return 0 if a.action == 'status' else 2


if __name__ == '__main__':
    sys.exit(main())
