"""Tests de l'interface (PySide6 hors écran) : l'agent est simulé, run_bg est rendu synchrone."""
import ctypes, os, sys, tempfile, time
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
d = tempfile.mkdtemp()
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox
from usbridge import config, gui
config.user_gui_path = lambda: d + "/gui.json"  # ne jamais écrire dans le vrai gui.json

app = QApplication.instance() or QApplication([])
TX = {"busid": "1-5", "vid": "044f", "pid": "b669", "name": "Thrustmaster TX"}
KB = {"busid": "1-6", "vid": "04d9", "pid": "a232", "name": "Clavier"}

def sync(fn, cb):
    try: r, e = fn(), None
    except Exception as ex: r, e = None, ex
    cb(r, e)

def window(hosts=()):
    with mock.patch.object(config, "user_gui_path", return_value=d + "/gui.json"), \
         mock.patch.object(config, "read_local_token", return_value="tok"):
        w = gui.MainWindow()
    w.timer.stop(); w.run_bg = sync
    w.gui_cfg = {"hosts": list(hosts)}
    w.agent = mock.Mock(name="agent")
    w.agent.info.return_value = {"name": "Elliot"}; w.agent.devices.return_value = []; w.agent.ports.return_value = []
    w.agent.rules.return_value = {"auto_attach": []}; w.agent.log.return_value = []; w.agent.remote.return_value = []
    return w

def toggle(table, row, col, on):
    it = table.item(row, col); it.setCheckState(Qt.Checked if on else Qt.Unchecked)

assert gui.pretty({"vid": "044f", "name": "TX"}).startswith("🏎") and gui.pretty({"vid": "0000", "name": ""}) == "(sans nom)"

# --- run_bg réel (thread + signal) ---
w = window(); out = []
gui.MainWindow.run_bg(w, lambda: 42, lambda r, e: out.append((r, e)))
gui.MainWindow.run_bg(w, lambda: 1 / 0, lambda r, e: out.append((r, type(e))))
t = time.time()
while len(out) < 2 and time.time() - t < 5: app.processEvents(); time.sleep(0.01)
assert sorted(out, key=str) == [(42, None), (None, ZeroDivisionError)], out
w.error("oups"); assert "oups" in w.status.text()

# --- onglet Partager ---
w = window()
devs = [dict(KB, shared=False, auto=False), dict(TX, shared=True, auto=True)]
w.agent.devices.return_value = devs
w.fill_share(devs); assert w.t_share.rowCount() == 2 and "Thrustmaster" in w.t_share.item(0, 1).text()
w.fill_share(devs)  # identique : pas de reconstruction
toggle(w.t_share, 0, 0, False); w.agent.unshare.assert_called_with("1-5")
toggle(w.t_share, 1, 0, True); w.agent.share.assert_called_with("1-6")
toggle(w.t_share, 1, 3, True); w.agent.auto_share.assert_called_with("04d9", True)
w.agent.share.side_effect = RuntimeError("non"); w.error = mock.Mock(); toggle(w.t_share, 1, 0, True)
assert "non" in str(w.error.call_args)
w.on_share_changed(mock.Mock(data=lambda role: None))  # ligne sans données

# --- onglet Utiliser ---
w = window(); w.cb_host.setCurrentText("10.0.0.9")
w.remote = [TX, KB]; w.ports = [{"host": "10.0.0.9", "busid": "1-5", "port": 3}]
w.rules = {"auto_attach": [{"host": "10.0.0.9", "vid": "044f"}]}
w.agent.ports.return_value = w.ports; w.agent.rules.return_value = w.rules; w.agent.remote.return_value = w.remote
w.fill_remote(); assert w.t_remote.rowCount() == 2
w.fill_remote()
assert w.t_remote.item(0, 0).checkState() == Qt.Checked and w.t_remote.item(0, 3).checkState() == Qt.Checked
toggle(w.t_remote, 0, 0, False); w.agent.detach.assert_called_with(3)
toggle(w.t_remote, 1, 0, True); w.agent.attach.assert_called_with("10.0.0.9", "1-6")
toggle(w.t_remote, 1, 3, True); w.agent.auto_attach.assert_called_with("10.0.0.9", "04d9", True)
# appareil attaché mais plus listé par le serveur : affiché et coché depuis les ports locaux
w.remote = []; w.ports = [{"host": "10.0.0.9", "busid": "1-3", "port": 1, "vid": "044f", "pid": "b65d", "name": "Wheel"},
                          {"host": "autre", "busid": "1-4", "port": 2, "vid": "044f", "pid": "b65d", "name": "x"}]
w._invalidate(); w.fill_remote()
assert w.t_remote.rowCount() == 1 and w.t_remote.item(0, 0).checkState() == Qt.Checked
w.remote = [TX, KB]
w.ports = []; w.agent.ports.return_value = []; w.agent.detach.reset_mock(); w._invalidate(); w.fill_remote()
w.run_bg = lambda fn, cb: None  # inerte : la case reste cochée
toggle(w.t_remote, 0, 0, True)  # coché puis la connexion a disparu : rien à détacher
toggle(w.t_remote, 0, 0, False); w.agent.detach.assert_not_called()
w.on_remote_changed(mock.Mock(data=lambda role: None))

# --- hôtes mémorisés, recherche réseau ---
w = window(); w.remember_host(""); w.remember_host("a"); w.remember_host("a")
assert w.gui_cfg["hosts"] == ["a"] and w.cb_host.count() >= 1
with mock.patch.object(QMessageBox, "information") as info, mock.patch.object(gui, "discover", return_value=[]):
    w.find_hosts(); assert info.called
with mock.patch.object(QMessageBox, "information") as info, mock.patch.object(gui, "discover", side_effect=OSError):
    w.find_hosts(); assert info.called
with mock.patch.object(gui, "discover", return_value=[{"name": "Elliot", "host": "10.0.0.9", "port": 3241}]):
    w.find_hosts(); assert w.host() == "10.0.0.9" and "Elliot" in w.status.text()

# --- test de liaison ---
w = window(); w.cb_host.setCurrentText("")
w.test_link(); w.agent.link.assert_not_called()
w.cb_host.setCurrentText("h")
for res, want in (({"ok": True, "avg_ms": 1, "jitter_ms": 2, "loss": 0}, "bonne"),
                  ({"ok": True, "avg_ms": 9, "jitter_ms": 20, "loss": 5}, "moyenne"),
                  ({"ok": True, "avg_ms": 90, "jitter_ms": 50, "loss": 30}, "mauvaise"),
                  ({"ok": False, "loss": 100}, "injoignable")):
    w.agent.link.return_value = res; w.test_link(); assert want in w.link_lbl.text(), w.link_lbl.text()
w.agent.link.side_effect = RuntimeError("délai"); w.test_link(); assert "délai" in w.link_lbl.text()

# --- rafraîchissement distant ---
w = window(); w.cb_host.setCurrentText("")
w.refresh_remote(); w.agent.remote.assert_not_called()
w.cb_host.setCurrentText("h"); w.agent.remote.reset_mock()
w.agent.remote.return_value = [TX]; w.refresh_remote(); assert w.remote == [TX] and w.t_remote.rowCount() == 1
w.agent.remote.side_effect = RuntimeError("hors ligne"); w.refresh_remote(); assert w.remote == [] and "hors ligne" in w.status.text()
w.agent.remote.side_effect = None
cbs = []; w.run_bg = lambda fn, cb: cbs.append((fn, cb))  # hôte changé pendant la requête : résultat ignoré
w.refresh_remote(); w.cb_host.setCurrentText("autre"); cbs[0][1]([KB], None); assert w.remote == []

# --- rafraîchissement général ---
w = window(); w.cb_host.setCurrentText("")
full = {"name": "Elliot"}
w.agent.info.return_value = full; w.agent.devices.return_value = [dict(TX, shared=False, auto=False)]
w.agent.ports.return_value = []; w.agent.rules.return_value = {"auto_attach": []}; w.agent.log.return_value = ["l1", "l2"]
w.refresh(); assert "Elliot" in w.status.text() and w.log_view.toPlainText() == "l1\nl2" and not w.btn_install.isVisibleTo(w)
w.refresh(); w._busy = True; w.agent.info.reset_mock(); w.refresh(); w.agent.info.assert_not_called()
w._busy = False; w.cb_host.setCurrentText("h"); w.remote = []; w.agent.remote.return_value = [TX]; w.refresh(); assert w.remote == [TX]
w.agent.devices.side_effect = gui.AgentError("commande 'usbip' introuvable"); w.refresh()
assert "en erreur" in w.status.text() and "usbip" in w.status.text() and not w.btn_install.isVisibleTo(w) and w.log_view.toPlainText() == "l1\nl2"
w.agent.devices.side_effect = None
w.agent.info.side_effect = RuntimeError("down"); w.refresh(); assert "inactif" in w.status.text() and w.btn_install.isVisibleTo(w)

# --- agent : installation et jeton ---
w = window()
with mock.patch.object(gui.subprocess, "Popen") as po: w.install_agent(); assert po.call_args.args[0][0] == "pkexec"
with mock.patch.object(gui.subprocess, "Popen", side_effect=OSError("pkexec ?")), mock.patch.object(QMessageBox, "warning") as warn:
    w.install_agent(); assert "pkexec" in warn.call_args.args[2]
shell = mock.Mock()
with mock.patch.object(gui.os, "name", "nt"), mock.patch.object(ctypes, "windll", create=True) as wl:
    wl.shell32.ShellExecuteW.return_value = 42
    w.install_agent(); assert wl.shell32.ShellExecuteW.call_args.args[1] == "runas"
with mock.patch.object(gui.os, "name", "nt"), mock.patch.object(ctypes, "windll", create=True) as wl, mock.patch.object(QMessageBox, "warning") as warn:
    wl.shell32.ShellExecuteW.return_value = 5  # élévation refusée : doit être signalé
    w.install_agent(); assert "code 5" in warn.call_args.args[2]
with mock.patch.object(QMessageBox, "information") as info, mock.patch.object(config, "read_local_token", return_value="sekret"):
    w.show_token(); assert "sekret" in info.call_args.args[2]

# --- point d'entrée ---
with mock.patch.object(gui, "QApplication") as qa, mock.patch.object(gui, "MainWindow") as mw, mock.patch.object(gui.sys, "exit") as ex:
    gui.run(); mw.return_value.show.assert_called_once(); ex.assert_called_once()
print("TESTS GUI OK")
