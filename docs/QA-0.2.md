# v0.2: what the independent tests actually exercised

The release is a configuration app, not a firmware flasher. The cloud tests did not connect to a physical AJ159 or an 8K receiver. Protocol packet completion is not confirmation that an image is visible or that a polling rate was physically achieved.

## Reproduce the UI acceptance checks

In a disposable desktop session with GTK 3, PyGObject and Pillow:

```sh
# From this source tree against a pacman-installed copy:
python -B packaging/qa-gtk.py /usr/share/aj159-studio --strict-layout
# Against a checkout instead:
python -B packaging/qa-gtk.py . --strict-layout
```

The independent suite opens all seven pages at 800×600, 1024×640 and 1280×720, verifies no horizontally inaccessible content, and exercises keyboard focus. It uses real GTK/GLib workers to import a two-frame GIF and a JPEG, preserve the original, display an animation, select among five static slots/one animated slot and encode locally without USB. Oversize animations remain preview-only. It checks that demo, an unknown model, lost media capability, changed identity and cancellation cannot reach a sender. It uses a **mock** sender for the positive gated actuation path, and a temporary config root.

The six individual sensor settings are exercised in simulation. Separate model tests inject a receiver swap, active profile or DPI-slot switch, a wrong Y-axis value, a non-applied ACK and a simulated ACK; none may report verified hardware success. Rust tests validate option read-modify-write, preservation of unrelated bytes, and a fresh hardware-style readback in simulated transport.

### Environment and boundaries

- GUI checks passed using GTK 3 on a software X server. Native Wayland is supported by the same GTK backend, but **was not run end-to-end in this cloud**: a Weston headless Pixman compositor initialized in the disposable Arch environment, then the cloud denied creation of its local Unix socket. This is not a live Hyprland test. Repeat the command above with `GDK_BACKEND=wayland` in an actual Wayland session.
- Separate tray tests use mocked StatusNotifierItem availability. A clean exit, hiding/restoration, host loss, cancellation and no device writes in demo are checked. Actual Waybar/Polkit and connected-dock behavior require local verification.
- Maker references distinguish [APEX versus P/PRO software](https://ajazzstore.com/blogs/software/ajazz-aj159-series-driver) and [8 kHz wireless versus 1 kHz wired](https://ajazzstore.com/products/ajazz-aj159-series). Neither establishes universal Linux capability. [Protocol and target matrices](../research/protocol/COMPATIBILITY.md) explain why this release limits device settings to the matched receiver, why the clock is guarded separately, and which assignments/profiles remain local.
