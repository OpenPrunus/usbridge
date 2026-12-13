"""Enrobage de la CLI `usbip` (Linux: usbip-utils, Windows: usbip-win2)."""
import glob, os, re, shutil, socket, subprocess, time
from . import USBIP_PORT

IS_WIN = os.name == "nt"
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class UsbIpError(Exception):
    pass


LOCAL_RE = re.compile(r"^\s*-\s*busid\s+(\S+)\s+\(([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\)")
REMOTE_RE = re.compile(r"^\s+(\S+)\s*:\s*(.*?)\s*\(([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\)\s*$")  # \s* : usbip-win2 écrit « 1-3    : »
BOUND_GLOB = "/sys/bus/usb/drivers/usbip-host/[0-9]*-[0-9]*"
PORT_RE = re.compile(r"^Port\s+(\d+):\s*(?:<Port in Use>|device in use)")
URL_RE = re.compile(r"usbip://([^:/\s]+):(\d+)/(\S+)")
ID_RE = re.compile(r"\(([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\)\s*$")


def parse_local(text):
    devs, cur = [], None
    for line in text.splitlines():
        m = LOCAL_RE.match(line)
        if m:
            cur = {"busid": m.group(1), "vid": m.group(2).lower(), "pid": m.group(3).lower(), "name": ""}
            devs.append(cur)
        elif cur is not None and not cur["name"] and line.strip():
            cur["name"] = ID_RE.sub("", line).strip()
    return devs


def parse_remote(text):
    devs = []
    for line in text.splitlines():
        m = REMOTE_RE.match(line)
        if m:
            devs.append({"busid": m.group(1), "name": m.group(2).strip(),
                         "vid": m.group(3).lower(), "pid": m.group(4).lower()})
    return devs


def parse_ports(text):
    ports, cur = [], None
    for line in text.splitlines():
        m = PORT_RE.match(line.strip())
        if m:
            cur = {"port": int(m.group(1)), "host": None, "busid": None, "vid": None, "pid": None, "name": ""}
            ports.append(cur)
            continue
        if cur is None:
            continue
        u = URL_RE.search(line)
        if u:
            cur["host"], cur["busid"] = u.group(1), u.group(3)
            continue
        i = ID_RE.search(line)
        if i and cur["vid"] is None:
            cur["vid"], cur["pid"] = i.group(1).lower(), i.group(2).lower()
            cur["name"] = ID_RE.sub("", line).strip()
    return ports


def find_usbip():
    """usbip dans le PATH, sinon dossier d'installation par défaut d'usbip-win2 (absent du PATH)."""
    found = shutil.which("usbip")
    if found or not IS_WIN:
        return found or "usbip"
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432")):
        cand = os.path.join(base or "", "USBip", "usbip.exe")
        if base and os.path.exists(cand):
            return cand
    return "usbip.exe"


class UsbIp:
    def __init__(self, binary=None):
        self.bin = binary or find_usbip()
        self._daemon = None

    def run(self, *args, timeout=10):
        try:
            p = subprocess.run([self.bin, *args], capture_output=True, text=True,
                               timeout=timeout, creationflags=_NOWIN)
        except FileNotFoundError:
            raise UsbIpError("commande 'usbip' introuvable (paquet usbip / usbip-win2 à installer)")
        except subprocess.TimeoutExpired:
            raise UsbIpError("usbip: délai dépassé (%s)" % " ".join(args))
        if p.returncode != 0:
            raise UsbIpError((p.stderr or p.stdout or "erreur usbip").strip().splitlines()[-1])
        return p.stdout

    # --- préparation ---
    def ensure_ready(self):
        if not IS_WIN:
            for mod in ("usbip-host", "vhci-hcd"):
                subprocess.run(["modprobe", mod], capture_output=True)
        if not self._daemon_up():
            exe = shutil.which("usbipd") or ("usbipd.exe" if IS_WIN else "usbipd")
            try:
                self._daemon = subprocess.Popen([exe], stdout=subprocess.DEVNULL,
                                                stderr=subprocess.DEVNULL, creationflags=_NOWIN)
            except FileNotFoundError:
                if IS_WIN:  # usbip-win2 ne fournit pas usbipd : ce PC n'est alors que client
                    return
                raise UsbIpError("démon 'usbipd' introuvable")
            time.sleep(0.5)

    @staticmethod
    def _daemon_up():
        try:
            with socket.create_connection(("127.0.0.1", USBIP_PORT), timeout=0.5):
                return True
        except OSError:
            return False

    # --- serveur ---
    def local_devices(self):
        if IS_WIN:  # usbip-win2 est client seul : pas de « list -l », rien à partager depuis Windows
            return []
        return [d for d in parse_local(self.run("list", "-l")) if d["vid"] != "1d6b"]

    def exported_busids(self):
        try:
            out = {d["busid"] for d in self.remote_devices("127.0.0.1")}
        except UsbIpError:
            out = set()
        # un périphérique déjà utilisé par un client n'apparaît plus dans « list -r » mais reste lié
        return out | {os.path.basename(p) for p in glob.glob(BOUND_GLOB)}

    def bind(self, busid):
        if IS_WIN:
            raise UsbIpError("partage impossible sous Windows (usbip-win2 est un client seulement)")
        try:
            self.run("bind", "-b", busid)
        except UsbIpError as e:
            if "already bound" not in str(e):
                raise
            return False  # déjà partagé (p. ex. volant en cours d'utilisation)
        return True

    def unbind(self, busid):
        if IS_WIN:
            raise UsbIpError("partage impossible sous Windows (usbip-win2 est un client seulement)")
        self.run("unbind", "-b", busid)

    # --- client ---
    def remote_devices(self, host):
        return parse_remote(self.run("list", "-r", host, timeout=5))

    def ports(self):
        return parse_ports(self.run("port"))

    def attach(self, host, busid):
        # usbip-win2 : « zero-copy » par défaut ; « low-latency » convient mieux à un volant à retour de force
        extra = ["--receive-mode", "low-latency"] if IS_WIN else []
        self.run("attach", "-r", host, "-b", busid, *extra, timeout=15)

    def detach(self, port):
        self.run("detach", "-p", str(port))
