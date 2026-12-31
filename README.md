# AJ159 Studio

A native Linux control panel for the AJAZZ AJ159 Apex mouse and its 8K receiver dock. Rust backend, GTK 3 interface. No Wine, daemon or vendor binaries.

![AJ159 Studio](docs/screenshot.png)

## Install on Arch Linux x86_64

The [v0.1.0 release](https://github.com/MrQuster/AJ159-Studio/releases/tag/v0.1.0) includes a one-command installer with pinned SHA-256 checks. Alternatively, download the Arch package and install it:

```sh
sudo pacman -U ./aj159-studio-0.1.0-2-x86_64.pkg.tar.zst
```

Launch AJ159 Studio from your menu or run `aj159-studio`. Reconnect the receiver after installation so its scoped udev rule takes effect. Do not run the GUI as root.

## Support

| Feature | Status |
| --- | --- |
| Wireless receiver detection | Passive USB enumeration |
| DPI and polling rate | Guarded read and change with readback |
| Battery | Read, where supported |
| Dock clock | Explicit sync on dock ID 1759; verify on the display |
| Profiles, buttons and macros | Local editing only |
| Dock GIF/image | 128×128 preview, export and simulated transfer |
| Live display upload, RGB writes, firmware update | Not supported |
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
