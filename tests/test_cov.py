"""Tests des branches restantes (agent, client, config, usbip, CLI) : réseau et système simulés."""
import builtins, io, json, os, runpy, socket, sys, tempfile, threading, urllib.error, urllib.request
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
d = tempfile.mkdtemp()
FAKE = os.path.join(os.path.dirname(__file__), "fakebin/usbip")
os.environ["FAKE_USBIP_STATE"] = d + "/st.json"
def state(**kw):
    st = {"local": [], "exported": [], "remote": {}, "ports": []}; st.update(kw)
    json.dump(st, open(os.environ["FAKE_USBIP_STATE"], "w"))
state()

from usbridge import agent as A, client as C, config, usbip as U
U.BOUND_GLOB = "/nonexistent/[0-9]*-[0-9]*"  # ne pas lire le vrai sysfs
from usbridge.usbip import UsbIpError

class Fake(U.UsbIp):
    def ensure_ready(self): pass
def mk():
    return A.Agent(d + "/c%d.json" % len(os.listdir(d)), Fake(binary=FAKE))

# --- agent : journal sans stdout, boucle, liaison ---
ag = mk()
with mock.patch.object(builtins, "print", side_effect=OSError): ag.log("x")
assert ag.logbuf[-1].endswith("x")
with mock.patch.object(A.socket, "create_connection", side_effect=OSError), mock.patch.object(A.time, "sleep"):
    q = ag.link_quality("h", n=2); assert q == {"ok": False, "loss": 100}, q
calls = iter([None, OSError])
def cc(*a, **k):
    r = next(calls)
    if r: raise r
    return mock.MagicMock()
with mock.patch.object(A.socket, "create_connection", side_effect=cc), mock.patch.object(A.time, "sleep"):
    q = ag.link_quality("h", n=2); assert q["ok"] and q["loss"] == 50, q

# --- agent.tick : échec de bind, attente avant nouvel essai, absence de l'appareil ---
TX = {"busid": "1-5", "vid": "044f", "pid": "b669", "name": "TX"}
state(local=[TX], remote={"10.0.0.9": [TX]})
ag = mk(); ag.cfg["auto_share"] = ["044f"]
with mock.patch.object(ag.ip, "bind", side_effect=UsbIpError("occupé")): ag.tick()
assert any("échoué" in l for l in ag.logbuf)
ag.cfg["auto_share"] = []; ag.cfg["auto_attach"] = [{"host": "10.0.0.9", "vid": "044f"}]
with mock.patch.object(ag.ip, "remote_devices", side_effect=UsbIpError("hors ligne")): ag.tick()
assert ("10.0.0.9", "044f") in ag._retry
with mock.patch.object(ag.ip, "remote_devices", side_effect=AssertionError): ag.tick()  # délai non écoulé : pas d'appel
ag._retry.clear(); ag.tick(); assert ag.ip.ports()
ag.tick(); assert ag._retry == {}  # déjà connecté

# --- agent.loop : exception absorbée puis arrêt ---
ag = mk()
def boom():
    ag.stop.set(); raise RuntimeError("zut")
with mock.patch.object(ag, "tick", boom): ag.loop()
assert any("erreur boucle" in l for l in ag.logbuf)

# --- Wi-Fi ---
ag = mk(); ag.cfg["wifi_powersave_off"] = True
with mock.patch.object(A.os, "listdir", return_value=["eth0", "wlan0"]), \
     mock.patch.object(A.os.path, "isdir", side_effect=lambda p: "wlan0" in p), \
     mock.patch.object(A.subprocess, "run", return_value=mock.Mock(returncode=0)) as r:
    ag.wifi_powersave_off(); assert r.call_count == 1 and any("désactivée" in l for l in ag.logbuf)
with mock.patch.object(A.os, "listdir", return_value=["wlan0"]), mock.patch.object(A.os.path, "isdir", return_value=True), \
     mock.patch.object(A.subprocess, "run", return_value=mock.Mock(returncode=1)):
    ag.wifi_powersave_off(); assert any("inchangée" in l for l in ag.logbuf)
with mock.patch.object(A.os, "listdir", side_effect=OSError("x")): ag.wifi_powersave_off(); assert any("powersave" in l for l in ag.logbuf)
ag.cfg["wifi_powersave_off"] = False
with mock.patch.object(A.os, "listdir", side_effect=AssertionError): ag.wifi_powersave_off()
with mock.patch.object(A.os, "name", "nt"): ag.cfg["wifi_powersave_off"] = True; ag.wifi_powersave_off()

# --- mDNS : annonce ---
import ifaddr, zeroconf
fake_ad = mock.Mock(ips=[mock.Mock(ip="192.168.1.5", is_IPv4=True), mock.Mock(ip="127.0.0.1", is_IPv4=True), mock.Mock(ip="::1", is_IPv4=False)])
ag = mk()
with mock.patch.object(ifaddr, "get_adapters", return_value=[fake_ad]), mock.patch.object(zeroconf, "Zeroconf") as Z, \
     mock.patch.object(zeroconf, "ServiceInfo") as SI:
    ag.advertise(); assert SI.call_args.kwargs["addresses"] == [socket.inet_aton("192.168.1.5")] and ag._zc is Z.return_value
with mock.patch.object(ifaddr, "get_adapters", side_effect=RuntimeError("pas de réseau")):
    ag.advertise(); assert any("indisponible" in l for l in ag.logbuf)

# --- agent.run ---
for ready_err in (False, True):
    ag = mk(); ag._zc = mock.Mock()
    srv = mock.Mock()
    with mock.patch.object(A, "ThreadingHTTPServer", return_value=srv), mock.patch.object(A.Agent, "loop"), \
         mock.patch.object(A.Agent, "advertise"), mock.patch.object(A.Agent, "wifi_powersave_off"), \
         mock.patch.object(ag.ip, "ensure_ready", side_effect=UsbIpError("pas de usbip") if ready_err else None):
        ag.run()
    srv.serve_forever.assert_called_once(); assert ag.stop.is_set(); ag._zc.close.assert_called_once()
    assert any("prépa usbip" in l for l in ag.logbuf) == ready_err

# --- client : erreurs HTTP / réseau, info, discover ---
cl = C.AgentClient(port=1, token="t")
try: cl.info(); raise SystemExit("agent injoignable attendu")
except C.AgentError as e: assert "injoignable" in str(e)
for body, want in ((b"pas du json", "HTTP Error 500"), (b'{"error": "boum"}', "boum")):
    err = urllib.error.HTTPError("u", 500, "KO", {}, io.BytesIO(body))
    with mock.patch.object(urllib.request, "urlopen", side_effect=err):
        try: cl.devices(); raise SystemExit("AgentError attendue")
        except C.AgentError as e: assert want in str(e), str(e)

found = ["a._usbridge._tcp.local.", "b._usbridge._tcp.local.", "c._usbridge._tcp.local."]
def browser(zc, typ, listener):
    for n in found: listener.add_service(zc, typ, n)
    listener.update_service(zc, typ, found[0]); listener.remove_service(zc, typ, found[0])
infos = {found[0]: mock.Mock(parsed_addresses=lambda: ["fe80::1", "10.0.0.2"], port=3241),
         found[1]: None, found[2]: mock.Mock(parsed_addresses=lambda: ["fe80::2"], port=3241)}
with mock.patch.object(zeroconf, "Zeroconf") as Z, mock.patch.object(zeroconf, "ServiceBrowser", side_effect=browser), mock.patch.object(C.time, "sleep"):
    Z.return_value.get_service_info.side_effect = lambda t, n, timeout: infos[n]
    with mock.patch.object(C.socket, "create_connection"), mock.patch.object(C, "_local_ips", return_value={"192.168.9.9"}):
        assert C.discover() == [{"name": "a", "host": "10.0.0.2", "port": 3241}]
    Z.return_value.close.assert_called_once()

# discover ignore la machine locale ; _local_ips lit les vraies interfaces
assert isinstance(C._local_ips(), set)
infos2 = {found[0]: mock.Mock(parsed_addresses=lambda: ["10.0.0.2"], port=3241), found[1]: None, found[2]: None}
with mock.patch.object(zeroconf, "Zeroconf") as Z, mock.patch.object(zeroconf, "ServiceBrowser", side_effect=browser), mock.patch.object(C.time, "sleep"), \
     mock.patch.object(C, "_local_ips", return_value={"10.0.0.2"}):
    Z.return_value.get_service_info.side_effect = lambda t, n, timeout: infos2[n]
    assert C.discover() == []
# _pick : ignore lien local, prend la première adresse joignable, sinon la première IPv4
def _cc(addr, timeout):
    if addr[0] != "192.168.1.49": raise OSError
    return mock.Mock()
with mock.patch.object(C.socket, "create_connection", side_effect=_cc):
    assert C._pick(["169.254.1.1", "172.18.0.1", "192.168.1.49", "fe80::1"], 3241) == "192.168.1.49"
    assert C._pick(["172.18.0.1", "172.19.0.1"], 3241) == "172.18.0.1" and C._pick(["fe80::1"], 3241) is None

# --- config : chmod impossible ---
with mock.patch.object(config.os, "chmod", side_effect=OSError): config.save(d + "/x/y.json", {"a": 1})
assert json.load(open(d + "/x/y.json")) == {"a": 1}

# --- usbip : démon et modprobe ---
with mock.patch.object(U.subprocess, "run") as run, mock.patch.object(U.UsbIp, "_daemon_up", return_value=False), \
     mock.patch.object(U.subprocess, "Popen") as po, mock.patch.object(U.time, "sleep"), mock.patch.object(U, "IS_WIN", False):
    U.UsbIp(binary="x").ensure_ready(); assert run.call_count == 2 and po.called
with mock.patch.object(U.subprocess, "run") as run, mock.patch.object(U.UsbIp, "_daemon_up", return_value=True), mock.patch.object(U, "IS_WIN", True):
    U.UsbIp(binary="x").ensure_ready(); assert not run.called
with mock.patch.object(U.socket, "create_connection"): assert U.UsbIp._daemon_up() is True
with mock.patch.object(U.socket, "create_connection", side_effect=OSError): assert U.UsbIp._daemon_up() is False
state(exported=[TX]); assert U.UsbIp(binary=FAKE).exported_busids() == {"1-5"}
ipx = U.UsbIp(binary=FAKE)
with mock.patch.object(U.UsbIp, "remote_devices", side_effect=UsbIpError("x")): assert ipx.exported_busids() == set()

# --- usbip introuvable dans le PATH sous Windows : dossier par défaut d'usbip-win2 ---
with mock.patch.object(U.shutil, "which", return_value="/bin/usbip"): assert U.find_usbip() == "/bin/usbip"
with mock.patch.object(U.shutil, "which", return_value=None): assert U.find_usbip() == "usbip"
with mock.patch.object(U.shutil, "which", return_value=None), mock.patch.object(U, "IS_WIN", True):
    with mock.patch.dict(os.environ, {"ProgramFiles": r"C:\PF"}, clear=False), mock.patch.object(U.os.path, "exists", return_value=True):
        assert U.find_usbip().endswith("usbip.exe") and "USBip" in U.find_usbip()
    with mock.patch.dict(os.environ, {"ProgramFiles": r"C:\PF"}), mock.patch.object(U.os.path, "exists", return_value=False):
        assert U.find_usbip() == "usbip.exe"
    with mock.patch.dict(os.environ, {}, clear=True): assert U.find_usbip() == "usbip.exe"
# sous Windows (usbip-win2, client seul) : pas de liste locale ni de partage, et surtout aucun appel à « list -l »
with mock.patch.object(U, "IS_WIN", True), mock.patch.object(U.UsbIp, "run", side_effect=AssertionError):
    wip = U.UsbIp(binary="x"); assert wip.local_devices() == []
    for fn in (wip.bind, wip.unbind):
        try: fn("1-5"); raise SystemExit("UsbIpError attendue")
        except UsbIpError as e: assert "Windows" in str(e)
# sous Windows, l'absence de usbipd n'est pas une erreur (client seul)
with mock.patch.object(U.UsbIp, "_daemon_up", return_value=False), mock.patch.object(U.shutil, "which", return_value=None), \
     mock.patch.object(U.subprocess, "Popen", side_effect=FileNotFoundError), mock.patch.object(U, "IS_WIN", True):
    U.UsbIp(binary="x").ensure_ready()

# --- notifications et échec d'installation (exe sans console) ---
from usbridge import __main__ as M
with mock.patch.object(builtins, "print") as pr:
    M.notify("ok"); M.notify("ko", error=True); assert pr.call_count == 2 and pr.call_args.kwargs["file"] is sys.stderr
import ctypes
with mock.patch.object(M.os, "name", "nt"), mock.patch.object(ctypes, "windll", create=True) as wl:
    M.notify("ok"); assert wl.user32.MessageBoxW.call_args.args[3] == 0x40
    M.notify("ko", error=True); assert wl.user32.MessageBoxW.call_args.args[3] == 0x10
with mock.patch.object(sys, "argv", ["usbridge", "install-service"]), mock.patch.object(M, "install_service", side_effect=OSError("schtasks")), \
     mock.patch.object(M, "notify") as nf:
    try: M.main(); raise SystemExit("sortie en erreur attendue")
    except SystemExit as e: assert e.code == 1 and "schtasks" in nf.call_args.args[0] and nf.call_args.kwargs["error"]

# --- exécution directe du module ---
with mock.patch.object(sys, "argv", ["usbridge", "install-service"]), mock.patch("subprocess.run") as run, \
     mock.patch("os.path.exists", side_effect=lambda q: str(q).endswith("usbridge.service")):  # ne jamais écrire dans /etc/systemd
    runpy.run_module("usbridge.__main__", run_name="__main__"); assert run.called
print("TESTS COUVERTURE OK")

# bind : « already bound » n'est pas une erreur
from unittest import mock as _m
_ip = U.UsbIp.__new__(U.UsbIp)
with _m.patch.object(U.UsbIp, "run", side_effect=U.UsbIpError("usbip: error: device on busid 1-3 is already bound to usbip-host")):
    assert _ip.bind("1-3") is False
    with _m.patch.object(U.UsbIp, "run", side_effect=U.UsbIpError("autre")):
        try: _ip.bind("1-3"); raise SystemExit("devait échouer")
        except U.UsbIpError: pass
print("TESTS COUVERTURE bind OK")

# exported_busids : inclut les périphériques liés à usbip-host (déjà utilisés par un client)
_bd = tempfile.mkdtemp(); os.mkdir(_bd + "/1-3"); os.mkdir(_bd + "/module")
with mock.patch.object(U, "BOUND_GLOB", _bd + "/[0-9]*-[0-9]*"), mock.patch.object(U.UsbIp, "remote_devices", return_value=[{"busid": "1-5"}]):
    assert U.UsbIp(binary="x").exported_busids() == {"1-3", "1-5"}

# attach : mode de réception « low-latency » seulement sous Windows
for win, want in ((True, ["attach", "-r", "h", "-b", "1-3", "--receive-mode", "low-latency"]), (False, ["attach", "-r", "h", "-b", "1-3"])):
    with mock.patch.object(U, "IS_WIN", win), mock.patch.object(U.UsbIp, "run") as rn:
        U.UsbIp(binary="x").attach("h", "1-3"); assert list(rn.call_args[0]) == want, rn.call_args
