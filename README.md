# Klipper Mini

**Français** | [English](README.en.md)

Petite interface tactile **320×240** pour Klipper, pensée pour les Adafruit PiTFT 2,8" (ILI9341) sur un Raspberry Pi modeste.
Elle dessine directement dans le framebuffer (sans X11 ni bureau) et pilote Klipper via l'API Moonraker.

![Aperçu des écrans](docs/screenshots.png)

*Rendus avec des données simulées.*

## Fonctions

- Températures, progression, temps écoulé / temps total estimé par le trancheur
- Pause, reprise, annulation
- Z-offset (babystep) par pas de 0,01 / 0,025 / 0,05 mm
- Déplacement des axes et homing
- Extrusion / rétraction de 5, 10 ou 50 mm
- Préchauffage PLA / PETG et arrêt de la chauffe
- Lancement d'un fichier G-code
- Arrêt d'urgence et `FIRMWARE_RESTART`

## Matériel et compatibilité

| Élément | État |
|---|---|
| Raspberry Pi 2, Raspbian 13 (trixie) Lite | utilisé |
| PiTFT 2,8" résistif (STMPE610) | utilisé |
| PiTFT 2,8" capacitif (FT6206) | prévu, non testé |

## Prérequis

- Klipper et **Moonraker** installés (par exemple avec [KIAUH](https://github.com/dw-0/kiauh)). Test : `curl http://127.0.0.1:7125/printer/info`
- Dans `printer.cfg` : `[virtual_sdcard]` et `[pause_resume]`

## Installation

### 1. Activer l'écran

`sudo nano /boot/firmware/config.txt` (`/boot/config.txt` sur les anciens systèmes), puis ajouter à la fin, avec **une seule** des deux lignes `dtoverlay` :

```ini
[all]
dtparam=spi=on
dtparam=i2c_arm=on
# résistif (STMPE610)
dtoverlay=pitft28-resistive,rotate=90,speed=64000000,fps=30
# capacitif (FT6206)
#dtoverlay=pitft28-capacitive,rotate=90,speed=64000000,fps=30
```

Image à l'envers : utiliser `rotate=270`. Redémarrer avec `sudo reboot`.

### 2. Installer l'application

```sh
sudo apt install -y git
git clone https://github.com/TON_COMPTE/klipper-mini.git
cd klipper-mini
sudo sh install.sh
```

Le script installe les dépendances Python, copie l'application dans `/opt/klipper-mini`, active le service `klipper-mini` et désactive la console de connexion sur l'écran (`tty1`). SSH continue de fonctionner.

### 3. Calibrer

Au premier lancement, toucher les quatre croix.

## Utilisation

- **Z-offset** : onglet État, bouton `Z-OFFSET`. Un homing est nécessaire.
- **Extrudeur** : onglet Bouger, bouton `Extr.`. La buse doit être chaude, et l'impression en pause ou arrêtée.
- **Recalibrer** : appui de plus de 4 s en haut à gauche, puis relâcher.

Le Z-offset est perdu au redémarrage de Klipper. Pour le conserver, après l'impression, dans la console Mainsail ou Fluidd : `Z_OFFSET_APPLY_PROBE` (capteur) ou `Z_OFFSET_APPLY_ENDSTOP` (fin de course), puis `SAVE_CONFIG`.

## Configuration

- Interface en anglais : ajouter `Environment=UI_LANG=en` (voir ci-dessous).
- Préchauffages : liste `PRESETS` au début de `klipper_mini.py`, puis relancer `sudo sh install.sh`.
- Variables `MOONRAKER_URL`, `MOONRAKER_API_KEY`, `CALIB_FILE` : `sudo systemctl edit klipper-mini`, puis ajouter

```ini
[Service]
Environment=MOONRAKER_URL=http://127.0.0.1:7125
```

## Mise à jour et désinstallation

Hors impression :

```sh
git pull && sudo sh install.sh     # mise à jour
sudo sh uninstall.sh               # désinstallation
```

## Dépannage

Journaux : `journalctl -u klipper-mini -b -n 50`

| Problème | Solution |
|---|---|
| `Aucun framebuffer 320x240 trouvé` | Vérifier le `dtoverlay`, puis `dmesg \| grep -i ili9` |
| `Aucun écran tactile trouvé` (résistif) | `sudo modprobe stmpe_ts` puis `echo stmpe_ts \| sudo tee /etc/modules-load.d/stmpe-ts.conf` |
| Erreur 401 | Ajouter `127.0.0.1` à `trusted_clients` dans `moonraker.conf` |
| Appuis décalés | Recalibrer, ou `sudo rm /var/lib/klipper-mini/calib.json` puis `sudo systemctl restart klipper-mini` |

## Accéléromètre ADXL345

Le PiTFT occupe SPI0, il y a donc conflit avec un ADXL345 branché sur les mêmes broches. Deux solutions :

**A. Débrancher l'écran le temps de la mesure.** Commenter la ligne `dtoverlay=pitft28-...`, éteindre le Pi, brancher l'ADXL345, rallumer. Remettre ensuite la configuration et commenter `[adxl345]` et `[resonance_tester]`.

**B. Utiliser SPI1** (non testé avec ce projet ; les broches 35 à 40 doivent être accessibles). Dans `config.txt` :

```ini
dtoverlay=spi1-1cs,cs0_pin=16
```

| ADXL345 | Broche physique |
|---|---|
| VCC (3,3 V) | 17 |
| GND | 39 |
| CS | 36 (GPIO16) |
| SDO | 35 (GPIO19) |
| SDA | 38 (GPIO20) |
| SCL | 40 (GPIO21) |

Dans `printer.cfg`, avec le MCU Linux `[mcu rpi]` configuré :

```ini
[adxl345]
cs_pin: rpi:None
spi_bus: spidev1.0
```

## Avertissement

Cette application commande une machine qui chauffe et qui bouge. Utilisation à vos risques : surveillez l'imprimante, et ne comptez pas sur le bouton STOP comme seule sécurité.
