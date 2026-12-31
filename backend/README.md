# aj159ctl: native guarded settings for AJAZZ AJ159 Apex

Standalone Rust CLI for Arch Linux x86_64. No network, daemon, keyboard hooks, device reset, bootloader, firmware updater, raw HID console, dock-picture upload or background writes. No device access is needed to build or try simulation. The backend was built and tested in the cloud. **This build has not been tested on physical hardware for this release.** A matching peer implementation is useful evidence, not a hardware test or manufacturer guarantee.

## Build (no Cargo dependencies)

    cargo test --locked --offline
    cargo build --release --locked --offline
    target/release/aj159ctl --help
    target/release/aj159ctl --simulate status
    target/release/aj159ctl --simulate set dpi 1600 --apply

The simulated mouse starts at 1200 DPI, 1000 Hz and 73% every invocation. The simulation checks round-trip logic and error handling; it does not emulate a USB kernel stack or establish the physical reporting frequency.

## Supported target and commands

* **Dock's 2.4 GHz receiver only:** USB 3151:5007, device release 0300, interface 02, unnumbered 64-byte feature report and vendor application collection FFFF:0002. After passive discovery, the direct dock identity query must return 1759 or 2350. Shared-ID dock model 1770 (SNX-G18) is explicitly refused before mouse routing. The number 0300 is the USB **device release**, not the firmware version. Mouse setting queries and all changes additionally require the internal APEX model ID 1755 or 2349. An unplugged/sleeping mouse, an unknown revision or descriptor, other device, or a busy session fails closed.
* The cable PID 3151:4026 is reported in a peer project, and may also be used by non-APEX mice. No reliable interface/revision confirmation for wired mode: this build does **not** send cable commands. No Bluetooth, 3151:5008 or VID-only fallback.
* **discover**: no device handles or HID traffic. The result lists physical candidates; it is not a claim the mouse is awake or verified.
* **status** (also default): routed, non-persistent HID queries for identity/options/battery. A receiver query uses SET_FEATURE for selection/query, then GET_FEATURE. It does not change an onboard setting. A status request therefore needs read/write permission to the exact interface. Percentage >100 is returned as null. No guessed charge state.
* **set dpi N**: edits active slot X and Y together, preserving the other onboard stages and its profile (50–42,000 in multiples of 50; above 30,000 is boosted, not native precision). A 2.4 GHz receiver is required for this build.
* **set rate HZ**: 125, 250, 500, 1000, 2000, 4000 or 8000 on the 2.4 GHz link. Readback confirms the setting, not the physical polling rate.
* **set clock YYYY-MM-DDTHH:MM:SS**: only on positively identified date-capable dock model 1759 (other Apex dock subtype 2350 remains blocked). Sets local wall time for the dock display, not the Linux clock. Explicitly stated only as sent, not read back: look at the display. UI should pass a local timestamp as one argument. The clock command itself is sent to the dock, not wrapped as a mouse write.
* Without **--apply**, an edit only returns a preview of the request and the *unchanged* status. With it, a setting operation rechecks identity and freshly-read option blocks, modifies just the relevant bytes, and checks the result against an independently re-read page after writing. Clock has no proven electronic readback; its result is **sent_unverified**. No retransmit after a failed/uncertain write. Debug and test results are not evidence of manufacturer recovery.

Examples after installation (choose your own freshly discovered path, do not guess):

    aj159ctl discover
    aj159ctl --device /dev/hidrawN status
    aj159ctl --device /dev/hidrawN set rate 1000
    aj159ctl --device /dev/hidrawN set dpi 1600
    aj159ctl --device /dev/hidrawN set clock 2026-12-31T17:45:00

Nothing in those examples changes a setting. If and only if you intend to change a value, record the old value, close other device-control apps, and append --apply to that one set command. For DPI, if the old X and Y values differ, do not use equal-axis adjustment if keeping the independent values matters: this version does not include per-axis restore. Restore an originally equal DPI / supported rate by explicitly applying that previously recorded value. No first-run suggestions are applied automatically. For an ambiguous or interrupted write, use status, not an automatic retry. No root service; the packaged udev rule grants only a local active session access, and hardware must be reconnected for a newly installed rule to take effect.

## JSON interface

Commands print one JSON object on stdout, including errors; only --help/-h emits plain text. Nonzero exit indicates failure. Standard keys on successful sessions:

    {"ok":true,"mode":"simulated","operation":"status","transport":"receiver","model_id":2349,"dock_model_id":1759,"clock_write":true,"battery_pct":73,"profile":1,"active_slot":2,"dpi":1200,"dpi_y":1200,"rate_hz":1000}

Hardware selection uses mode "hardware"; a hardware preview still sends read queries but does not change settings. Values for operation: status, preview, applied (DPI/rate readback), sent_unverified (RTC). Preview includes requested_dpi or requested_rate_hz for those settings. Profile and slot are raw device indices; not synthetic named software profiles. On error:

    {"ok":false,"error":"reason"}

## Limits and provenance

Additional exact-model settings in v0.1.1: LOD (0/1/2), angle snapping (0/1), debounce (2..10), ripple correction (0/1). Each changes only its field on a freshly verified option0 page. Other sensor modes, independent axes, other stage editing, profile selection, button assignment, macros and firmware updating remain unavailable. Picture transport is an independent, explicitly authorized dock-only operation with no firmware/erase support. Do not send generic family commands, arbitrary report IDs or firmware to a device whose precise routing/format/recovery is unverified.

The receiver feature transactions, option layouts, checksum and report-rate map were adapted from [oma-ajazz-aj159-apex](https://github.com/lukasrakauskas/oma-ajazz-aj159-apex/tree/4e8593c29bf7ff207485521218e2a151f1a21e45), MIT, Copyright (c) 2026 tantuyu. Its complete notice is preserved in LICENSE.upstream. Additional safety gates, Linux USB identity and device metadata checks, descriptor parser, exact-size ioctl checks, session lock, pure simulator and tests were added here. The direct dock ID getter (F1, response ID u16 LE) and distinct routed mouse identity were checked against the [manufacturer WebDriver](https://qmk.top/js/index.CMmUP85B.js) and [model catalogue](https://qmk.top/assets/json/webdriver-supported-devices.BO6e7UZ3.json); no proprietary JS is included. RTC was implemented from the public [clock packet specification and hardware observations](https://github.com/Aiacos/ajazz-control-center/blob/03a29f7a90dd32057ca7cd0d6e6fa8f13d5400f3/tests/unit/test_aj_series_tft_clock.cpp); no code from that GPL implementation has been included. [AJAZZ distributor specifications](https://ajazzstore.com/products/ajazz-aj159-series). Independent software; no endorsement from AJAZZ.

### Exact legacy research for v0.1.1

Official WebDriver bundle [main_a9c2014d.js](https://iotdriver.qmk.top/static/js/main_a9c2014d.js), SHA-256 81b78857a30d509a79c7a71a601e8e0b40891c1a884e46dcd43c495552087131: mouse IDs 2349 and 1755 both select handler oXt and Cs settings; option0 payload checksum covers first seven bytes, byte 10 debounce, byte 12 bit 2 ripple correction, byte 52 LOD (0 low / 1 medium / 2 high), byte 53 angle snapping. The selected vendor control specifies 2–10 debounce. No exact mm mapping or performance mode is inferred. Unknown inbound field values fail closed for that setting; all unrelated bytes including reserved bits are preserved. Status includes lod, angle, debounce and ripple; set uses those four names. This is source-derived and simulator-tested, not a claim of observed physical readback.

The separate documented picture path is restricted to dock IDs 1759/2350. It accepts only an independently validated pixel envelope through stdin, never arbitrary HID packets. See dock/EVIDENCE.md. After sending, report outcome is sent_unverified; verify the picture visually before any retry.
