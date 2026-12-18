"""Boden Kommunfullmäktige Kontrollpanel.

Dubbelklicka på exe-filen och klicka på den som talar eller på en
textruta. Appen skriver vad som ska visas till data/aktuell_visning.json,
och overlay.html (en webbläsarkälla med "Lokal fil" i OBS) läser av filen
flera gånger i sekunden.

Själva kontrollpanelen (control.html) är inbakad i exe-filen. Allt som går
att ändra – listor, textrutor, ikoner, partier.js och overlay.html – ligger
i programmets mapp bredvid exe-filen.

Kör utan exe med:  python app.py   (använder programmappen bredvid källkod/)
Bygg om exe-filen med bygg_app.bat om du ändrar i källkoden.
"""

import filecmp
import json
import mimetypes
import os
import re
import shutil
import sys
import threading
import time

import webview

# Typsnittsfiler (Windows känner inte alltid till dem).
mimetypes.add_type("font/woff2", ".woff2")

APP_NAME = "Boden Kommunfullmäktige Kontrollpanel"

if getattr(sys, "frozen", False):
    # Exe: programmappen är där exe-filen ligger, de inbakade filerna
    # packas upp i en tillfällig mapp.
    ROOT = os.path.dirname(os.path.abspath(sys.executable))
    BUNDLE = sys._MEIPASS
else:
    # Utveckling: källkod/app.py använder programmappen bredvid.
    BUNDLE = os.path.dirname(os.path.abspath(__file__))
    ROOT = os.path.join(os.path.dirname(BUNDLE), APP_NAME)

CONTROL_FILE = os.path.join(BUNDLE, "control.html")
# Filer och mappar som återskapas från exe-filen om de saknas i programmappen.
RESTORABLE = ["overlay.html", "partier.js", "ikoner", "typsnitt"]
# Enskilda filer som alltid ska finnas, även i en ikonmapp från en äldre version.
REQUIRED_FILES = ["ikoner/bodens-kommun-vapen.png", "typsnitt/Inter.woff2"]

DATA_DIR = os.path.join(ROOT, "data")
DISPLAY_FILE = os.path.join(DATA_DIR, "aktuell_visning.json")
UI_FILE = os.path.join(DATA_DIR, "installningar.json")
PRESETS_FILE = os.path.join(DATA_DIR, "paus_presets.json")
STANDARD_PRESETS_FILE = os.path.join(DATA_DIR, "standard_presets.json")
# Scenerna: standardscenen (talare och textruta) och egna pausskärmar.
SCENES_FILE = os.path.join(DATA_DIR, "scener.json")
STANDARD_SCENE = "standard"
MAX_SCENES = 40
MAX_SCENE_NAME = 60
# Bilder och videor till pausskärmen kopieras hit så att de följer med
# programmappen, t.ex. till en USB-sticka.
MEDIA_DIR = os.path.join(ROOT, "paus")
MAX_NAME = 80
MAX_TEXT = 400
MAX_PAUSE_TEXT = 300

MAX_ELEMENTS = 30
CANVAS_W, CANVAS_H = 1920, 1080

# Pausskärmens element: texter, bilder och figurer som kan flyttas och
# skalas fritt. x och y är övre vänstra hörnet, i pixlar på en 1920 × 1080-yta.
# Listans ordning är lagerordningen: sist i listan ligger överst.
# "clock" visar datorns klocka och "countdown" en nedräkning till ett klockslag,
# båda som tt:mm. Deras "text" är en valfri text före tiden.
ELEMENT_TYPES = ("text", "image", "shape", "clock", "countdown")
ELEMENT_DEFAULTS = {
    "id": "",
    "type": "text",
    "live": True,        # False = syns bara i förhandsvisningen, inte i OBS
    "x": 0, "y": 0, "w": 400, "h": 100,
    "opacity": 100,
    # text
    "text": "", "fontSize": 64, "box": False, "boxOpacity": 60,
    "shadow": True, "shadowStrength": 65,
    # bild
    "src": "", "aspect": 1.0,  # aspect = bildens egna proportioner (bredd/höjd)
    # figur
    "shape": "rect", "color": "#1b1b1b",
    "radius": 0,         # rundade hörn på rektangeln, i pixlar
    "corners": "1111",   # vilka hörn som rundas: uppe v, uppe h, nere h, nere v
    # klocka och nedräkning
    "separator": ":",    # tecknet mellan timmar och minuter
    "target": "",        # nedräkningens klockslag, "tt:mm"
    "seconds": False,    # visa sekunder också (tt:mm:ss)
    # texter, klockor och nedräkningar
    "font": "",          # "" = standardtypsnittet, annars en nyckel i FONTS
    "textColor": "#ffffff",
}
# Typsnitt som finns på alla Windows-datorer (OBS använder datorns typsnitt),
# plus Inter som följer med programmet i typsnitt/.
FONTS = ("", "inter", "arial", "verdana", "tahoma", "trebuchet", "calibri", "bahnschrift",
         "georgia", "times", "cambria", "consolas", "impact")
ELEMENT_LIMITS = {
    "x": (-4000, 6000), "y": (-4000, 6000),
    "w": (10, 6000), "h": (10, 6000),
    "opacity": (0, 100),
    "fontSize": (8, 400), "boxOpacity": (0, 100), "shadowStrength": (0, 100),
    "radius": (0, 1000),
}
ELEMENT_SWITCHES = ("live", "box", "shadow", "seconds")
# "rounded" finns bara i äldre scener; den blir en rektangel med rundade hörn.
SHAPES = ("rect", "rounded", "ellipse")

# Bodens vapen (128 × 159) mitt på, och en text under.
DEFAULT_ELEMENTS = [
    dict(ELEMENT_DEFAULTS, id="logo", type="image", src="ikoner/bodens-kommun-vapen.png",
         aspect=round(128 / 159, 4), x=855, y=302, w=209, h=260),
    dict(ELEMENT_DEFAULTS, id="t1", type="text", text="Paus – sändningen fortsätter strax",
         x=410, y=733, w=1100, h=90),
]

PAUSE_DEFAULTS = {
    "visible": False,
    "elements": DEFAULT_ELEMENTS,
    "background": "",
    "zoom": 100,
    "bgX": 0,          # flytta bakgrunden höger (+) eller vänster (-), i procent av bredden
    "bgY": 0,          # flytta bakgrunden upp (+) eller ner (-), i procent av höjden
    "videoSpeed": 100, # bakgrundsvideons hastighet i procent (100 = 1x)
    "brightness": 50,  # 50 = normal, 0 = helt svart, 100 = helt vit
    "audio": "",       # ljudfil som loopar medan pausskärmen visas
    "audioOn": True,   # ljudet kan stängas av utan att filen tas bort
    "volume": 50,
    "blur": False,
    "blurAmount": 14,
}
# Tillåtna värden för reglagen: (minsta, största).
PAUSE_LIMITS = {
    "zoom": (20, 400),
    "bgX": (-150, 150),
    "bgY": (-150, 150),
    "videoSpeed": (10, 200),  # 0.1x – 2x
    "brightness": (0, 100),
    "volume": (0, 100),
    "blurAmount": (0, 60),
}
PAUSE_SWITCHES = ("visible", "blur", "audioOn")
# Bakgrundens läge och zoom dras med musen och behöver finare steg än hela procent.
PAUSE_DECIMALS = ("bgX", "bgY", "zoom")
# Äldre versioner hade bara en text med de här inställningarna.
OLD_TEXT_KEYS = {"text": "text", "textSize": "size", "textY": "y",
                 "textBox": "box", "textBoxOpacity": "boxOpacity"}
FILE_TYPES = {
    "logo": ("Bilder (*.png;*.jpg;*.jpeg;*.gif;*.webp;*.svg)",),
    "background": ("Bilder och video (*.png;*.jpg;*.jpeg;*.gif;*.webp;*.mp4;*.webm;*.mov;*.m4v)",),
    "audio": ("Ljud (*.mp3;*.wav;*.ogg;*.m4a;*.aac;*.flac;*.opus)",),
}

# De två sorters listor som appen hanterar.
KINDS = {
    "talare": {
        "folder": "listor",
        "field": "talare",
        "session": "senaste_talare.json",
    },
    "textrutor": {
        "folder": "textrutor",
        "field": "textrutor",
        "session": "senaste_textrutor.json",
    },
}


def read_json(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


# Appens anrop kan komma från flera trådar samtidigt; en fil skrivs i taget.
_write_lock = threading.Lock()


def write_json(path, data):
    """Skriver först till en tillfällig fil så att OBS aldrig läser en halv fil."""
    with _write_lock:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        # OBS kan ha filen öppen ett ögonblick medan den läses.
        for _ in range(25):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                time.sleep(0.02)
        os.replace(tmp, path)


def kind_info(kind):
    if kind not in KINDS:
        raise ValueError(f"Okänd listtyp: {kind}")
    return KINDS[kind]


def kind_folder(kind):
    return os.path.join(ROOT, kind_info(kind)["folder"])


def safe_file_name(name):
    """Gör om ett listnamn till ett säkert filnamn, t.ex. 'KF oktober.json'."""
    name = re.sub(r"[^\w\s\-().,]", "", str(name), flags=re.UNICODE)
    name = re.sub(r"\s+", " ", name).strip(" .")[:60]
    return (name or "Lista") + ".json"


def list_path(kind, file_name):
    """Returnerar sökvägen i listans mapp, eller None om namnet är ogiltigt."""
    if not isinstance(file_name, str) or not file_name.lower().endswith(".json"):
        return None
    if safe_file_name(file_name[:-5]) != file_name:
        return None
    return os.path.join(kind_folder(kind), file_name)


def inside_root(path):
    """True om sökvägen ligger i programmappen."""
    root = os.path.realpath(ROOT)
    try:
        return os.path.commonpath([os.path.realpath(path), root]) == root
    except ValueError:  # t.ex. en annan enhet
        return False


def relative_media_path(value):
    """Godkänner bara relativa sökvägar inom programmappen, t.ex. 'paus/bild.jpg'."""
    if not isinstance(value, str):
        return None
    value = value.replace("\\", "/").strip()
    if value == "":
        return ""
    if os.path.isabs(value) or ".." in value.split("/"):
        return None
    return value


def clamp(value, limits, decimals=0):
    """Ett tal inom (minsta, största), eller None om värdet är ogiltigt.

    Utan decimaler blir det ett heltal.
    """
    low, high = limits
    try:
        number = float(value)
        if number != number:  # NaN
            return None
        number = min(high, max(low, number))
        return round(number, decimals) if decimals else int(round(number))
    except (TypeError, ValueError):
        return None


def clean_element(item, number):
    """Kontrollerar ett element på pausskärmen (text, bild eller figur)."""
    result = dict(ELEMENT_DEFAULTS, id=f"e{number}")
    if not isinstance(item, dict):
        return None
    for key, value in item.items():
        if key in ELEMENT_LIMITS:
            value = clamp(value, ELEMENT_LIMITS[key])
            if value is None:
                continue
        elif key in ELEMENT_SWITCHES:
            value = bool(value)
        elif key == "type":
            if value not in ELEMENT_TYPES:
                return None
        elif key == "text":
            value = str(value)[:MAX_PAUSE_TEXT]
        elif key == "id":
            value = re.sub(r"[^\w-]", "", str(value))[:24] or result["id"]
        elif key == "src":
            value = relative_media_path(value)
            if value is None:
                continue
        elif key == "aspect":
            try:
                value = min(50.0, max(0.02, round(float(value), 4)))
            except (TypeError, ValueError):
                continue
        elif key == "shape":
            if value not in SHAPES:
                continue
        elif key in ("color", "textColor"):
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(value)):
                continue
        elif key == "font":
            if value not in FONTS:
                continue
        elif key == "corners":
            value = str(value)
            if not re.fullmatch(r"[01]{4}", value):
                continue
        elif key == "separator":
            value = re.sub(r"[\x00-\x1f]", "", str(value))[:3]
        elif key == "target":
            value = str(value)[:5]
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
                value = ""
        else:
            continue
        result[key] = value
    # Äldre "rundad rektangel" = rektangel med 24 px rundade hörn.
    if result["shape"] == "rounded":
        result["shape"] = "rect"
        if "radius" not in item:
            result["radius"] = 24
    return result


def image_aspect(path):
    """Bredd/höjd för en PNG- eller JPEG-bild i programmappen, annars 1."""
    try:
        with open(os.path.join(ROOT, path), "rb") as f:
            data = f.read(64 * 1024)
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
            return width / height
        if data[:2] == b"\xff\xd8":
            i = 2
            while i + 9 < len(data):
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                length = int.from_bytes(data[i + 2:i + 4], "big")
                if marker in (0xC0, 0xC1, 0xC2):
                    height = int.from_bytes(data[i + 5:i + 7], "big")
                    width = int.from_bytes(data[i + 7:i + 9], "big")
                    return width / height
                i += 2 + length
    except (OSError, ZeroDivisionError):
        pass
    return 1.0


def upgrade_pause(settings):
    """Gör om pausskärmar från äldre versioner till listan "elements".

    Äldre versioner hade en logga (logo, logoSize, logoY i procent) och
    texter (en enda text, eller listan "texts" med höjd i procent).
    """
    if not isinstance(settings, dict) or "elements" in settings:
        return settings
    s = dict(settings)
    # Allra äldsta: en enda text.
    old = {new: s[key] for key, new in OLD_TEXT_KEYS.items() if key in s}
    if old and "texts" not in s:
        s["texts"] = [dict(old, id="t1", shadow=not old.get("box", False))]
    if "texts" not in s and "logo" not in s:
        return s  # bara en vanlig ändring, inget att göra om

    elements = []
    logo = s.get("logo", "")
    if isinstance(logo, str) and logo:
        h = clamp(s.get("logoSize", 260), (20, 1000)) or 260
        w = round(h * image_aspect(logo))
        cy = (clamp(s.get("logoY", 40), (0, 100)) or 40) / 100 * CANVAS_H
        elements.append(dict(id="logo", type="image", src=logo, aspect=round(w / h, 4),
                             x=round(CANVAS_W / 2 - w / 2), y=round(cy - h / 2), w=w, h=h))
    for i, t in enumerate(s.get("texts") or []):
        if not isinstance(t, dict):
            continue
        size = clamp(t.get("size", 64), (8, 400)) or 64
        text = str(t.get("text", ""))
        lines = text.split("\n")
        longest = max((len(line) for line in lines), default=1)
        # Ungefärlig storlek på den gamla texten, så att den hamnar där den var.
        w = min(1700, max(200, round(longest * size * 0.55 + size * 1.6)))
        h = round(size * 1.25 * len(lines) + size * 0.6)
        cy = (clamp(t.get("y", 72), (0, 100)) or 0) / 100 * CANVAS_H
        elements.append(dict(
            id=t.get("id") or f"t{i + 1}", type="text", text=text, fontSize=size,
            live=t.get("live", True), box=t.get("box", False),
            boxOpacity=t.get("boxOpacity", 60), shadow=t.get("shadow", True),
            shadowStrength=t.get("shadowStrength", 65),
            x=round(CANVAS_W / 2 - w / 2), y=round(cy - h / 2), w=w, h=h))
    upgraded = {k: v for k, v in s.items()
                if k not in ("texts", "logo", "logoSize", "logoY", *OLD_TEXT_KEYS)}
    upgraded["elements"] = elements
    return upgraded


def clean_scene_name(name):
    return re.sub(r"\s+", " ", str(name or "")).strip()[:MAX_SCENE_NAME].rstrip()


def clean_pause(current, changes):
    """Slår ihop nya pausinställningar med de gamla och kontrollerar värdena."""
    result = dict(current)
    for key, value in (upgrade_pause(changes) or {}).items():
        if key not in PAUSE_DEFAULTS:
            continue
        if key in PAUSE_LIMITS:
            value = clamp(value, PAUSE_LIMITS[key], 1 if key in PAUSE_DECIMALS else 0)
            if value is None:
                continue
        elif key in PAUSE_SWITCHES:
            value = bool(value)
        elif key == "elements":
            if not isinstance(value, list):
                continue
            cleaned = (clean_element(item, i + 1) for i, item in enumerate(value))
            value = [item for item in cleaned if item][:MAX_ELEMENTS]
        else:
            value = relative_media_path(value)
            if value is None:
                continue
        result[key] = value
    return result


def import_media(source):
    """Kopierar en vald fil till mappen paus och returnerar den relativa sökvägen.

    Filer som redan ligger i programmappen används där de är.
    """
    if inside_root(source):
        return os.path.relpath(source, ROOT).replace("\\", "/")

    os.makedirs(MEDIA_DIR, exist_ok=True)
    base, ext = os.path.splitext(os.path.basename(source))
    target = os.path.join(MEDIA_DIR, base + ext)
    number = 2
    # Samma fil igen återanvänds, en annan fil med samma namn får ett nummer.
    while os.path.exists(target) and not filecmp.cmp(source, target, shallow=True):
        target = os.path.join(MEDIA_DIR, f"{base} ({number}){ext}")
        number += 1
    if not os.path.exists(target):
        shutil.copy2(source, target)
    return os.path.relpath(target, ROOT).replace("\\", "/")


class Api:
    """Funktionerna som kontrollpanelen (control.html) anropar."""

    def __init__(self):
        self._lock = threading.Lock()
        self._window = None  # Sätts i main(), behövs för fildialogen.
        self._display = {
            "talare": {"name": "", "party": ""},
            "textruta": {"text": ""},
            # layout: "sida" = talaren till vänster om textrutan,
            #         "ovanfor" = talaren ovanför en alltid bred textruta.
            "installningar": {"autoBredd": True, "datum": "", "visaDatum": True,
                              "layout": "sida",
                              # loggan i textrutans svarta fält ("" = inget fält)
                              "textrutaLogga": "ikoner/bodens-kommun-logotyp-beskuren.png",
                              # standardscenens bakgrundsfärg ("" = genomskinlig, kameran syns)
                              "standardBakgrund": ""},
            "paus": dict(PAUSE_DEFAULTS),
        }
        try:
            saved = read_json(DISPLAY_FILE)
            for key in ("talare", "textruta", "installningar"):
                if isinstance(saved.get(key), dict):
                    self._display[key].update(saved[key])
            self._display["paus"] = clean_pause(PAUSE_DEFAULTS, saved.get("paus"))
            if isinstance(saved.get("scen"), str):
                self._display["scen"] = saved["scen"]
        except (OSError, ValueError, AttributeError):
            pass
        self._scenes = self._load_scenes()
        # Standardscenens egna element (bilder, texter, figurer, klockor).
        self._display["standard"] = self._scenes["standard"]
        # Den aktiva scenen måste finnas, annars visas standardscenen.
        if not self._display["paus"].get("visible") or not self._find_scene(self._display.get("scen")):
            self._display["scen"] = STANDARD_SCENE
            self._display["paus"]["visible"] = False

    # ---------- Det som visas i OBS ----------

    def _write_display(self):
        with self._lock:
            write_json(DISPLAY_FILE, {**self._display, "updatedAt": time.time()})
        return True

    def get_display(self):
        return self._display

    def set_speaker(self, name, party):
        self._display["talare"] = {"name": str(name or "")[:MAX_NAME],
                                   "party": str(party or "")[:30]}
        return self._write_display()

    def set_textbox(self, text, show_date=False):
        # show_date: textrutans eget val "Visa datum" i appen.
        self._display["textruta"] = {"text": str(text or "")[:MAX_TEXT],
                                     "datum": bool(show_date)}
        return self._write_display()

    def set_options(self, options):
        if isinstance(options, dict):
            if "autoBredd" in options:
                self._display["installningar"]["autoBredd"] = bool(options["autoBredd"])
            if "datum" in options:
                # Datumet längst till höger i textrutorna, skrivs för hand.
                self._display["installningar"]["datum"] = str(options["datum"] or "")[:40]
            if "visaDatum" in options:
                self._display["installningar"]["visaDatum"] = bool(options["visaDatum"])
            if options.get("layout") in ("sida", "ovanfor"):
                self._display["installningar"]["layout"] = options["layout"]
            if "standardBakgrund" in options:
                color = str(options["standardBakgrund"] or "")
                if color == "" or re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                    self._display["installningar"]["standardBakgrund"] = color.lower()
            if "textrutaLogga" in options:
                logo = relative_media_path(options["textrutaLogga"])
                if logo is not None:
                    self._display["installningar"]["textrutaLogga"] = logo
        return self._write_display()

    def set_pause(self, settings):
        self._display["paus"] = clean_pause(self._display["paus"], settings)
        self._write_display()
        return self._display["paus"]

    def clear_all(self):
        """Släcker allt i OBS. Pausskärmens inställningar sparas till nästa gång."""
        self._display["talare"] = {"name": "", "party": ""}
        self._display["textruta"] = {"text": ""}
        self._display["paus"]["visible"] = False
        self._display["scen"] = STANDARD_SCENE
        return self._write_display()

    # ---------- Scener ----------

    @staticmethod
    def _scene_settings(settings):
        """En scens utseende: allt i pausskärmen utom om den visas."""
        cleaned = clean_pause(PAUSE_DEFAULTS, settings)
        cleaned.pop("visible", None)
        return cleaned

    def _load_scenes(self):
        try:
            data = read_json(SCENES_FILE)
        except (OSError, ValueError):
            data = None
        if not isinstance(data, dict) or not isinstance(data.get("scener"), list):
            # Första gången: pausskärmen från tidigare versioner blir första scenen.
            data = {"standardNamn": "Standard",
                    "scener": [{"id": "s1", "namn": "Pausskärm", "settings": self._display["paus"]}]}
        result = self._clean_scenes(data)
        write_json(SCENES_FILE, result)
        return result

    def _clean_scenes(self, data):
        """Kontrollerar en hel scenlista (från fil eller från Ångra/Gör om)."""
        scenes = []
        for item in data["scener"][:MAX_SCENES]:
            if not isinstance(item, dict):
                continue
            scene_id = re.sub(r"[^a-z0-9]", "", str(item.get("id", "")))[:20]
            if not scene_id or scene_id == STANDARD_SCENE or any(s["id"] == scene_id for s in scenes):
                scene_id = self._new_scene_id(scenes)
            scenes.append({"id": scene_id,
                           "namn": clean_scene_name(item.get("namn")) or "Scen",
                           "settings": self._scene_settings(item.get("settings"))})
        return {"standardNamn": clean_scene_name(data.get("standardNamn")) or "Standard",
                "standard": self._standard_settings(data.get("standard")),
                "scener": scenes}

    @staticmethod
    def _standard_settings(settings):
        """Standardscenens utseende: bara element (talare och textruta styrs för sig)."""
        elements = settings.get("elements") if isinstance(settings, dict) else None
        if not isinstance(elements, list):
            return {"elements": []}
        cleaned = (clean_element(item, i + 1) for i, item in enumerate(elements))
        return {"elements": [item for item in cleaned if item][:MAX_ELEMENTS]}

    def restore_scenes(self, data):
        """Ersätter alla scener med ett tidigare läge (Ångra/Gör om).

        Visas en scen i OBS uppdateras den; finns den inte längre visas standardscenen.
        """
        if isinstance(data, dict) and isinstance(data.get("scener"), list):
            self._scenes = self._clean_scenes(data)
            self._save_scenes()
            self._display["standard"] = self._scenes["standard"]
            self._write_display()
            active = self._display.get("scen", STANDARD_SCENE)
            if active != STANDARD_SCENE:
                scene = self._find_scene(active)
                if scene:
                    self._display["paus"] = {**scene["settings"], "visible": True}
                    self._write_display()
                else:
                    self.activate_scene(STANDARD_SCENE)
        return self.list_scenes()

    @staticmethod
    def _new_scene_id(scenes):
        used = {s["id"] for s in scenes}
        n = len(scenes) + 1
        while f"s{n}" in used:
            n += 1
        return f"s{n}"

    def _find_scene(self, scene_id):
        return next((s for s in self._scenes["scener"] if s["id"] == scene_id), None)

    def _save_scenes(self):
        write_json(SCENES_FILE, self._scenes)

    def list_scenes(self):
        return {**self._scenes, "aktiv": self._display.get("scen", STANDARD_SCENE)}

    def add_scene(self, name=""):
        """Ny scen med standardutseendet. Returnerar scenen."""
        if len(self._scenes["scener"]) >= MAX_SCENES:
            return {"fel": f"Det får finnas högst {MAX_SCENES} scener."}
        scenes = self._scenes["scener"]
        scene = {"id": self._new_scene_id(scenes),
                 "namn": clean_scene_name(name) or f"Scen {len(scenes) + 1}",
                 "settings": self._scene_settings(PAUSE_DEFAULTS)}
        scenes.append(scene)
        self._save_scenes()
        return scene

    def rename_scene(self, scene_id, name):
        name = clean_scene_name(name)
        if not name:
            return {"fel": "Scenen måste ha ett namn."}
        if scene_id == STANDARD_SCENE:
            self._scenes["standardNamn"] = name
        else:
            scene = self._find_scene(scene_id)
            if not scene:
                return {"fel": "Scenen finns inte längre."}
            scene["namn"] = name
        self._save_scenes()
        return {"namn": name}

    def delete_scene(self, scene_id):
        """Standardscenen kan inte tas bort. Visas scenen går OBS till standardscenen."""
        if scene_id == STANDARD_SCENE:
            return False
        self._scenes["scener"] = [s for s in self._scenes["scener"] if s["id"] != scene_id]
        self._save_scenes()
        if self._display.get("scen") == scene_id:
            self.activate_scene(STANDARD_SCENE)
        return True

    def reorder_scenes(self, ids):
        """Ny ordning på scenerna (standardscenen ligger alltid först)."""
        if isinstance(ids, list):
            order = {scene_id: i for i, scene_id in enumerate(ids)}
            self._scenes["scener"].sort(key=lambda s: order.get(s["id"], len(order)))
            self._save_scenes()
        return [s["id"] for s in self._scenes["scener"]]

    def save_scene(self, scene_id, settings):
        """Sparar en scens utseende. Visas scenen i OBS uppdateras den direkt."""
        if scene_id == STANDARD_SCENE:
            # Standardscenens element syns i OBS hela tiden (under en pausskärm).
            self._scenes["standard"] = self._standard_settings(settings)
            self._save_scenes()
            self._display["standard"] = self._scenes["standard"]
            self._write_display()
            return self._scenes["standard"]
        scene = self._find_scene(scene_id)
        if not scene:
            return None
        scene["settings"] = self._scene_settings({**scene["settings"], **(settings or {})})
        self._save_scenes()
        if self._display.get("scen") == scene_id:
            self._display["paus"] = {**scene["settings"], "visible": True}
            self._write_display()
        return scene["settings"]

    def activate_scene(self, scene_id):
        """Visar en scen i OBS. Standardscenen = ingen pausskärm."""
        scene = self._find_scene(scene_id)
        if scene:
            self._display["paus"] = {**scene["settings"], "visible": True}
            self._display["scen"] = scene_id
        else:
            self._display["paus"]["visible"] = False
            self._display["scen"] = STANDARD_SCENE
        self._write_display()
        return self._display["scen"]

    # ---------- Pausskärmens filer ----------

    def choose_media(self, kind):
        """Låter användaren bläddra fram en logga eller bakgrund.

        Returnerar {"path": ...}, {"fel": ...} eller None om man avbröt.
        """
        if kind not in FILE_TYPES or self._window is None:
            return None
        chosen = self._window.create_file_dialog(
            webview.FileDialog.OPEN, file_types=FILE_TYPES[kind])
        if not chosen:
            return None
        source = chosen[0] if isinstance(chosen, (list, tuple)) else chosen
        try:
            return {"path": import_media(source)}
        except OSError as error:
            return {"fel": f"Kunde inte kopiera filen: {error}"}

    # ---------- Presets ----------
    # Två sorter: "paus" (pausscenernas utseende) och "standard"
    # (standardscenens element). De sparas i var sin fil.

    @staticmethod
    def _preset_file(kind):
        return STANDARD_PRESETS_FILE if kind == "standard" else PRESETS_FILE

    def _clean_preset(self, kind, settings):
        if kind == "standard":
            return self._standard_settings(settings)
        cleaned = clean_pause(PAUSE_DEFAULTS, settings)
        cleaned.pop("visible", None)
        return cleaned

    def _read_presets(self, kind="paus"):
        try:
            data = read_json(self._preset_file(kind))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def list_pause_presets(self, kind="paus"):
        """Alla sparade presets av en sort, i bokstavsordning."""
        presets = self._read_presets(kind)
        result = []
        for key, p in presets.items():
            if not isinstance(p, dict):
                continue
            # Presets från äldre versioner görs om till dagens format.
            settings = self._clean_preset(kind, p.get("settings"))
            result.append({"namn": p.get("namn", key), "settings": settings})
        return sorted(result, key=lambda p: p["namn"].lower())

    def save_pause_preset(self, name, settings, kind="paus"):
        """Sparar en scens utseende (inte om den visas) under ett namn."""
        name = re.sub(r"\s+", " ", str(name or "")).strip()[:60]
        if not name:
            return {"fel": "Skriv ett namn på presetet först."}
        cleaned = self._clean_preset(kind, settings)
        presets = self._read_presets(kind)
        key = name.lower()
        existed = key in presets
        presets[key] = {"namn": name, "settings": cleaned}
        write_json(self._preset_file(kind), presets)
        return {"namn": name, "ersatt": existed}

    def delete_pause_preset(self, name, kind="paus"):
        presets = self._read_presets(kind)
        presets.pop(str(name or "").strip().lower(), None)
        write_json(self._preset_file(kind), presets)
        return True

    def media_exists(self, path):
        """True om en vald logga/bakgrund fortfarande finns i programmappen."""
        rel = relative_media_path(path)
        if not rel:
            return False
        full = os.path.join(ROOT, rel)
        return inside_root(full) and os.path.isfile(full)

    # ---------- Appens egna inställningar (dolda sektioner m.m.) ----------

    def load_ui(self):
        try:
            data = read_json(UI_FILE)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_ui(self, data):
        """Sparar av/på-val, tal (t.ex. menyns bredd) och listor med korta id:n."""
        if isinstance(data, dict):
            clean = {}
            for key, value in data.items():
                if isinstance(value, bool):
                    clean[key] = value
                elif isinstance(value, (int, float)):
                    clean[key] = min(10000, max(0, round(value)))
                elif isinstance(value, list):
                    clean[key] = [str(v)[:20] for v in value[:50] if isinstance(v, str)]
            write_json(UI_FILE, clean)
        return True

    # ---------- Senaste listan (sparas automatiskt) ----------

    def load_session(self, kind):
        try:
            return read_json(os.path.join(DATA_DIR, kind_info(kind)["session"]))
        except (OSError, ValueError):
            return None

    def save_session(self, kind, data):
        write_json(os.path.join(DATA_DIR, kind_info(kind)["session"]), data)
        return True

    # ---------- Sparade listor ----------

    def list_lists(self, kind):
        """Alla sparade listor av en sort, nyast först."""
        folder = kind_folder(kind)
        field = kind_info(kind)["field"]
        os.makedirs(folder, exist_ok=True)
        items = []
        for entry in os.scandir(folder):
            if not entry.is_file() or not entry.name.lower().endswith(".json"):
                continue
            title, count = entry.name[:-5], 0
            try:
                data = read_json(entry.path)
                if isinstance(data, dict):
                    title = data.get("namn") or title
                    count = len(data.get(field) or [])
                elif isinstance(data, list):
                    count = len(data)
            except (OSError, ValueError):
                pass
            items.append({
                "fil": entry.name,
                "namn": title,
                "antal": count,
                "andrad": entry.stat().st_mtime,
            })
        items.sort(key=lambda i: i["andrad"], reverse=True)
        return items

    def open_list(self, kind, file_name):
        path = list_path(kind, file_name)
        if not path or not os.path.isfile(path):
            return {"fel": "Listan finns inte."}
        try:
            return {"data": read_json(path)}
        except ValueError:
            return {"fel": "Filen innehåller ett fel."}

    def save_list(self, kind, data):
        field = kind_info(kind)["field"]
        if not isinstance(data, dict) or not isinstance(data.get(field), list):
            return {"fel": "Det här är ingen giltig lista."}
        folder = kind_folder(kind)
        os.makedirs(folder, exist_ok=True)
        file_name = safe_file_name(data.get("namn") or "Lista")
        path = os.path.join(folder, file_name)
        existed = os.path.exists(path)
        write_json(path, data)
        return {"fil": file_name, "ersatt": existed}

    def open_list_folder(self, kind):
        folder = kind_folder(kind)
        os.makedirs(folder, exist_ok=True)
        os.startfile(folder)
        return True


def request_path(environ):
    """Sökvägen i förfrågan, med å, ä och ö rätt avkodade.

    Webbservern har redan avkodat %-tecknen men lämnar texten som latin-1
    (så säger WSGI-standarden), så "ä" kommer fram som "Ã¤". Gör om till
    riktig UTF-8 igen.
    """
    raw = environ.get("PATH_INFO") or "/"
    try:
        return raw.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return raw


def web_app(environ, start_response):
    """Visar kontrollpanelen i appens fönster.

    Själva sidan kommer inifrån exe-filen, medan partier.js och ikonerna
    hämtas från programmappen så att de går att ändra.
    """
    path = request_path(environ)
    if path in ("/", "/control.html"):
        file = CONTROL_FILE
    else:
        file = os.path.join(ROOT, path.lstrip("/"))
        # Lämna aldrig ut filer utanför programmappen.
        if not inside_root(file) or not os.path.isfile(file):
            start_response("404 Not Found", [("Content-Type", "text/plain; charset=utf-8")])
            return ["Filen finns inte.".encode("utf-8")]

    content_type = mimetypes.guess_type(file)[0] or "application/octet-stream"
    if content_type.startswith("text/") or content_type.endswith("javascript"):
        content_type += "; charset=utf-8"
    headers = [
        ("Content-Type", content_type),
        ("Accept-Ranges", "bytes"),
        ("Cache-Control", "no-store"),
    ]

    # Videor hämtas i delar ("Range"), annars går de inte att spola och loopa.
    size = os.path.getsize(file)
    start, end, status = 0, size - 1, "200 OK"
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", environ.get("HTTP_RANGE", "").strip())
    if match and size and match.group(1) + match.group(2):
        first, last = match.groups()
        if first:
            start = int(first)
            end = min(int(last), size - 1) if last else size - 1
        else:  # "bytes=-500" betyder de sista 500 byten
            start = max(0, size - int(last))
        if start > end:
            start_response("416 Range Not Satisfiable", [("Content-Range", f"bytes */{size}")])
            return [b""]
        status = "206 Partial Content"
        headers.append(("Content-Range", f"bytes {start}-{end}/{size}"))

    length = max(0, end - start + 1)
    headers.append(("Content-Length", str(length)))
    start_response(status, headers)
    return read_chunks(file, start, length)


def read_chunks(path, start, length, chunk_size=256 * 1024):
    """Läser en fil bit för bit så att stora videor inte läses in i minnet."""
    with open(path, "rb") as f:
        f.seek(start)
        while length > 0:
            data = f.read(min(chunk_size, length))
            if not data:
                break
            length -= len(data)
            yield data


def prepare_folder():
    """Skapar mapparna och återställer overlay.html, partier.js och
    ikoner/ om de saknas helt. Det som redan finns rörs aldrig."""
    for folder in [DATA_DIR] + [kind_folder(kind) for kind in KINDS]:
        os.makedirs(folder, exist_ok=True)
    for name in RESTORABLE:
        source = os.path.join(BUNDLE, name)
        target = os.path.join(ROOT, name)
        if os.path.exists(target) or source == target:
            continue
        if os.path.isdir(source):
            shutil.copytree(source, target)
        elif os.path.isfile(source):
            shutil.copy2(source, target)
    # Standardloggan till pausskärmen saknas i mappar från äldre versioner.
    for name in REQUIRED_FILES:
        source = os.path.join(BUNDLE, name)
        target = os.path.join(ROOT, name)
        if not os.path.exists(target) and os.path.isfile(source):
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(source, target)


def main():
    prepare_folder()

    api = Api()
    # Se till att filen finns så att overlayn har något att läsa.
    if not os.path.isfile(DISPLAY_FILE):
        api.clear_all()

    window = webview.create_window(
        APP_NAME, web_app, js_api=api,
        width=600, height=940, min_size=(380, 520),
        background_color="#151820")
    api._window = window

    # Släck allt när appen stängs, så att inget gammalt står kvar
    # nästa gång OBS startas.
    window.events.closed += api.clear_all

    webview.start()


if __name__ == "__main__":
    main()
