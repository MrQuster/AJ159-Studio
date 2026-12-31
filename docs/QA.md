# 0.2 integration

See [new GUI and safety coverage](QA-0.2.md). In addition to the historical unit/fixture checks below, the release package is tested inside a disposable Arch x86_64 userspace with signed dependencies, including prior package → verified 0.2 update via real pacman, application entrypoints and all GTK pages. No actual mouse/dock, recovery, native Wayland, Hyprland or real administrator prompt is claimed.

---

# v0.1.3 release verification

- Rust unit/CLI tests and Python dock/transfers, firmware preflight, UI/update/discovery tests.
- New native media transport tested through a synthetic dock with exact identity/ACK and failure fixtures. No actual hardware traffic during development. Physical sending is experimental and requires explicit confirmation, a compatible USB endpoint and supported dock ID. No image readback; verify manually.
- Additional sensor controls use manufacturer legacy per-model fields with read-modify-write and readback. Firmware updating remains disabled.
- GTK interface and StatusNotifierItem lifecycle tested on a virtual X11 display/session bus, including hide, restore and complete exit, and installed package entrypoints exercised in simulation.
- Isolated pacman 7 / libalpm 15 test root on Debian x86_64; package identity and installed file hashes checked, no live sudo or system install. Installer tests use synthetic downloader and package manager to verify success and rejection branches. This does not substitute for a complete running Arch workstation test.
- Source archive checked against release source files; checksum manifest contains package, source archive and installer digests.

Repeat with `makepkg` or the commands in README.md. `python packaging/test-installed.py` checks installed command entrypoints without USB. On a graphical display `python ui/test_widgets.py` visits the screens without USB in isolated demo mode.

Application updater tests execute a synthetic verified-release coordinator and fixture UI progress: strict tag/newer checks, metadata and SHA tamper, package identity and architecture, changed release/installed version, installation/readback failures, and fixed command/authorization policy. No real pkexec, host pacman transaction, sudo, firmware or hardware activity occurred in development. Pacman package installation was verified only in a private test root.