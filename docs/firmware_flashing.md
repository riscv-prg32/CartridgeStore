# Update the PRG32 Firmware over USB

The **Firmware** page (`/firmware`) writes an official PRG32 firmware release
onto an ESP32-C6 or ESP32-P4 console connected to the visitor's computer,
using the browser's Web Serial API and Espressif's `esptool-js`. No ESP-IDF,
PRG32 SDK or command line is needed.

The release format and the rules every flashing host follows are in PRG32's
[Firmware Releases](https://github.com/riscv-prg32/PRG32/blob/main/docs/usage/firmware_releases.md)
(`prg32-firmware-release-1.1`, and `-1.0` for releases before `v1.9.0`); the
web contract shared with the
PRG32-Construction-Kit is
[Web-to-USB deployment, "Firmware flashing"](https://github.com/riscv-prg32/PRG32/blob/main/docs/software/web_usb_deployment.md#firmware-flashing).
Installing a *cartridge* is a different page: [Install over USB](usb_install.md).

## For students and teachers

1. Connect the console with a data cable: an ESP32-C6 PRG32 by its **USB**
   connector (not **UART**); the ESP32-P4 DEV-KIT by its **USB-UART**
   connector (the WCH CH343 bridge; the other USB port is for gamepads).
2. Open **Firmware** in **Chrome** or **Edge**.
3. Choose a **release** (newest first) and the **pin profile** that matches how
   the console is wired; each profile shows its chip (`breadboard1`,
   `breadboard2`, `pcb1`, `prg32-pad` on the ESP32-C6, `p4devkit1` on the
   ESP32-P4 since `v1.9.0`; see PRG32's
   [pin profiles](https://github.com/riscv-prg32/PRG32/blob/main/docs/hardware/profiles/README.md)).
   A profile's **note**, such as the ESP32-P4's, is shown without asking.
4. Tick **The pin profile matches how this console is wired**.
5. Press **Connect and write the firmware** and pick the board in the
   browser's window, which lists only the USB device of the profile's chip.
   The page restarts the chip into its bootloader, checks that the chip is
   the profile's, writes the bootloader, the partition table and the
   firmware, and restarts it.

The console keeps its Wi-Fi settings, joystick calibration, the cartridges in
its eight slots and its scores. **Full erase** (folded away under the button)
deletes all of them first; the page asks again before doing it.

`pcb1` wires the joystick to GPIO13, which is USB D+: after a `pcb1` firmware
starts, the USB port stops answering. The page shows that warning and asks for
confirmation. If a breadboard console was given `pcb1` by mistake, hold BOOT,
press RESET, and flash the right profile.

If the screen stays dark after writing, press RESET once.

An ESP32-P4 DEV-KIT that ran other firmware before may hold anything in the
cartridge and save region: tick **Full erase** the first time
([ESP32-P4](https://github.com/riscv-prg32/PRG32/blob/main/docs/usage/esp32p4.md#find-the-port-and-flash)).

## For administrators

- **HTTPS is required**, as for [Install over USB](usb_install.md#for-administrators).
- **Where the files come from.** GitHub release downloads cannot be read by a
  page on another site (they send no CORS headers), so the Store fetches them:
  it lists `https://api.github.com/repos/riscv-prg32/PRG32/releases` (kept
  for `PRG32_FIRMWARE_LIST_TTL` seconds, default 600), and on first use
  downloads a release's manifest and parts into
  `<PRG32_STORE_DATA>/firmware/<tag>/`, checking each part's size and SHA-256.
  The page checks them again before writing. The manifest is
  `prg32-firmware-1.1.json` when the release has one (every chip, since PRG32
  `v1.9.0`), else `prg32-firmware.json` (ESP32-C6 only).
- **Offline classrooms.** Set `PRG32_FIRMWARE_DIR` to a folder holding one
  sub-folder per release (for example `v1.9.0/`, with
  `prg32-firmware-1.1.json` or `prg32-firmware.json` and the `.bin` parts from
  that release). The Store then lists only those
  releases and never contacts GitHub.
- `PRG32_FIRMWARE_REPO` selects another repository (`owner/name`, default
  `riscv-prg32/PRG32`), for example a course fork. `GITHUB_TOKEN`, when set,
  is sent to the GitHub API only, to raise the anonymous limit of 60 requests
  per hour.
- **What is refused.** Releases whose tag is not a version, manifests in
  another format, profiles without the three parts, a bootloader away from
  its chip's offset (0x0 on the ESP32-C6, 0x2000 on the ESP32-P4), parts that
  would land in the settings (0x9000-0xffff) or cartridge area (0x210000 and
  above), and any file not named in the manifest. Profiles for a chip other
  than the ESP32-C6 and ESP32-P4 are not offered.
- **Privacy.** The page records nothing about the visitor or the console.

| Variable | Default | Purpose |
| --- | --- | --- |
| `PRG32_FIRMWARE_REPO` | `riscv-prg32/PRG32` | GitHub repository whose releases are offered |
| `PRG32_FIRMWARE_DIR` | empty | Local folder of releases; disables GitHub |
| `PRG32_FIRMWARE_LIST_TTL` | `600` | Seconds the release list is kept |
| `GITHUB_TOKEN` | empty | Optional GitHub API token |

## For developers

- Server: `cartridge_store/firmware.py`. Page: `templates/firmware.html` and
  `static/js/firmware_flash.js`.
- `static/vendor/esptool-js/esptool-0.6.1.js` is the unmodified `bundle.js`
  of the npm package `esptool-js@0.6.1` (Apache-2.0, `LICENSE` beside it),
  SHA-256 `ef7d5a237d3f273ecf546bcee65dddad90bd82cf02f22a980d1537e0cd79a152`.
  It is served by the Store, so the Content Security Policy keeps
  `script-src 'self'`. To update it, replace the file with the `bundle.js` of
  a newer release, rename it with that version, and change the import in
  `firmware_flash.js`.
- `esptool-js` performs the reset into the bootloader and back; page code never
  sets DTR or RTS itself. It also picks the stub for the chip's revision (the
  ESP32-P4 v1.x chips of the DEV-KIT use its `32p4rc1` stub).
- Chips (`CHIPS` in `firmware_flash.js`, `BOOTLOADER_OFFSETS` in
  `firmware.py`): `esp32c6`, USB Serial/JTAG `303a:1001`, bootloader at 0x0;
  `esp32p4`, WCH CH343 `1a86:55d3`, bootloader at 0x2000.
- The flash mode, frequency and size are written as `keep`: each release's
  bootloader already carries its profile's settings, and the bytes written
  are the bytes whose SHA-256 was checked. Passing the manifest's `80m`
  rewrote the ESP32-C6 bootloader header (`esptool-js` maps it to 0xF for
  every chip); earlier versions of this page did that.
- Tests: `tests/test_firmware.py` (fake GitHub, no network).

### API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/firmware/releases` | Releases with a valid manifest: tag, name, published date, version, ABI, `format`, `chips`, profiles (name, chip, description, warning, note), `manifest_url` (the 1.1 manifest when there is one) |
| `GET` | `/api/firmware/releases/<tag>/prg32-firmware-1.1.json` | The format 1.1 manifest, profiles of other chips left out |
| `GET` | `/api/firmware/releases/<tag>/prg32-firmware.json` | The format 1.0 manifest; each profile also carries the manifest's `chip` and `flash` |
| `GET` | `/api/firmware/releases/<tag>/<file>.bin` | One flash part named in the manifest, with `X-Content-SHA256` |

Errors reaching GitHub or invalid releases answer `502` with `{"error": ...}`;
unknown tags and files answer `404`.

## Validation record

- 2026-11-07: `tests/test_firmware.py` passes. Against the real
  `riscv-prg32/PRG32` release `v1.8.0`, the page listed the release and its
  three profiles, showed the `pcb1` warning, and downloaded and verified all
  nine parts from the Store's origin in the browser. Writing to a board from
  the page was not tested here: Chrome's port chooser needs a person.
- 2026-12-07: format 1.1 and the ESP32-P4. `tests/test_firmware.py` passes
  (14 tests). Against the real `riscv-prg32/PRG32` releases through GitHub,
  the Store offered `v1.9.0` from `prg32-firmware-1.1.json` with its five
  profiles (four ESP32-C6, `p4devkit1` on the ESP32-P4) and `v1.8.1` and
  `v1.8.0` from `prg32-firmware.json`, and served every `v1.9.0` part with a
  matching SHA-256. In Chrome, with the port chooser replaced by a fake port,
  the page asked for `1a86:55d3` for `p4devkit1` and `303a:1001` for
  `breadboard1`, showed the ESP32-P4 note, and verified all three parts of
  each before connecting. Writing a board from the page was not tested: the
  port chooser needs a person.
