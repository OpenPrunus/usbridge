"""Client HTTP de l'agent + découverte mDNS."""
import json, socket, time, urllib.request, urllib.error
from . import SERVICE_TYPE, AGENT_PORT


class AgentError(Exception):
    pass


class AgentClient:
    def __init__(self, host="127.0.0.1", port=AGENT_PORT, token=None, timeout=12):
        self.base = "http://%s:%d" % (host, port)
        self.token, self.timeout = token, timeout

    def _req(self, path, data=None, timeout=None):
        req = urllib.request.Request(self.base + path, method="POST" if data is not None else "GET")
        req.add_header("Authorization", "Bearer %s" % self.token)
        if data is not None:
            req.add_header("Content-Type", "application/json")
            req.data = json.dumps(data).encode()
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            try:
                msg = json.load(e).get("error", str(e))
            except Exception:  # noqa
                msg = str(e)
            raise AgentError(msg)
        except (urllib.error.URLError, OSError) as e:
            raise AgentError("agent injoignable: %s" % e)

    def info(self):
        return self._req("/api/info", timeout=1.5)

    def devices(self): return self._req("/api/devices")
    def ports(self): return self._req("/api/ports")
    def rules(self): return self._req("/api/rules")
    def log(self): return self._req("/api/log")
    def remote(self, host): return self._req("/api/remote?host=" + host)
    def link(self, host): return self._req("/api/link?host=" + host, timeout=15)
    def share(self, busid): return self._req("/api/share", {"busid": busid})
    def unshare(self, busid): return self._req("/api/unshare", {"busid": busid})
    def attach(self, host, busid): return self._req("/api/attach", {"host": host, "busid": busid})
    def detach(self, port): return self._req("/api/detach", {"port": port})
    def auto_share(self, vid, on): return self._req("/api/auto_share", {"vid": vid, "on": on})
    def auto_attach(self, host, vid, on): return self._req("/api/auto_attach", {"host": host, "vid": vid, "on": on})


def _pick(addrs, port):
    """L'agent annonce toutes ses interfaces (docker, lien local…) : garde la première joignable."""
    v4 = [a for a in addrs if ":" not in a and not a.startswith("169.254.")]
    for a in v4:
        try:
            socket.create_connection((a, port), timeout=0.7).close()
            return a
        except OSError:
            pass
    return v4[0] if v4 else None


def _local_ips():
    import ifaddr
    return {i.ip for a in ifaddr.get_adapters() for i in a.ips if i.is_IPv4}


def discover(timeout=2.5):
    """Trouve les agents usbridge du réseau local via mDNS."""
    from zeroconf import Zeroconf, ServiceBrowser
    found = set()

    class L:
        def add_service(self, zc, t, n): found.add(n)
        def update_service(self, zc, t, n): found.add(n)
        def remove_service(self, zc, t, n): pass

    zc = Zeroconf()
    mine = _local_ips()  # on cherche les AUTRES machines, pas soi-même
    out = []
    try:
        ServiceBrowser(zc, SERVICE_TYPE, L())
        time.sleep(timeout)
        for n in sorted(found):
            info = zc.get_service_info(SERVICE_TYPE, n, timeout=1500)
            if info:
                addrs = info.parsed_addresses()
                a = None if mine & set(addrs) else _pick(addrs, info.port)
                if a:
                    out.append({"name": n.split(".")[0], "host": a, "port": info.port})
    finally:
        zc.close()
    return out
