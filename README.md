# AJ159 Studio

A native Linux control panel for the AJAZZ AJ159 Apex mouse and its 8K receiver dock. Rust backend, GTK 3 interface. No Wine, daemon or vendor binaries.

![AJ159 Studio](docs/screenshot.png)

## Install on Arch Linux x86_64

The [v0.3.0 release](https://github.com/MrQuster/AJ159-Studio/releases/tag/v0.3.0) includes a one-command installer with pinned SHA-256 checks. Copy this command as a normal user:

```sh
sh -c 'set -eu; d=$(mktemp -d); trap "rm -rf -- \"$d\"" EXIT; cd "$d"; curl -fsSL --proto "=https" --proto-redir "=https" https://github.com/MrQuster/AJ159-Studio/releases/download/v0.3.0/install.sh -o install.sh; echo "27ef261e0bf317c030d36fcf4dd8288cdd5e2e09d096dab9d31dba7778967d70  install.sh" | sha256sum -c -; sh ./install.sh'
```

Manual package install:

```sh
sudo pacman -U ./aj159-studio-0.3.0-1-x86_64.pkg.tar.zst
```

Launch AJ159 Studio from your menu or run `aj159-studio`. Reconnect the receiver after installation so its scoped udev rule takes effect. Do not run the GUI as root.

### Update from the app

Click **Check for updates**, review the release and choose **Update**. The installed helper requests one normal administrator authorization through polkit and independently fetches and verifies the newer AJ159 Studio Arch package. It accepts only the stable release tag and numeric package revision, not user-supplied packages. It checks the official repository, package SHA-256 against GitHub metadata and SHA256SUMS, package name/version/architecture with pacman, and current installed version. The app pauses device activity while installing and asks you to restart after completion. No passwords are handled by Studio; no update is installed automatically on a check. If your installed version predates the in-app installer, use the command above once. The release digest is integrity evidence, not an independent publisher signature. Firmware, dock bootloader and mouse remain untouched.

### Background and tray

Closing the window can keep Studio in a compatible StatusNotifierItem (SNI) tray, including Waybar. Restore via the tray or normal app launch; use Exit completely to stop discovery and terminate the process. Missing tray closes normally, and watcher loss restores a hidden window. Finish an active write before exit. The SHA-pinned installer command in the release notes verifies the installer before executing it.

## Support

| Feature | Status |
| --- | --- |
| Wireless receiver detection | Automatic discovery and guarded status refresh |
| DPI and polling rate | Guarded read and change with readback; individual X/Y stage editing (experimental) |
| LOD, angle snapping, debounce, ripple correction | Read and guarded change with readback |
| Application updates | Explicit in-app Update; independently verified GitHub package installed after admin authentication |
| Battery | Read, where supported; optional age-aware battery percentage in the tray |
| Dock clock | Explicit sync on dock ID 1759; verify on the display |
| Profiles, buttons and macros | Local editing only; opt-in Hyprland focused-app profile suggestions, manually load into the draft |
| Dock GIF/image | 128×128 preview, export, simulation; local photo/GIF library with favorites; experimental explicit physical picture upload for dock 1759/2350 |
| RGB writes, firmware update | Not supported |
| Bluetooth, wired configuration and other revisions | Not supported |

Supported receiver: `3151:5007`, USB device release `0300`, interface 02. The CLI also checks the descriptor and internal dock/mouse IDs. A shared USB ID is not sufficient.

### What is new in 0.3.0

- Individual read DPI stages, linked or separate X/Y. A stage write is explicit and checks both axes, the same active slot and unchanged settings. New independent-axis/inactive-stage writes are simulation-tested, not verified on physical hardware.
- In-app profile suggestions for Hyprland games and applications are off by default per session. Matching is local; selecting a suggested profile changes only the editor. No automatic hardware profile switching or persistent writes are triggered by focus.
- Optional actual cached battery percentage in the StatusNotifierItem tray; stale/disconnected values are marked unknown, no extra USB polling.
- Private local GIF/photo library, thumbnails, favorites and rename/delete; no automatic upload, original files untouched.

[Details and limitations](docs/QA-0.3.md) · [Screenshots](docs/0.3.0/)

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
