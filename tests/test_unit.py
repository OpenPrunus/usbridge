"""Tests unitaires sans matériel : analyseurs usbip, config, API HTTP, service, CLI, GUI (si PySide6)."""
import json, os, sys, tempfile, threading, urllib.request, urllib.error
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
d = tempfile.mkdtemp()
os.environ["FAKE_USBIP_STATE"] = d + "/st.json"
json.dump({"local": [], "exported": [], "remote": {}, "ports": []}, open(os.environ["FAKE_USBIP_STATE"], "w"))

from usbridge import config, usbip as U, __main__ as M, __version__
U.BOUND_GLOB = "/nonexistent/[0-9]*-[0-9]*"  # ne pas lire le vrai sysfs
from usbridge.agent import Agent, make_handler

# --- analyseurs de sortie usbip ---
LOCAL = """Local USB Devices
=================
 - busid 1-5 (044f:b669)
   Thrustmaster : TX Racing Wheel (044f:b669)

 - busid 1-1 (1d6b:0002)
   Linux Foundation : 2.0 root hub (1d6b:0002)
"""
l = U.parse_local(LOCAL)
assert [x["busid"] for x in l] == ["1-5", "1-1"] and l[0]["vid"] == "044f" and l[0]["name"].startswith("Thrustmaster"), l
R = "Exportable USB devices\n======================\n - 10.0.0.9\n      1-5: Thrustmaster : TX (044f:b669)\n           : /sys/devices/x\n"
r = U.parse_remote(R); assert len(r) == 1 and r[0]["busid"] == "1-5" and r[0]["pid"] == "b669", r
P = "Imported USB devices\n====================\nPort 00: <Port in Use> at High Speed(480Mbps)\n       Thrustmaster : TX (044f:b669)\n           1-1 -> usbip://10.0.0.9:3240/1-5\n"
p = U.parse_ports(P); assert p == [{"port": 0, "host": "10.0.0.9", "busid": "1-5", "vid": "044f", "pid": "b669", "name": "Thrustmaster : TX"}], p
PW = "Imported USB devices\n====================\nPort 01: device in use at Full Speed(12Mbps)\n         ThrustMaster, Inc. : unknown product (044f:b65d)\n           -> usbip://192.168.1.49:3240/1-3\n           -> remote bus/dev: 001/024\n"
pw = U.parse_ports(PW); assert len(pw) == 1 and pw[0]["port"] == 1 and pw[0]["host"] == "192.168.1.49" and pw[0]["busid"] == "1-3" and pw[0]["pid"] == "b65d", pw
# sortie réelle d'usbip-win2 : espaces avant le deux-points, lignes de détail à ignorer
RW = """Exportable USB devices
======================
    1-3    : ThrustMaster, Inc. : unknown product (044f:b664)
           : /sys/devices/pci0000:00/0000:00:14.0/usb1/1-3
           : Vendor Specific Class/Vendor Specific Subclass/Vendor Specific Protocol (ff/ff/ff)
"""
rw = U.parse_remote(RW); assert rw == [{"busid": "1-3", "name": "ThrustMaster, Inc. : unknown product", "vid": "044f", "pid": "b664"}], rw
assert U.parse_ports("rien") == [] and U.parse_local("") == [] and U.parse_remote("") == []

# --- UsbIp.run : erreur et binaire absent ---
ip = U.UsbIp(binary=os.path.join(os.path.dirname(__file__), "fakebin/usbip"))
try: ip.remote_devices("hote.inconnu"); raise SystemExit("erreur attendue")
except U.UsbIpError as e: assert "tcp connect failed" in str(e)
try: U.UsbIp(binary=d + "/absent").run("port"); raise SystemExit("binaire absent attendu")
except U.UsbIpError as e: assert "introuvable" in str(e)
with mock.patch.object(U.subprocess, "run", side_effect=U.subprocess.TimeoutExpired("usbip", 1)):
    try: ip.run("port"); raise SystemExit("délai attendu")
    except U.UsbIpError as e: assert "délai" in str(e)
assert ip.exported_busids() == set() and ip.local_devices() == [] and ip.ports() == []
with mock.patch.object(U.shutil, "which", return_value=None), mock.patch.object(U.UsbIp, "_daemon_up", return_value=False), \
     mock.patch.object(U.subprocess, "run"), mock.patch.object(U.subprocess, "Popen", side_effect=FileNotFoundError):
    try: U.UsbIp(binary="x").ensure_ready(); raise SystemExit("usbipd introuvable attendu")
    except U.UsbIpError as e: assert "usbipd" in str(e)
assert U.UsbIp._daemon_up() in (True, False)

# --- config ---
cp = d + "/sub/cfg.json"
c1 = config.load(cp); assert c1["token"] and c1["name"] and os.path.exists(cp)
assert config.load(cp)["token"] == c1["token"]  # le jeton est stable
assert config.read_local_token(cp) == c1["token"] and config.read_local_token(d + "/nope") is None
open(d + "/bad.json", "w").write("{"); assert config.read_local_token(d + "/bad.json") is None
with mock.patch.dict(os.environ, {"HOME": d}):
    with mock.patch.object(config, "user_gui_path", return_value=d + "/g/gui.json"):
        assert config.load_gui() == {}
        config.save_gui({"hosts": ["a"]}); assert config.load_gui() == {"hosts": ["a"]}
assert config.self_cmd("agent")[-2:] == ["usbridge", "agent"]
with mock.patch.object(sys, "frozen", True, create=True): assert config.self_cmd("gui") == [sys.executable, "gui"]
assert config.system_config_path().endswith("config.json")
with mock.patch.object(config, "IS_WIN", True):
    assert config.system_dir().endswith("usbridge") and config.user_gui_path().endswith("gui.json")

# --- API HTTP : info sans jeton, 401, 404, 500 ---
class Fake(U.UsbIp):
    def ensure_ready(self): pass
ag = Agent(d + "/agent.json", Fake(binary=os.path.join(os.path.dirname(__file__), "fakebin/usbip")))
srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(ag))
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = "http://127.0.0.1:%d" % srv.server_port

def call(path, data=None, tok=None):
    rq = urllib.request.Request(base + path, data=json.dumps(data).encode() if data is not None else None)
    if tok: rq.add_header("Authorization", "Bearer " + tok)
    try:
        with urllib.request.urlopen(rq) as r: return r.status, json.load(r)
    except urllib.error.HTTPError as e: return e.code, json.load(e)

tok = ag.cfg["token"]
assert call("/api/info") == (200, {"name": ag.cfg["name"], "version": __version__})
assert call("/api/devices")[0] == 401 and call("/api/devices", tok="mauvais")[0] == 401
assert call("/api/inconnu", tok=tok)[0] == 404 and call("/api/inconnu", {}, tok=tok)[0] == 404
assert call("/api/share", {}, tok=tok)[0] == 500          # busid manquant -> KeyError
assert call("/api/rules", tok=tok)[0] == 200 and isinstance(call("/api/log", tok=tok)[1], list)
assert call("/api/unshare", {"busid": "9-9"}, tok=tok)[0] in (200, 500)

# --- service et CLI ---
with mock.patch.object(M.subprocess, "run") as run, mock.patch.object(M.os, "name", "nt"):
    M.install_service(); assert run.call_args_list[0].args[0][:2] == ["schtasks", "/Create"] and run.call_count == 3
with mock.patch.object(M.subprocess, "run") as run, mock.patch.object(M.os.path, "exists", side_effect=lambda q: q.endswith("usbridge.service")):
    M.install_service(); assert run.call_args.args[0][:2] == ["systemctl", "enable"]
unit = d + "/u.service"; real_open = open
with mock.patch.object(M.subprocess, "run") as run, mock.patch.object(M.os.path, "exists", return_value=False), \
     mock.patch("builtins.open", lambda f, *a, **k: real_open(unit if f.endswith(".service") else f, *a, **k)):
    M.install_service(); assert run.call_count == 2
assert "ExecStart=" in real_open(unit).read()
for argv, target in (("install-service", "install_service"), ("gui", None)):
    with mock.patch.object(sys, "argv", ["usbridge", argv]):
        if target:
            with mock.patch.object(M, target) as t: M.main(); t.assert_called_once()
        else:
            fake = type(sys)("usbridge.gui"); fake.run = mock.Mock()
            with mock.patch.dict(sys.modules, {"usbridge.gui": fake}): M.main(); fake.run.assert_called_once()
with mock.patch.object(sys, "argv", ["usbridge", "agent", "--config", d + "/a2.json", "--port", "4000", "--bind", "127.0.0.1"]), \
     mock.patch.object(Agent, "run") as ar:
    M.main(); ar.assert_called_once()

# --- GUI hors écran (ignorée si PySide6 absent) ---
try:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from usbridge import gui
except ImportError:
    print("GUI ignorée (PySide6 absent)")
else:
    app = QApplication.instance() or QApplication([])
    with mock.patch.object(config, "user_gui_path", return_value=d + "/gui2.json"), \
         mock.patch.object(config, "read_local_token", return_value=tok):
        w = gui.MainWindow()
        w.agent.port = srv.server_port
        assert gui.pretty({"vid": "044f", "name": "TX"}).endswith("TX") and gui.pretty({"vid": "0000", "name": ""}) == "(sans nom)"
        w.fill_share([{"busid": "1-5", "vid": "044f", "pid": "b669", "name": "TX", "shared": False, "auto": False}])
        assert w.t_share.rowCount() == 1 and w.t_share.item(0, 1).text().endswith("TX")
        w.close()
print("TESTS UNITAIRES OK")
