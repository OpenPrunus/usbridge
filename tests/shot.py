import os, sys, json, threading, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
d = tempfile.mkdtemp(); os.environ["FAKE_USBIP_STATE"] = d + "/st.json"
TX = {"busid": "1-5", "vid": "044f", "pid": "b669", "name": "Thrustmaster : TX Racing Wheel"}
KB = {"busid": "1-6", "vid": "04d9", "pid": "a232", "name": "Holtek : Keyboard"}
json.dump({"local": [TX, KB], "exported": [TX], "remote": {"10.0.0.9": [TX]}, "ports": []}, open(d + "/st.json", "w"))
from usbridge import config, usbip as U, agent as A
from http.server import ThreadingHTTPServer
config.system_config_path = lambda: d + "/cfg.json"
class F(U.UsbIp):
    def ensure_ready(self): pass
ag = A.Agent(d + "/cfg.json", F(binary=os.path.abspath("tests/fakebin/usbip")))
srv = ThreadingHTTPServer(("127.0.0.1", 3241), A.make_handler(ag)); threading.Thread(target=srv.serve_forever, daemon=True).start()
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from usbridge import gui
gui.config.save_gui = lambda x: None
app = QApplication([]); w = gui.MainWindow(); w.cb_host.setCurrentText("10.0.0.9"); w.show()
def snap():
    w.grab().save(d + "/s1.png"); w.tabs.setCurrentIndex(1)
    QTimer.singleShot(1500, lambda: (w.grab().save("/tmp/s2.png"), app.quit()))
    os.system("cp %s/s1.png /tmp/s1.png" % d)
QTimer.singleShot(3000, snap); app.exec(); print("status:", w.status.text())
