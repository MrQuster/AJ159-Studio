# AJ159 Studio 0.3.0 — release verification

## What works in the software

- Existing Russian GTK layout retained. A new table reads 1–8 DPI stages with independent axes and active stage highlighted. Only a deliberate stage edit and confirmation can request an exact guarded write. The receiver is re-read, same profile/slot/stages are checked before write, and the full stage table is read back separately afterwards. Unsupported or invalid stages remain read-only.
- Per-application profile suggestion on Hyprland is explicitly enabled for each session, exact-class matching, no shell/no user-window titles/no network. It loads an editor draft on confirmation, not a physical profile. See UI/AUTO-PROFILES.md. No automatic HID writes.
- Optional battery tray uses the existing fresh validated status (no extra reads); displays status age and removes stale/disconnected/demo percentage. SNI signals tested.
- Local GIF/photo media library supports copies, thumbnails, pagination, deduplication, favorites, rename and explicit delete; no device storage or transfer when browsing. To send a supported prepared item to dock, the user explicitly confirms as before.

## Verification matrix

Test platform: isolated x86_64 Arch bootstrap, official signed packages (as shown by pacman), Python 3.14.10, Rust 1.101.0, GTK 3.24.52 and Pillow 13.0.0. Xvfb X11 and private D-Bus, no hardware access. GTK decoder fallback tested. Root actions isolated to disposable Arch, not a user's system.

- 29 Rust unit and five CLI integration tests, 18 dock Python, 35 app updater tests and 80 UI/model tests: 167 pass. New tests cover exact target and full-table DPI protection/readback, safe invalid inputs, battery, media and profile settings.
- Seven additional independent model vectors and real GTK feature workflows (dialog confirmation/cancellation, failed hardware mock readback, inactive stage editor, app/game matching and profile draft, live vs stale battery, GIF library persistence, import/dedup/filter/rename/open/delete source preservation). Test scripts in packaging/qa-features-modules.py and packaging/qa-features-gui.py.
- GTK acceptance (five flows) checked all seven pages at 800×600, 1024×640 and 1280×720, focus navigation and actual animated media pixel changes. Picker checked a Unicode filename, cancel and color entry. Legacy tray lifecycle and updater workflow tests retained. Private D-Bus tray tests observe properties, signals and icon pixels.
- Vendor-specific physical writes, actual frame display, physical battery readings and active Hyprland compositor **not tested**. The cloud prohibits local UNIX sockets needed by the compositor. Hardware/HID and focus data at the boundaries are test fixtures. New inactive-stage/independent-axis writes remain experimental. The app never claims successful visual upload based only on sent packets.
- The tested package is Arch x86_64 only; no hardware firmware/bootloader flashing, alternate USB routes, Bluetooth setup, destructive USB tests or security-setting changes.

## Testing locally without hardware

```sh
cargo test --manifest-path backend/Cargo.toml --locked --offline
for component in dock updater ui; do
  python -B -m unittest discover -s "$component" -p 'test_*.py'
done
python -B packaging/qa-features-modules.py
python -B packaging/qa-gtk.py . --strict-layout
python -B packaging/qa-picker.py .
python -B packaging/qa-features-gui.py
```

Run GTK tests inside your own graphical test session. For private tray QA, use the supplied loopback-only D-Bus fixture config; do not attach the scripted tests to the ordinary desktop session bus. Screenshots are simulated fixtures, not a real device.
