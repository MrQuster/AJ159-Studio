# Release verification

- Offline Rust protocol and CLI tests, Python media, firmware preflight and UI unit tests.
- Rebuilt dependency-free Rust backend from a fresh source snapshot and checked package identity.
- GTK interface tested on a virtual X11 display.
- ALPM package inspected and installed in an isolated test root using pacman 7 / libalpm 15 on Debian x86_64. Files verified against MTREE. Dependencies resolved against Arch repositories during package testing; a complete booted Arch environment was not tested.
- Dock transfer simulation is memory-only and firmware writes are unavailable.

No physical HID device was opened during these checks.

Repeat with `makepkg` or the individual tests in README.md. With the release installed, `python packaging/test-installed.py` checks the installed CLI entrypoints without USB. With a working desktop display, `python ui/test_widgets.py` traverses the interface without USB.
