import argparse, os, shlex, subprocess, sys
from . import config


def install_service():
    exe = config.self_cmd("agent")
    if os.name == "nt":
        subprocess.run(["schtasks", "/Create", "/F", "/TN", "usbridge-agent", "/SC", "ONSTART",
                        "/RL", "HIGHEST", "/RU", "SYSTEM", "/TR", subprocess.list2cmdline(exe)], check=True)
        subprocess.run(["schtasks", "/Run", "/TN", "usbridge-agent"], check=True)
        return
    for d in ("/lib/systemd/system", "/usr/lib/systemd/system"):  # paquet .deb
        if os.path.exists(d + "/usbridge.service"):
            subprocess.run(["systemctl", "enable", "--now", "usbridge.service"], check=True)
            print("Service usbridge (paquet) activé et démarré.")
            return
    unit = """[Unit]
Description=usbridge agent (USB over IP)
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=%s
Restart=always

[Install]
WantedBy=multi-user.target
""" % " ".join(shlex.quote(a) for a in exe)
    with open("/etc/systemd/system/usbridge.service", "w") as f:
        f.write(unit)
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "--now", "usbridge.service"], check=True)
    print("Service usbridge installé et démarré.")


def main():
    ap = argparse.ArgumentParser(prog="usbridge")
    sub = ap.add_subparsers(dest="cmd")
    a = sub.add_parser("agent", help="lance l'agent (admin/root requis)")
    a.add_argument("--config", default=config.system_config_path())
    a.add_argument("--port", type=int)
    a.add_argument("--bind")
    sub.add_parser("gui", help="interface graphique (défaut)")
    sub.add_parser("install-service", help="installe l'agent en service (admin/root)")
    args = ap.parse_args()
    if args.cmd == "agent":
        from .agent import Agent
        ag = Agent(args.config)
        if args.port: ag.cfg["port"] = args.port
        if args.bind: ag.cfg["bind"] = args.bind
        ag.run()
    elif args.cmd == "install-service":
        install_service()
    else:
        from .gui import run
        run()


if __name__ == "__main__":
    main()
