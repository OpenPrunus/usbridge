"""Chemins et configuration de l'agent (lisible par le GUI local pour le jeton)."""
import json, os, secrets, socket

IS_WIN = os.name == "nt"


def system_dir():
    if IS_WIN:
        return os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "usbridge")
    return "/etc/usbridge"


def system_config_path():
    return os.path.join(system_dir(), "config.json")


def user_gui_path():
    base = os.environ.get("APPDATA") if IS_WIN else os.path.expanduser("~/.config")
    return os.path.join(base or os.path.expanduser("~"), "usbridge", "gui.json")


DEFAULTS = {
    "name": None,
    "port": 3241,
    "bind": "0.0.0.0",
    "token": None,
    "auto_share": [],      # liste de VID (ex "044f") partagés automatiquement
    "auto_attach": [],     # [{"host": "...", "vid": "044f"}]
    "wifi_powersave_off": True,
}


def load(path):
    cfg = dict(DEFAULTS)
    try:
        with open(path) as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        pass
    if not cfg["name"]:
        cfg["name"] = socket.gethostname()
    if not cfg["token"]:
        cfg["token"] = secrets.token_urlsafe(18)
        save(path, cfg)
    return cfg


def save(path, cfg):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o644)  # jeton lisible par le GUI local (machine perso)
    except OSError:
        pass


def read_local_token(path=None):
    try:
        with open(path or system_config_path()) as f:
            return json.load(f).get("token")
    except (OSError, ValueError):
        return None


def load_gui():
    try:
        with open(user_gui_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_gui(d):
    p = user_gui_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        json.dump(d, f, indent=2)


def self_cmd(*args):
    """Commande pour relancer ce programme (script Python ou exe PyInstaller)."""
    import sys
    if getattr(sys, "frozen", False):
        return [sys.executable, *args]
    return [sys.executable, "-m", "usbridge", *args]
