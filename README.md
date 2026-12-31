# AJ159 Studio

A native Linux control panel for the AJAZZ AJ159 Apex mouse and its 8K receiver dock. Rust backend, GTK 3 interface. No Wine, daemon or vendor binaries.

![AJ159 Studio](docs/screenshot.png)

## Install on Arch Linux x86_64

Install in one command with pinned SHA-256 checks:

```sh
sh -c 'set -eu; f=$(mktemp); cleanup() { rm -f -- "$f"; }; trap cleanup EXIT; curl --proto "=https" --proto-redir "=https" -fsSL https://github.com/MrQuster/AJ159-Studio/releases/download/v0.1.2/install.sh -o "$f"; printf "%s  %s\n" 01373d5d77210adc921c4905a4c7151047ac1b76bb26dbfa1ba1ea4be24d0298 "$f" | sha256sum --check --strict; sh "$f"'
```

Or download the [Arch package](https://github.com/MrQuster/AJ159-Studio/releases/tag/v0.1.2):

```sh
sudo pacman -U ./aj159-studio-0.1.2-1-x86_64.pkg.tar.zst
```

Launch AJ159 Studio from your menu or run `aj159-studio`. Reconnect the receiver after installation so its scoped udev rule takes effect. Do not run the GUI as root.

### Background and tray

Closing the window can keep Studio in a compatible StatusNotifierItem (SNI) tray, including Waybar. Restore via the tray or normal app launch; use Exit completely to stop discovery and terminate the process. Missing tray closes normally, and watcher loss restores a hidden window. Finish an active write before exit. The SHA-pinned installer command in the release notes verifies the installer before executing it.

## Support

| Feature | Status |
| --- | --- |
| Wireless receiver detection | Automatic discovery and guarded status refresh |
| DPI and polling rate | Guarded read and change with readback |
| LOD, angle snapping, debounce, ripple correction | Read and guarded change with readback |
| Application updates | Explicit GitHub release check/download with SHA-256 and approval via pacman |
| Battery | Read, where supported |
| Dock clock | Explicit sync on dock ID 1759; verify on the display |
| Profiles, buttons and macros | Local editing only |
| Dock GIF/image | 128×128 preview, export, simulation; experimental explicit physical picture upload for dock 1759/2350 |
| RGB writes, firmware update | Not supported |
| Bluetooth, wired configuration and other revisions | Not supported |

Supported receiver: `3151:5007`, USB device release `0300`, interface 02. The CLI also checks the descriptor and internal dock/mouse IDs. A shared USB ID is not sufficient.

The device protocol relies on published driver evidence and peer implementations. Offline tests do not establish compatibility on every physical unit. No flash, erase, unlock or raw HID command is exposed.

## Develop

```sh
makepkg -si
cargo test --manifest-path backend/Cargo.toml --locked --offline
for component in dock updater ui; do
    python -B -m unittest discover -s "$component" -p 'test_*.py'
done
aj159-studio --simulate
```

See [protocol notes](research/protocol/COMPATIBILITY.md), [backend](backend/README.md), [dock media](dock/EVIDENCE.md), [firmware research](updater/README.md) and [QA](docs/QA.md). Русская версия: [README.ru.md](README.ru.md).

MIT. See [LICENSE](LICENSE) and [upstream license](backend/LICENSE.upstream). Independent application, not affiliated with AJAZZ.
