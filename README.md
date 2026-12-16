# Panorama SE

A user-space USB display driver for the **TRYX Panorama SE** on Windows and Linux.
Show a PNG or animated GIF, preview it offline, or switch between files already on
the cooler. No vendor application, ADB, web server, telemetry or firmware update
is involved. This project is independent of TRYX.

## Compatibility

| Target | Status |
| --- | --- |
| USB `391a:1061`, model `PanoSE_CV`, firmware 5.10.4 | PNG, GIF and switching verified on Windows |
| Windows | Uses the built-in USB printing driver through the printer interface |
| Linux | Uses libusb 1.0. Transport tested with a simulated device. Physical verification pending |
| Other USB IDs, older serial/ADB models, multiple displays | Unsupported |

Only the display is controlled. The driver leaves pump, fan and lighting controls
alone. Media is stored on the device. This is not a live framebuffer.

## Install from a checkout

Use Python 3.11 or newer. Close other display managers, including any previous
installation running at login. Leave the Windows USB driver in place.

**Windows PowerShell**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install ".[media]"
.\.venv\Scripts\panorama-se.exe scan
```

For the remaining examples, use `.\.venv\Scripts\panorama-se.exe` in place of
`panorama-se` or activate the virtual environment.

**Linux** (Debian or Ubuntu with a local desktop session)

```sh
sudo apt install python3-venv libusb-1.0-0 ffmpeg
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
panorama-se udev-rule | sudo tee /etc/udev/rules.d/70-panorama-se.rules >/dev/null
sudo udevadm control --reload-rules
sudo udevadm trigger --action=add --subsystem-match=usb --attr-match=idVendor=391a --attr-match=idProduct=1061
panorama-se scan
```

The udev rule grants the active local login access to this USB ID. On a headless
system, arrange equivalent access with your administrator. Run the application as
a regular user. The Linux transport temporarily releases the kernel printer
driver for this interface and reattaches it when the session closes.

FFmpeg with libx264 is needed only for conversion and previews. Set
`PANORAMA_SE_FFMPEG` to an executable path to override discovery. Otherwise the
driver checks PATH, then the optional `imageio-ffmpeg` package installed by
`.[media]`. The optional file picker uses Tk (`python3-tk` on Debian).

## Use

```sh
panorama-se info
panorama-se preview animation.gif preview.mp4
panorama-se show animation.gif
```

**Keep the terminal open while displaying media.** The device can go black after
the USB session ends. Press Ctrl+C to release it. Run `panorama-se hold` to resume
the saved choice without an upload. With a login service running, use
`panorama-se show image.png --once` to return control immediately after selection.

| Command | Effect |
| --- | --- |
| `scan` | Count compatible devices without opening a session |
| `info` | Read model and firmware |
| `pick` | Choose a PNG or GIF with the system file picker |
| `preview image.png out.mp4` | Create a local preview without USB or overwriting an existing file |
| `show image.png --crop` | Fill the screen with a centered crop. The default fits with black bars |
| `list` | List stored user media with sizes |
| `select "filename"` | Select a name from the list without uploading |
| `hold` | Maintain the saved selection until interrupted |
| `serve` | Run the reconnecting background service in the foreground |

Selecting media changes the saved full-screen selection and activates an empty
overlay. The driver preserves unrelated configuration fields. It prepares
2240 × 1080 H.264 with a device header, one frame per PNG and 60 fps for GIFs.
The display handles repetition. The 500 MiB limit applies to the prepared file.
A content-derived timestamp name and matching size allow reuse. The timestamp
is synthetic. No media is automatically deleted.

## Optional launch at login

From an **installed** environment run `panorama-se autostart enable`. This takes
effect at the next desktop login. Use `panorama-se serve` to run it now. The
service yields USB to interactive commands and resumes the saved selection
afterwards. Do not start a second copy from another installation.

| Platform | Login entry | Logs and locks |
| --- | --- | --- |
| Windows | Current user's Run key, value `PanoramaSE` | `%LOCALAPPDATA%\panorama-se` |
| Linux | `$XDG_CONFIG_HOME/autostart/panorama-se.desktop` | `$XDG_STATE_HOME/panorama-se` |

Linux defaults to `~/.config` and `~/.local/state`. The rotating log is
`service.log`. For a source checkout, `python session.py` starts the service
directly with the current interpreter and installed dependencies.

Before moving or uninstalling, run `panorama-se autostart disable` in the same
environment. This removes its login entry and signals the service to stop.
Remove custom shortcuts separately. Then use `python -m pip uninstall panorama-se`.
On Linux remove the udev rule if no longer needed and reload the rules.

## Troubleshooting

- If the display goes dark, check for another controller, then run
  `panorama-se -v hold`. A successful configuration readback confirms selection,
  not the physical pixels.
- If access is denied, check for an existing USB owner or a missing seat ACL.
  Do not replace the Windows USB printer driver.
- On an interrupted upload, inspect `list` before retrying. The driver never
  blindly repeats a configuration write or a partially completed upload.

## Development

```sh
python -m pip install -e ".[media]"
python -m unittest discover -s tests -v
python -m pip install build
python -m build
```

Tests do not write to a physical device. Media tests generate tiny PNG/GIF
fixtures in temporary directories, encode them and decode their previews.
CI builds the package and tests the installed wheel on Windows and Linux.
For hardware reports include the product ID, firmware, OS, command and observed
behavior. Omit serial numbers, personal paths and private media.

## Protocol and license

The [protocol notes](PROTOCOL.md) describe the wire format, observed firmware
behavior and reference sources. Released under [GPL-3.0-only](LICENSE).
No vendor software, sample media or FFmpeg binaries are included.
