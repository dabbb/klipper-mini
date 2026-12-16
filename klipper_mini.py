#!/usr/bin/env python3
"""Mini interface tactile 320x240 pour Klipper (via Moonraker).

Dessine directement dans le framebuffer (pas de X11) et lit le tactile via evdev.
"""
import fcntl
import json
import os
import queue
import select
import statistics
import textwrap
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# ---------------- Réglages ----------------
MOONRAKER = os.environ.get("MOONRAKER_URL", "http://127.0.0.1:7125")
API_KEY = os.environ.get("MOONRAKER_API_KEY", "")
CALIB_FILE = Path(os.environ.get("CALIB_FILE", "/var/lib/klipper-mini/calib.json"))
PRESETS = [("PLA", 200, 60), ("PETG", 235, 80)]  # nom, buse, plateau

W, H = 320, 240
BG, FG, DIM = (16, 18, 24), (235, 235, 235), (140, 145, 160)
BTN, BLUE, RED, GREEN, ORANGE = (48, 54, 70), (40, 100, 190), (190, 45, 45), (40, 140, 80), (200, 120, 30)
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONTS = {s: ImageFont.truetype(FONT_PATH, s) for s in (12, 14, 18, 30)}


# Langue de l'interface : "fr" (défaut) ou "en"
LANG = os.environ.get("UI_LANG", "fr")
EN = {
    "Connexion à Moonraker...": "Connecting to Moonraker...", "Commande refusée : ": "Command rejected: ",
    "ARRÊT NON ENVOYÉ : ": "STOP NOT SENT: ", "OUI": "YES", "NON": "NO", "hors ligne": "offline",
    "Arrêt d'urgence ?": "Emergency stop?", "État": "Status", "Bouger": "Move", "Chauffe": "Heat",
    "Fichiers": "Files", "Buse": "Nozzle", "Plateau": "Bed", "Prête à imprimer": "Ready to print",
    "REPRENDRE": "RESUME", "ANNULER": "CANCEL", "Annuler l'impression ?": "Cancel the print?",
    "Fais d'abord un homing": "Home first", "▲ Monter": "▲ Up", "▼ Descendre": "▼ Down",
    "Buse trop froide : préchauffe d'abord": "Nozzle too cold: preheat first",
    "Mets l'impression en pause": "Pause the print first", "Extruder": "Extrude", "Rétracter": "Retract",
    "Impossible pendant une impression": "Not available while printing",
    "Verrouillé pendant l'impression": "Locked while printing", "Aucun fichier G-code": "No G-code file",
    "Une impression est déjà en cours": "A print is already running", "Imprimer": "Print",
    "Touche la croix": "Touch the cross",
}


def tr(text):
    return EN.get(text, text) if LANG == "en" else text


# ---------------- Moonraker ----------------
def api(path, params=None, post=False, timeout=5):
    url = MOONRAKER + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, method="POST" if post else "GET")
    if API_KEY:
        req.add_header("X-Api-Key", API_KEY)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)["result"]


class Printer:
    def __init__(self):
        self.data = {}
        self.state = "offline"  # état de Klipper : ready, startup, shutdown, error
        self.message = tr("Connexion à Moonraker...")
        self.error = ""
        self.busy = False
        self.estimated, self.estimated_for = None, None
        self.commands = queue.Queue()

    def start(self):
        threading.Thread(target=self._poll, daemon=True).start()
        threading.Thread(target=self._work, daemon=True).start()

    def _poll(self):
        while True:
            try:
                info = api("/printer/info")
                self.message = info.get("state_message", "")
                if info["state"] == "ready":
                    q = "print_stats&virtual_sdcard&extruder&heater_bed&toolhead&gcode_move"
                    self.data = api("/printer/objects/query?" + q)["status"]
                self.state = info["state"]
                self.update_estimate()
            except Exception as e:
                self.state, self.message = "offline", str(e)
            time.sleep(1)

    def update_estimate(self):
        """Lit la durée estimée par le trancheur, une fois par impression."""
        if self.job not in ("printing", "paused"):
            self.estimated, self.estimated_for = None, None
            return
        name = self.get("print_stats", "filename", "")
        if name == self.estimated_for:
            return
        try:
            meta = api("/server/files/metadata", {"filename": name})
            self.estimated, self.estimated_for = meta.get("estimated_time"), name
        except Exception:
            self.estimated = None  # métadonnées pas encore prêtes : nouvel essai au tour suivant

    def _work(self):
        while True:
            path, params = self.commands.get()
            try:
                api(path, params, post=True, timeout=300)  # un homing peut être long
                self.error = ""
            except Exception as e:
                self.error = tr("Commande refusée : ") + str(e)
            self.busy = False

    def send(self, path, params=None):
        if not self.busy:  # évite d'empiler les commandes si on tapote
            self.busy = True
            self.commands.put((path, params))

    def gcode(self, script):
        self.send("/printer/gcode/script", {"script": script})

    def emergency_stop(self):
        # ne passe pas par la file d'attente : doit partir même si une commande bloque
        def run():
            try:
                api("/printer/emergency_stop", post=True)
            except Exception as e:
                self.error = tr("ARRÊT NON ENVOYÉ : ") + str(e)
        threading.Thread(target=run, daemon=True).start()

    def get(self, obj, key, default=0):
        return self.data.get(obj, {}).get(key, default)

    @property
    def job(self):
        return self.get("print_stats", "state", "standby")


# ---------------- Interface ----------------
class UI:
    def __init__(self, printer):
        self.p = printer
        self.page = "status"
        self.buttons = []  # (rectangle, action)
        self.confirm = None  # (texte, action)
        self.step = 10
        self.zstep = 0.025
        self.length = 10
        self.files = []
        self.file_index = 0

    def button(self, box, label, action, color=BTN, size=14):
        self.draw.rounded_rectangle(box, radius=6, fill=color)
        x0, y0, x1, y1 = box
        self.draw.text(((x0 + x1) / 2, (y0 + y1) / 2), tr(label), font=FONTS[size], fill=FG, anchor="mm")
        self.buttons.append((box, action))

    def text(self, x, y, s, size=14, color=FG, anchor="la"):
        self.draw.text((x, y), tr(s), font=FONTS[size], fill=color, anchor=anchor)

    def ask(self, question, action):
        self.confirm = (tr(question), action)

    def tap(self, x, y):
        for (x0, y0, x1, y1), action in reversed(self.buttons):
            if x0 <= x <= x1 and y0 <= y <= y1:
                action()
                return

    def show(self, page):
        self.page = page
        if page == "files":
            try:
                files = api("/server/files/list", {"root": "gcodes"})
                files.sort(key=lambda f: f["modified"], reverse=True)
                self.files = [f["path"] for f in files]
                self.file_index = 0
            except Exception as e:
                self.p.error = str(e)

    def render(self):
        img = Image.new("RGB", (W, H), BG)
        self.draw = ImageDraw.Draw(img)
        self.buttons = []
        p = self.p
        if self.confirm:
            question, action = self.confirm

            def yes():
                self.confirm = None
                action()

            self.text(160, 60, question[:36], 14, anchor="mm")
            self.button((20, 120, 150, 190), "OUI", yes, RED, 18)
            self.button((170, 120, 300, 190), "NON", lambda: setattr(self, "confirm", None), BTN, 18)
            return img

        title = {"ready": p.job, "offline": tr("hors ligne")}.get(p.state, p.state)
        self.text(8, 14, title.upper() + ("…" if p.busy else ""), 14, DIM, "lm")
        self.button((240, 2, 318, 28), "STOP",
                    lambda: self.ask("Arrêt d'urgence ?", p.emergency_stop), RED)

        if p.state != "ready":
            msg = p.message.replace("\n", " ")
            for i, line in enumerate(textwrap.wrap(msg, 40)[:6]):
                self.text(8, 45 + i * 18, line, 12)
            if p.state in ("shutdown", "error"):
                self.button((60, 160, 260, 210), "FIRMWARE RESTART",
                            lambda: p.send("/printer/firmware_restart"), ORANGE)
            return img

        getattr(self, "page_" + self.page)()
        if self.page in ("move", "extrude"):  # bascule Axes / Extrudeur dans l'en-tête
            for x, key, label in ((106, "move", "Axes"), (171, "extrude", "Extr.")):
                self.button((x, 2, x + 61, 28), label, lambda k=key: self.show(k),
                            BLUE if key == self.page else BTN, 12)
        current = "move" if self.page == "extrude" else self.page
        for i, (key, label) in enumerate([("status", "État"), ("move", "Bouger"),
                                          ("heat", "Chauffe"), ("files", "Fichiers")]):
            self.button((i * 80 + 1, 198, i * 80 + 78, 238), label,
                        lambda k=key: self.show(k), BLUE if key == current else BTN)
        if p.error:
            self.draw.rectangle((0, 178, W, 196), fill=RED)
            self.text(4, 187, p.error[:42], 12, anchor="lm")
            self.buttons.append(((0, 178, W, 196), lambda: setattr(p, "error", "")))
        return img

    def temps(self, y):
        p = self.p
        for x, name, obj in ((8, "Buse", "extruder"), (168, "Plateau", "heater_bed")):
            self.text(x, y, name, 12, DIM)
            self.text(x, y + 15, f"{p.get(obj, 'temperature'):.0f}/{p.get(obj, 'target'):.0f}°", 30)

    def page_status(self):
        p = self.p
        self.temps(34)
        if p.job not in ("printing", "paused"):
            self.text(160, 115, "Prête à imprimer", 18, DIM, "mm")
            self.button((85, 145, 235, 188), "Z-OFFSET", lambda: self.show("zoffset"), BLUE)
            return
        progress = p.get("virtual_sdcard", "progress")
        def hm(seconds):
            minutes = int(seconds // 60)
            return f"{minutes // 60}h{minutes % 60:02d}"

        total = hm(p.estimated) if p.estimated else "--"
        times = f"{hm(p.get('print_stats', 'print_duration'))} / {total}"
        self.text(8, 88, p.get("print_stats", "filename", "")[:36], 12)
        self.draw.rectangle((8, 108, 312, 124), outline=DIM)
        self.draw.rectangle((10, 110, 10 + int(300 * progress), 122), fill=GREEN)
        self.text(8, 130, f"{progress * 100:.0f} %", 14)
        self.text(312, 130, times, 14, anchor="ra")
        if p.job == "printing":
            self.button((4, 150, 104, 192), "PAUSE", lambda: p.send("/printer/print/pause"), ORANGE)
        else:
            self.button((4, 150, 104, 192), "REPRENDRE", lambda: p.send("/printer/print/resume"), GREEN)
        self.button((110, 150, 210, 192), "Z-OFFSET", lambda: self.show("zoffset"), BLUE)
        self.button((216, 150, 316, 192), "ANNULER",
                    lambda: self.ask("Annuler l'impression ?", lambda: p.send("/printer/print/cancel")), RED)

    def page_zoffset(self):
        p = self.p
        offset = p.get("gcode_move", "homing_origin", [0, 0, 0, 0])[2]
        self.text(160, 45, "Z-offset (babystep)", 12, DIM, "mm")
        self.text(160, 70, f"{offset:+.3f} mm", 30, anchor="mm")

        def adjust(sign):
            if "z" not in p.get("toolhead", "homed_axes", ""):
                p.error = tr("Fais d'abord un homing") + " (Z)"
                return
            p.gcode(f"SET_GCODE_OFFSET Z_ADJUST={sign * self.zstep:+.3f} MOVE=1")

        self.button((8, 92, 156, 142), "▲ Monter", lambda: adjust(1), BTN, 18)
        self.button((164, 92, 312, 142), "▼ Descendre", lambda: adjust(-1), BTN, 18)
        for i, step in enumerate((0.01, 0.025, 0.05)):
            x = 8 + i * 103
            self.button((x, 150, x + 98, 176), f"{step}mm", lambda s=step: setattr(self, "zstep", s),
                        GREEN if step == self.zstep else BTN, 12)

    def extrude(self, sign):
        p = self.p
        if not p.get("extruder", "can_extrude", False):
            p.error = tr("Buse trop froide : préchauffe d'abord")
            return
        p.gcode(f"SAVE_GCODE_STATE NAME=mini\nM83\nG1 E{sign * self.length} F300\n"
                "RESTORE_GCODE_STATE NAME=mini")

    def page_extrude(self):
        self.temps(34)
        if self.p.job == "printing":
            self.text(160, 130, "Mets l'impression en pause", 14, DIM, "mm")
            return
        self.button((8, 90, 156, 138), "Extruder", lambda: self.extrude(1), GREEN, 18)
        self.button((164, 90, 312, 138), "Rétracter", lambda: self.extrude(-1), ORANGE, 18)
        for i, length in enumerate((5, 10, 50)):
            x = 8 + i * 103
            self.button((x, 146, x + 98, 176), f"{length}mm", lambda v=length: setattr(self, "length", v),
                        GREEN if length == self.length else BTN, 12)

    def move(self, axis, sign):
        if axis.lower() not in self.p.get("toolhead", "homed_axes", ""):
            self.p.error = tr("Fais d'abord un homing") + f" ({axis})"
            return
        speed = 600 if axis == "Z" else 3000
        self.p.gcode(f"SAVE_GCODE_STATE NAME=mini\nG91\nG1 {axis}{sign * self.step} F{speed}\n"
                     "RESTORE_GCODE_STATE NAME=mini")

    def page_move(self):
        if self.p.job in ("printing", "paused"):
            self.text(160, 110, "Impossible pendant une impression", 14, DIM, "mm")
            return

        def arrow(col, row, label, axis, sign):
            x, y = 4 + col * 64, 34 + row * 54
            self.button((x, y, x + 60, y + 50), label, lambda: self.move(axis, sign))

        arrow(1, 0, "Y+", "Y", 1)
        arrow(0, 1, "X-", "X", -1)
        arrow(2, 1, "X+", "X", 1)
        arrow(1, 2, "Y-", "Y", -1)
        arrow(3, 0, "Z+", "Z", 1)
        arrow(3, 2, "Z-", "Z", -1)
        self.button((68, 88, 128, 138), "HOME", lambda: self.p.gcode("G28"), BLUE)
        for i, step in enumerate((0.1, 1, 10)):
            y = 34 + i * 54
            self.button((262, y, 316, y + 50), f"{step}mm", lambda s=step: setattr(self, "step", s),
                        GREEN if step == self.step else BTN, 12)

    def page_heat(self):
        p = self.p
        self.temps(34)
        if p.job in ("printing", "paused"):
            self.text(160, 130, "Verrouillé pendant l'impression", 14, DIM, "mm")
            return
        choices = PRESETS + [("OFF", 0, 0)]
        width = W // len(choices)
        for i, (name, nozzle, bed) in enumerate(choices):
            script = (f"SET_HEATER_TEMPERATURE HEATER=extruder TARGET={nozzle}\n"
                      f"SET_HEATER_TEMPERATURE HEATER=heater_bed TARGET={bed}")
            self.button((i * width + 4, 100, (i + 1) * width - 4, 170), name,
                        lambda s=script: p.gcode(s), BLUE if name == "OFF" else ORANGE, 18)

    def page_files(self):
        if not self.files:
            self.text(160, 110, "Aucun fichier G-code", 14, DIM, "mm")
            return
        for i, name in enumerate(self.files[self.file_index:self.file_index + 4]):
            y = 32 + i * 41
            self.button((4, y, 266, y + 37), name if len(name) <= 28 else name[:27] + "…", lambda n=name: self.start_print(n), BTN, 12)

        def scroll(delta):
            self.file_index = max(0, min(self.file_index + delta, max(0, len(self.files) - 4)))

        self.button((272, 32, 316, 110), "▲", lambda: scroll(-4), BTN, 18)
        self.button((272, 114, 316, 192), "▼", lambda: scroll(4), BTN, 18)

    def start_print(self, name):
        if self.p.job in ("printing", "paused"):
            self.p.error = tr("Une impression est déjà en cours")
            return

        def go():
            self.p.send("/printer/print/start", {"filename": name})
            self.page = "status"

        self.ask(tr("Imprimer") + " " + name[:24] + " ?", go)


# ---------------- Écran ----------------
class Screen:
    def __init__(self):
        self.dev, self.w, self.h = self._find()
        sys_dir = Path("/sys/class/graphics") / self.dev.name
        self.bpp = int((sys_dir / "bits_per_pixel").read_text())
        self.stride = int((sys_dir / "stride").read_text())
        self.fb = open(self.dev, "r+b", buffering=0)
        try:  # passe la console en mode graphique (plus de curseur ni de texte)
            self.tty = open("/dev/tty1", "rb")
            fcntl.ioctl(self.tty, 0x4B3A, 1)  # KDSETMODE, KD_GRAPHICS
        except OSError:
            pass

    def _find(self):
        for d in sorted(Path("/sys/class/graphics").glob("fb[0-9]*")):
            w, h = map(int, (d / "virtual_size").read_text().split(","))
            if {w, h} == {W, H}:
                return Path("/dev") / d.name, w, h
        raise SystemExit("Aucun framebuffer 320x240 trouvé : vérifie le dtoverlay du PiTFT")

    def show(self, img):
        if (self.w, self.h) == (H, W):  # overlay sans rotation
            img = img.transpose(Image.Transpose.ROTATE_90)
        a = np.asarray(img)
        if self.bpp == 16:
            r, g, b = (a[..., i].astype(np.uint16) for i in range(3))
            raw = ((r >> 3) << 11 | (g >> 2) << 5 | (b >> 3)).astype("<u2")
        else:
            raw = np.dstack((a[..., ::-1], np.full(a.shape[:2], 255, np.uint8)))
        line = raw[0].nbytes
        out = np.zeros((self.h, self.stride), np.uint8)
        out[:, :line] = raw.reshape(self.h, -1).view(np.uint8)
        self.fb.seek(0)
        self.fb.write(out.tobytes())


# ---------------- Tactile ----------------
class Touch:
    def __init__(self):
        import evdev
        self.e = evdev.ecodes
        for path in evdev.list_devices():
            dev = evdev.InputDevice(path)
            axes = [code for code, _ in dev.capabilities().get(self.e.EV_ABS, [])]
            if self.e.ABS_X in axes or self.e.ABS_MT_POSITION_X in axes:
                self.dev = dev
                break
        else:
            raise SystemExit("Aucun écran tactile trouvé")
        self.x = self.y = None
        self.down = False
        self.samples, self.since = [], 0

    def read(self, timeout):
        """Renvoie (x_brut, y_brut, durée) quand le doigt est relâché, sinon None."""
        if not select.select([self.dev.fd], [], [], timeout)[0]:
            return None
        e, result = self.e, None
        for ev in self.dev.read():
            if ev.type == e.EV_ABS:
                if ev.code in (e.ABS_X, e.ABS_MT_POSITION_X):
                    self.x = ev.value
                elif ev.code in (e.ABS_Y, e.ABS_MT_POSITION_Y):
                    self.y = ev.value
                elif ev.code == e.ABS_MT_TRACKING_ID:
                    self.down = ev.value != -1
            elif ev.type == e.EV_KEY and ev.code == e.BTN_TOUCH:
                self.down = bool(ev.value)
            elif ev.type == e.EV_SYN and ev.code == e.SYN_REPORT:
                if self.down and self.x is not None and self.y is not None:
                    if not self.samples:
                        self.since = time.monotonic()
                    self.samples.append((self.x, self.y))
                elif not self.down and self.samples:
                    xs, ys = zip(*self.samples)  # médiane : filtre le bruit du résistif
                    result = (statistics.median(xs), statistics.median(ys),
                              time.monotonic() - self.since)
                    self.samples = []
        return result


# ---------------- Calibration ----------------
TARGETS = [(30, 30), (290, 30), (290, 210), (30, 210)]


def solve(raw, targets=TARGETS):
    """Transformation affine brut -> écran (gère rotation et inversion des axes)."""
    a = np.array([[x, y, 1] for x, y in raw], float)
    m = np.linalg.lstsq(a, np.array(targets, float), rcond=None)[0]
    error = np.abs(a @ m - np.array(targets)).max()
    return m, error


def calibrate(screen, touch):
    while True:
        raw = []
        for i, (x, y) in enumerate(TARGETS):
            img = Image.new("RGB", (W, H), BG)
            d = ImageDraw.Draw(img)
            d.text((160, 120), f"{tr('Touche la croix')} {i + 1}/4", font=FONTS[18], fill=FG, anchor="mm")
            d.line((x - 12, y, x + 12, y), fill=GREEN, width=2)
            d.line((x, y - 12, x, y + 12), fill=GREEN, width=2)
            screen.show(img)
            tap = None
            while tap is None:
                tap = touch.read(1)
            raw.append(tap[:2])
            time.sleep(0.3)
        m, error = solve(raw)
        if error < 20:
            CALIB_FILE.parent.mkdir(parents=True, exist_ok=True)
            CALIB_FILE.write_text(json.dumps(m.tolist()))
            return m


def main():
    screen, touch = Screen(), Touch()
    try:
        matrix = np.array(json.loads(CALIB_FILE.read_text()))
    except (OSError, ValueError):
        matrix = calibrate(screen, touch)
    printer = Printer()
    printer.start()
    ui = UI(printer)
    last = None
    while True:
        img = ui.render()
        frame = img.tobytes()
        if frame != last:  # n'écrit sur le SPI que si l'image change
            screen.show(img)
            last = frame
        tap = touch.read(0.25)
        if tap:
            x, y = np.array([tap[0], tap[1], 1]) @ matrix
            if tap[2] > 4 and y < 30 and x < 200:  # appui long en haut à gauche
                matrix = calibrate(screen, touch)
                last = None
            else:
                ui.tap(x, y)


if __name__ == "__main__":
    main()
