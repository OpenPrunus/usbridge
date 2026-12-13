"""Agent: gère usbip (partage / connexion), auto-rebind, reconnexion, API HTTP, mDNS."""
import collections, hmac, json, os, socket, subprocess, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from . import __version__, SERVICE_TYPE, USBIP_PORT, config
from .usbip import UsbIp, UsbIpError


class Agent:
    def __init__(self, cfg_path, usbip=None):
        self.cfg_path = cfg_path
        self.cfg = config.load(cfg_path)
        self.ip = usbip or UsbIp()
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.logbuf = collections.deque(maxlen=300)
        self._retry = {}
        self._zc = None

    def log(self, msg):
        line = time.strftime("%H:%M:%S ") + msg
        self.logbuf.append(line)
        try:
            print(line, flush=True)
        except Exception:  # exe sans console: stdout absent
            pass

    def save(self):
        config.save(self.cfg_path, self.cfg)

    # ---------- état ----------
    def devices(self):
        with self.lock:
            shared = self.ip.exported_busids()
            out = []
            for d in self.ip.local_devices():
                d = dict(d)
                d["shared"] = d["busid"] in shared
                d["auto"] = d["vid"] in self.cfg["auto_share"]
                out.append(d)
            return out

    def ports(self):
        with self.lock:
            return self.ip.ports()

    def remote(self, host):
        return self.ip.remote_devices(host)

    def rules(self):
        return {"auto_share": self.cfg["auto_share"], "auto_attach": self.cfg["auto_attach"]}

    # ---------- actions ----------
    def share(self, busid):
        with self.lock:
            self.ip.ensure_ready()
            self.ip.bind(busid)
        self.log("partagé: " + busid)

    def unshare(self, busid):
        with self.lock:
            self.ip.unbind(busid)
        self.log("partage arrêté: " + busid)

    def attach(self, host, busid):
        with self.lock:
            self.ip.ensure_ready()
            self.ip.attach(host, busid)
        self.log("connecté: %s %s" % (host, busid))

    def detach(self, port):
        with self.lock:
            self.ip.detach(port)
        self.log("déconnecté: port %s" % port)

    def set_auto_share(self, vid, on):
        with self.lock:
            s = set(self.cfg["auto_share"])
            (s.add if on else s.discard)(vid)
            self.cfg["auto_share"] = sorted(s)
            self.save()

    def set_auto_attach(self, host, vid, on):
        with self.lock:
            rules = [r for r in self.cfg["auto_attach"] if not (r["host"] == host and r["vid"] == vid)]
            if on:
                rules.append({"host": host, "vid": vid})
            self.cfg["auto_attach"] = rules
            self.save()

    def link_quality(self, host, n=10):
        """Latence/gigue TCP vers le démon usbipd (utile en Wi-Fi)."""
        samples = []
        for _ in range(n):
            t = time.perf_counter()
            try:
                with socket.create_connection((host, USBIP_PORT), timeout=1.0):
                    pass
                samples.append((time.perf_counter() - t) * 1000)
            except OSError:
                samples.append(None)
            time.sleep(0.05)
        ok = [s for s in samples if s is not None]
        if not ok:
            return {"ok": False, "loss": 100}
        avg = sum(ok) / len(ok)
        jitter = max(ok) - min(ok)
        return {"ok": True, "avg_ms": round(avg, 1), "max_ms": round(max(ok), 1),
                "jitter_ms": round(jitter, 1), "loss": round(100 * (n - len(ok)) / n)}

    # ---------- boucle automatique ----------
    def tick(self):
        cfg = self.cfg
        if cfg["auto_share"]:
            self.ip.ensure_ready()
            shared = self.ip.exported_busids()
            for d in self.ip.local_devices():
                if d["vid"] in cfg["auto_share"] and d["busid"] not in shared:
                    try:
                        if self.ip.bind(d["busid"]):
                            self.log("auto-partage: %s %s:%s %s" % (d["busid"], d["vid"], d["pid"], d["name"]))
                    except UsbIpError as e:
                        self.log("auto-partage échoué (%s): %s" % (d["busid"], e))
        if cfg["auto_attach"]:
            ports = self.ip.ports()
            for r in list(cfg["auto_attach"]):
                key = (r["host"], r["vid"])
                if any(p["host"] == r["host"] and p["vid"] == r["vid"] for p in ports):
                    self._retry.pop(key, None)
                    continue
                if time.time() < self._retry.get(key, 0):
                    continue
                try:
                    self.ip.ensure_ready()
                    for d in self.ip.remote_devices(r["host"]):
                        if d["vid"] == r["vid"]:
                            self.ip.attach(r["host"], d["busid"])
                            self.log("auto-connexion: %s %s %s" % (r["host"], d["busid"], d["name"]))
                            break
                    self._retry.pop(key, None)
                except UsbIpError:
                    self._retry[key] = time.time() + 5

    def loop(self):
        while not self.stop.is_set():
            with self.lock:
                try:
                    self.tick()
                except Exception as e:  # noqa
                    self.log("erreur boucle: %s" % e)
            self.stop.wait(2.0)

    # ---------- réseau / divers ----------
    def wifi_powersave_off(self):
        if os.name == "nt" or not self.cfg.get("wifi_powersave_off"):
            return
        try:
            for dev in os.listdir("/sys/class/net"):
                if os.path.isdir("/sys/class/net/%s/wireless" % dev):
                    r = subprocess.run(["iw", "dev", dev, "set", "power_save", "off"],
                                       capture_output=True)
                    self.log("Wi-Fi %s: économie d'énergie %s" % (dev, "désactivée" if r.returncode == 0 else "inchangée (iw?)"))
        except Exception as e:  # noqa
            self.log("powersave: %s" % e)

    def advertise(self):
        try:
            import ifaddr
            from zeroconf import Zeroconf, ServiceInfo
            addrs = [socket.inet_aton(i.ip) for a in ifaddr.get_adapters() for i in a.ips
                     if i.is_IPv4 and not i.ip.startswith(("127.", "169.254."))]
            name = self.cfg["name"]
            info = ServiceInfo(SERVICE_TYPE, "%s.%s" % (name, SERVICE_TYPE), addresses=addrs,
                               port=self.cfg["port"], properties={"v": __version__})
            self._zc = Zeroconf()
            self._zc.register_service(info)
            self.log("annoncé en mDNS: " + name)
        except Exception as e:  # noqa
            self.log("mDNS indisponible: %s" % e)

    def run(self):
        self.log("usbridge agent %s — jeton dans %s" % (__version__, self.cfg_path))
        self.wifi_powersave_off()
        try:
            self.ip.ensure_ready()
        except UsbIpError as e:
            self.log("prépa usbip: %s" % e)
        self.advertise()
        threading.Thread(target=self.loop, daemon=True).start()
        srv = ThreadingHTTPServer((self.cfg["bind"], self.cfg["port"]), make_handler(self))
        try:
            srv.serve_forever()
        finally:
            self.stop.set()
            if self._zc:
                self._zc.close()


def make_handler(agent):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _auth(self):
            tok = self.headers.get("Authorization", "").removeprefix("Bearer ")
            return hmac.compare_digest(tok, agent.cfg["token"])

        def _handle(self, method):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if u.path == "/api/info":  # sans jeton: sert à la découverte
                return self._send(200, {"name": agent.cfg["name"], "version": __version__})
            if not self._auth():
                return self._send(401, {"error": "jeton invalide"})
            body = {}
            if method == "POST":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
            p = u.path
            try:
                if p == "/api/devices": return self._send(200, agent.devices())
                if p == "/api/ports": return self._send(200, agent.ports())
                if p == "/api/rules": return self._send(200, agent.rules())
                if p == "/api/log": return self._send(200, list(agent.logbuf))
                if p == "/api/remote": return self._send(200, agent.remote(q["host"]))
                if p == "/api/link": return self._send(200, agent.link_quality(q["host"]))
                if method == "POST":
                    if p == "/api/share": agent.share(body["busid"])
                    elif p == "/api/unshare": agent.unshare(body["busid"])
                    elif p == "/api/attach": agent.attach(body["host"], body["busid"])
                    elif p == "/api/detach": agent.detach(body["port"])
                    elif p == "/api/auto_share": agent.set_auto_share(body["vid"], body["on"])
                    elif p == "/api/auto_attach": agent.set_auto_attach(body["host"], body["vid"], body["on"])
                    else: return self._send(404, {"error": "inconnu"})
                    return self._send(200, {"ok": True})
                return self._send(404, {"error": "inconnu"})
            except (UsbIpError, KeyError) as e:
                agent.log("API %s: %s" % (p, e))
                return self._send(500, {"error": str(e)})

        def do_GET(self): self._handle("GET")
        def do_POST(self): self._handle("POST")

    return H
