import json, os, sys, threading, time, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
d = tempfile.mkdtemp()
os.environ["FAKE_USBIP_STATE"] = d + "/st.json"
TX = {"busid": "1-5", "vid": "044f", "pid": "b669", "name": "Thrustmaster : TX Racing Wheel"}
KB = {"busid": "1-6", "vid": "04d9", "pid": "a232", "name": "Holtek : Keyboard"}
json.dump({"local": [TX, KB, {"busid": "1-1", "vid": "1d6b", "pid": "0002", "name": "hub"}],
           "exported": [], "remote": {"10.0.0.9": [TX]}, "ports": []}, open(os.environ["FAKE_USBIP_STATE"], "w"))

from usbridge import usbip as U
U.BOUND_GLOB = "/nonexistent/[0-9]*-[0-9]*"  # ne pas lire le vrai sysfs
from usbridge.agent import Agent, make_handler
from usbridge.client import AgentClient
from http.server import ThreadingHTTPServer

class FakeUsbIp(U.UsbIp):
    def ensure_ready(self): pass
ip = FakeUsbIp(binary=os.path.join(os.path.dirname(__file__), "fakebin/usbip"))
ag = Agent(d + "/cfg.json", ip)
srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(ag))
threading.Thread(target=srv.serve_forever, daemon=True).start()
c = AgentClient(port=srv.server_port, token=ag.cfg["token"])

devs = c.devices(); assert [x["busid"] for x in devs] == ["1-5", "1-6"], devs
assert not devs[0]["shared"]
c.share("1-5"); assert c.devices()[0]["shared"]
c.unshare("1-5"); assert not c.devices()[0]["shared"]
# auto-share: le volant ré-énumère (nouveau busid) -> doit être repartagé
c.auto_share("044f", True); ag.tick(); assert c.devices()[0]["shared"]
assert c.remote("10.0.0.9")[0]["vid"] == "044f"
c.attach("10.0.0.9", "1-5"); p = c.ports(); assert p[0]["host"] == "10.0.0.9" and p[0]["vid"] == "044f", p
c.detach(p[0]["port"]); assert c.ports() == []
# auto-attach
c.auto_attach("10.0.0.9", "044f", True); ag.tick(); assert len(c.ports()) == 1
ag.tick(); assert len(c.ports()) == 1  # pas de doublon
st = json.load(open(os.environ["FAKE_USBIP_STATE"])); st["ports"] = []; json.dump(st, open(os.environ["FAKE_USBIP_STATE"], "w"))
ag.tick(); assert len(c.ports()) == 1  # reconnexion après coupure
# mauvais jeton
try: AgentClient(port=srv.server_port, token="x").devices(); assert False
except Exception as e: assert "jeton" in str(e)
print("link:", c.link("127.0.0.1"))
print("TESTS OK")
