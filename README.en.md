# Klipper Mini

[Français](README.md) | **English**

A small **320×240** touch interface for Klipper, designed for Adafruit 2.8" PiTFT screens (ILI9341) on a modest Raspberry Pi.
It draws straight to the framebuffer (no X11, no desktop) and controls Klipper through the Moonraker API.

![Screens](docs/screenshots.en.png)

*Rendered with simulated data.*

## Features

- Temperatures, progress, elapsed time / total time estimated by the slicer
- Pause, resume, cancel
- Z-offset babystepping in 0.01 / 0.025 / 0.05 mm steps
- Axis moves and homing
- Extrude / retract 5, 10 or 50 mm
- PLA / PETG preheat and heaters off
- Start a G-code file
- Emergency stop and `FIRMWARE_RESTART`

## Hardware and compatibility

| Item | Status |
|---|---|
| Raspberry Pi 2, Raspbian 13 (trixie) Lite | used |
| PiTFT 2.8" resistive (STMPE610) | used |
| PiTFT 2.8" capacitive (FT6206) | should work, untested |

## Requirements

- Klipper and **Moonraker** installed (for instance with [KIAUH](https://github.com/dw-0/kiauh)). Check: `curl http://127.0.0.1:7125/printer/info`
- In `printer.cfg`: `[virtual_sdcard]` and `[pause_resume]`

## Installation

### 1. Enable the screen

`sudo nano /boot/firmware/config.txt` (`/boot/config.txt` on older systems), then append, keeping **only one** of the two `dtoverlay` lines:

```ini
[all]
dtparam=spi=on
dtparam=i2c_arm=on
# resistive (STMPE610)
dtoverlay=pitft28-resistive,rotate=90,speed=64000000,fps=30
# capacitive (FT6206)
#dtoverlay=pitft28-capacitive,rotate=90,speed=64000000,fps=30
```

Upside-down picture: use `rotate=270`. Reboot with `sudo reboot`.

### 2. Install the app

```sh
sudo apt install -y git
git clone https://github.com/TON_COMPTE/klipper-mini.git
cd klipper-mini
sudo sh install.sh
```

The script installs the Python dependencies, copies the app to `/opt/klipper-mini`, enables the `klipper-mini` service and disables the login console on the screen (`tty1`). SSH keeps working.

### 3. Set the language to English

The interface is in French by default. Run `sudo systemctl edit klipper-mini`, add the lines below, then `sudo systemctl restart klipper-mini`:

```ini
[Service]
Environment=UI_LANG=en
```

### 4. Calibrate

On first start, touch the four crosses. To show this first calibration in English, set the language, then run `sudo rm /var/lib/klipper-mini/calib.json` and restart the service.

## Usage

- **Z-offset**: Status tab, `Z-OFFSET` button. Home first.
- **Extruder**: Move tab, `Extr.` button. The nozzle must be hot, and the print paused or stopped.
- **Recalibrate**: press the top-left corner for more than 4 s, then release.

The Z-offset is lost when Klipper restarts. To keep it, after the print, in the Mainsail or Fluidd console: `Z_OFFSET_APPLY_PROBE` (probe) or `Z_OFFSET_APPLY_ENDSTOP` (endstop), then `SAVE_CONFIG`.

## Configuration

- Preheat presets: `PRESETS` list at the top of `klipper_mini.py`, then run `sudo sh install.sh` again.
- Variables `UI_LANG`, `MOONRAKER_URL`, `MOONRAKER_API_KEY`, `CALIB_FILE`: set them with `sudo systemctl edit klipper-mini`.

## Update and uninstall

While not printing:

```sh
git pull && sudo sh install.sh     # update
sudo sh uninstall.sh               # uninstall
```

The script messages are in French.

## Troubleshooting

Logs (messages are in French): `journalctl -u klipper-mini -b -n 50`

| Problem | Fix |
|---|---|
| `Aucun framebuffer 320x240 trouvé` (no 320x240 framebuffer) | Check the `dtoverlay`, then `dmesg \| grep -i ili9` |
| `Aucun écran tactile trouvé` (no touchscreen, resistive) | `sudo modprobe stmpe_ts` then `echo stmpe_ts \| sudo tee /etc/modules-load.d/stmpe-ts.conf` |
| Error 401 | Add `127.0.0.1` to `trusted_clients` in `moonraker.conf` |
| Taps are offset | Recalibrate, or `sudo rm /var/lib/klipper-mini/calib.json` then `sudo systemctl restart klipper-mini` |

## ADXL345 accelerometer

The PiTFT takes SPI0, so it conflicts with an ADXL345 wired to the same pins. Two options:

**A. Unplug the screen while measuring.** Comment out the `dtoverlay=pitft28-...` line, power off the Pi, wire the ADXL345, power on. Afterwards restore the setup and comment out `[adxl345]` and `[resonance_tester]`.

**B. Use SPI1** (untested with this project; pins 35 to 40 must be reachable). In `config.txt`:

```ini
dtoverlay=spi1-1cs,cs0_pin=16
```

| ADXL345 | Physical pin |
|---|---|
| VCC (3.3 V) | 17 |
| GND | 39 |
| CS | 36 (GPIO16) |
| SDO | 35 (GPIO19) |
| SDA | 38 (GPIO20) |
| SCL | 40 (GPIO21) |

In `printer.cfg`, with the Linux MCU `[mcu rpi]` set up:

```ini
[adxl345]
cs_pin: rpi:None
spi_bus: spidev1.0
```

## Warning

This app controls a machine that heats up and moves. Use at your own risk: keep an eye on the printer, and do not rely on the STOP button as your only safety.
