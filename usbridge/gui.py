"""Interface graphique clic-clic (PySide6)."""
import json, os, subprocess, sys, threading

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QLabel, QMainWindow,
                               QMessageBox, QPlainTextEdit, QPushButton, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget, QHeaderView,
                               QInputDialog, QAbstractItemView)

from . import config, AGENT_PORT
from .client import AgentClient, AgentError, discover

WHEEL_VIDS = {"044f": "Thrustmaster"}


class Bus(QObject):
    done = Signal(object, object, object)  # callback, résultat, erreur


def checkbox_item(checked, enabled=True):
    it = QTableWidgetItem()
    flags = Qt.ItemIsUserCheckable | Qt.ItemIsSelectable
    if enabled:
        flags |= Qt.ItemIsEnabled
    it.setFlags(flags)
    it.setCheckState(Qt.Checked if checked else Qt.Unchecked)
    return it


def make_table(headers):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    h = t.horizontalHeader()
    h.setSectionResizeMode(QHeaderView.Stretch)
    h.setSectionResizeMode(0, QHeaderView.ResizeToContents)
    return t


def pretty(d):
    star = "🏎  " if d["vid"] in WHEEL_VIDS else ""
    return "%s%s" % (star, d["name"] or "(sans nom)")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("usbridge — USB sur le réseau")
        self.resize(820, 560)
        self.bus = Bus()
        self.bus.done.connect(lambda cb, res, err: cb(res, err))
        self.agent = AgentClient(token=config.read_local_token())
        self._busy = False
        self._last = {}
        self.gui_cfg = config.load_gui()

        root = QWidget()
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        top = QHBoxLayout()
        self.status = QLabel("…")
        self.btn_install = QPushButton("Installer / démarrer l'agent (admin)")
        self.btn_install.clicked.connect(self.install_agent)
        self.btn_token = QPushButton("Jeton")
        self.btn_token.clicked.connect(self.show_token)
        top.addWidget(self.status, 1)
        top.addWidget(self.btn_install)
        top.addWidget(self.btn_token)
        v.addLayout(top)

        self.tabs = QTabWidget()
        v.addWidget(self.tabs, 1)
        self._build_share()
        self._build_use()
        self._build_log()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2000)
        QTimer.singleShot(100, self.refresh)

    # ---------- utilitaire async ----------
    def run_bg(self, fn, cb):
        def work():
            try:
                res, err = fn(), None
            except Exception as e:  # noqa
                res, err = None, e
            self.bus.done.emit(cb, res, err)
        threading.Thread(target=work, daemon=True).start()

    def error(self, e):
        self.status.setText("⚠ %s" % e)

    # ---------- onglet Partager (serveur) ----------
    def _build_share(self):
        w = QWidget(); l = QVBoxLayout(w)
        l.addWidget(QLabel("Cochez les périphériques USB de CET ordinateur à rendre disponibles sur le réseau.\n"
                           "« Auto » : repartage tout seul ce fabricant à chaque rebranchement ou changement de mode "
                           "(indispensable pour les volants Thrustmaster)."))
        self.t_share = make_table(["Partagé", "Périphérique", "ID USB", "Auto"])
        self.t_share.itemChanged.connect(self.on_share_changed)
        l.addWidget(self.t_share)
        self.tabs.addTab(w, "Partager (serveur)")

    def fill_share(self, devs):
        key = json.dumps(devs, sort_keys=True)
        if self._last.get("share") == key:
            return
        self._last["share"] = key
        devs = sorted(devs, key=lambda d: (d["vid"] not in WHEEL_VIDS, d["name"]))
        t = self.t_share
        t.blockSignals(True)
        t.setRowCount(len(devs))
        for r, d in enumerate(devs):
            c = checkbox_item(d["shared"]); c.setData(Qt.UserRole, d)
            t.setItem(r, 0, c)
            t.setItem(r, 1, QTableWidgetItem(pretty(d)))
            t.setItem(r, 2, QTableWidgetItem("%s:%s  [%s]" % (d["vid"], d["pid"], d["busid"])))
            a = checkbox_item(d["auto"]); a.setData(Qt.UserRole, d)
            t.setItem(r, 3, a)
        t.blockSignals(False)

    def on_share_changed(self, it):
        d = it.data(Qt.UserRole)
        if not d:
            return
        on = it.checkState() == Qt.Checked
        if it.column() == 0:
            fn = (lambda: self.agent.share(d["busid"])) if on else (lambda: self.agent.unshare(d["busid"]))
        else:
            fn = lambda: self.agent.auto_share(d["vid"], on)
        self.run_bg(fn, lambda r, e: (self.error(e) if e else None, self._invalidate(), self.refresh()))

    def _invalidate(self):
        self._last.clear()

    # ---------- onglet Utiliser (client) ----------
    def _build_use(self):
        w = QWidget(); l = QVBoxLayout(w)
        row = QHBoxLayout()
        row.addWidget(QLabel("Ordinateur qui partage :"))
        self.cb_host = QComboBox(); self.cb_host.setEditable(True)
        self.cb_host.setMinimumWidth(220)
        self.cb_host.addItems(self.gui_cfg.get("hosts", []))
        self.cb_host.currentTextChanged.connect(lambda *_: self.refresh_remote())
        b_find = QPushButton("Rechercher sur le réseau"); b_find.clicked.connect(self.find_hosts)
        b_ref = QPushButton("Actualiser"); b_ref.clicked.connect(self.refresh_remote)
        b_link = QPushButton("Tester la liaison (Wi-Fi)"); b_link.clicked.connect(self.test_link)
        for x in (self.cb_host, b_find, b_ref, b_link):
            row.addWidget(x)
        row.addStretch(1)
        l.addLayout(row)
        self.link_lbl = QLabel("")
        l.addWidget(self.link_lbl)
        l.addWidget(QLabel("Périphériques disponibles chez lui — cochez « Connecté » pour les utiliser sur CET ordinateur.\n"
                           "« Auto » : reconnexion automatique (après coupure Wi-Fi, redémarrage du jeu, changement de mode du volant)."))
        self.t_remote = make_table(["Connecté", "Périphérique", "ID USB", "Auto"])
        self.t_remote.itemChanged.connect(self.on_remote_changed)
        l.addWidget(self.t_remote)
        self.remote = []
        self.ports = []
        self.rules = {"auto_attach": []}
        self.tabs.addTab(w, "Utiliser (client)")

    def host(self):
        return self.cb_host.currentText().strip()

    def remember_host(self, h):
        hosts = self.gui_cfg.setdefault("hosts", [])
        if h and h not in hosts:
            hosts.append(h); config.save_gui(self.gui_cfg)
            self.cb_host.addItem(h)

    def find_hosts(self):
        self.status.setText("Recherche mDNS…")
        def done(res, err):
            if err or not res:
                QMessageBox.information(self, "Recherche", "Aucun agent usbridge trouvé.\n"
                                        "Saisissez l'adresse IP à la main (agent lancé sur l'autre PC ?).")
                return
            for r in res:
                self.remember_host(r["host"])
            self.cb_host.setCurrentText(res[0]["host"])
            self.status.setText("Trouvé : " + ", ".join("%s (%s)" % (r["name"], r["host"]) for r in res))
        self.run_bg(discover, done)

    def test_link(self):
        h = self.host()
        if not h:
            return
        self.link_lbl.setText("Mesure en cours…")
        def done(res, err):
            if err: self.link_lbl.setText("⚠ %s" % err); return
            if not res["ok"]:
                self.link_lbl.setText("⚠ Hôte injoignable sur le port 3240"); return
            q = "bonne" if res["jitter_ms"] < 10 and res["loss"] == 0 else \
                "moyenne" if res["jitter_ms"] < 30 and res["loss"] <= 10 else "mauvaise"
            self.link_lbl.setText("Liaison %s — latence %.1f ms, gigue %.1f ms, pertes %d %%%s" % (
                q, res["avg_ms"], res["jitter_ms"], res["loss"],
                "  → préférez le Wi-Fi 5 GHz ou un câble" if q != "bonne" else ""))
        self.run_bg(lambda: self.agent.link(h), done)

    def refresh_remote(self):
        h = self.host()
        if not h:
            return
        def done(res, err):
            if h != self.host():
                return
            if err:
                self.remote = []; self.error(err)
            else:
                self.remember_host(h); self.remote = res
            self.fill_remote()
        self.run_bg(lambda: self.agent.remote(h), done)

    def fill_remote(self):
        h = self.host()
        conn = {(p["host"], p["busid"]) for p in self.ports}
        auto = {(r["host"], r["vid"]) for r in self.rules.get("auto_attach", [])}
        # on affiche aussi un appareil auto-attaché mais actuellement absent
        # un appareil déjà attaché n'est plus listé par le serveur : on le reprend depuis les ports locaux
        seen = {d["busid"] for d in self.remote}
        extra = [{k: p[k] for k in ("busid", "vid", "pid", "name")} for p in self.ports
                 if p["host"] == h and p["busid"] not in seen and p["vid"]]
        devs = sorted(self.remote + extra, key=lambda d: (d["vid"] not in WHEEL_VIDS, d["name"]))
        rows = [(d, (h, d["busid"]) in conn, (h, d["vid"]) in auto) for d in devs]
        key = json.dumps(rows, sort_keys=True, default=str)
        if self._last.get("remote") == key:
            return
        self._last["remote"] = key
        t = self.t_remote
        t.blockSignals(True)
        t.setRowCount(len(rows))
        for r, (d, c, a) in enumerate(rows):
            ci = checkbox_item(c); ci.setData(Qt.UserRole, d)
            t.setItem(r, 0, ci)
            t.setItem(r, 1, QTableWidgetItem(pretty(d)))
            t.setItem(r, 2, QTableWidgetItem("%s:%s  [%s]" % (d["vid"], d["pid"], d["busid"])))
            ai = checkbox_item(a); ai.setData(Qt.UserRole, d)
            t.setItem(r, 3, ai)
        t.blockSignals(False)

    def on_remote_changed(self, it):
        d = it.data(Qt.UserRole); h = self.host()
        if not d:
            return
        on = it.checkState() == Qt.Checked
        if it.column() == 0:
            if on:
                fn = lambda: self.agent.attach(h, d["busid"])
            else:
                port = next((p["port"] for p in self.ports if p["host"] == h and p["busid"] == d["busid"]), None)
                if port is None:
                    return
                fn = lambda: self.agent.detach(port)
        else:
            fn = lambda: self.agent.auto_attach(h, d["vid"], on)
        self.run_bg(fn, lambda r, e: (self.error(e) if e else None, self._invalidate(), self.refresh()))

    # ---------- journal ----------
    def _build_log(self):
        self.log_view = QPlainTextEdit(); self.log_view.setReadOnly(True)
        self.tabs.addTab(self.log_view, "Journal")

    # ---------- rafraîchissement ----------
    def refresh(self):
        if self._busy:
            return
        self._busy = True
        def work():
            self.agent.token = config.read_local_token() or self.agent.token
            out = {"info": self.agent.info()}  # injoignable -> exception -> « inactif »
            try:  # agent joint mais une requête échoue (ex. usbip introuvable) : on affiche la vraie erreur
                out["log"] = self.agent.log()
                out.update(devices=self.agent.devices(), ports=self.agent.ports(), rules=self.agent.rules())
            except AgentError as e:
                out["error"] = str(e)
            return out
        def done(res, err):
            self._busy = False
            if err:
                self.status.setText("● Agent local inactif — %s" % ("cliquez sur « Installer / démarrer l'agent »"))
                self.btn_install.setVisible(True)
                return
            self.btn_install.setVisible(False)
            if "error" in res:
                self.status.setText("⚠ Agent actif sur %s mais en erreur : %s" % (res["info"]["name"], res["error"]))
            else:
                self.status.setText("● Agent actif sur %s (jeton local OK)" % res["info"]["name"])
                self.ports, self.rules = res["ports"], res["rules"]
                self.fill_share(res["devices"])
                self.fill_remote()
            txt = "\n".join(res.get("log", []))
            if self.log_view.toPlainText() != txt:
                self.log_view.setPlainText(txt)
        self.run_bg(work, done)
        if self.host() and not self.remote:
            self.refresh_remote()

    # ---------- agent ----------
    def install_agent(self):
        cmd = config.self_cmd("install-service")
        try:
            if os.name == "nt":
                import ctypes
                rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", cmd[0],
                                                         subprocess.list2cmdline(cmd[1:]), None, 1)
                if rc <= 32:  # ShellExecute: <= 32 = échec (5 = élévation refusée)
                    raise OSError("élévation refusée ou impossible (code %d)" % rc)
            else:
                subprocess.Popen(["pkexec", *cmd])
        except Exception as e:  # noqa
            QMessageBox.warning(self, "Agent", "Impossible de lancer l'installation : %s" % e)

    def show_token(self):
        QMessageBox.information(self, "Jeton de cet agent",
                                "Jeton : %s\n\nFichier : %s" % (config.read_local_token(), config.system_config_path()))


def run():
    app = QApplication(sys.argv)
    w = MainWindow(); w.show()
    sys.exit(app.exec())
