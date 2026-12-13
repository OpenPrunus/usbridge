#!/bin/sh
# Usage: packaging/build-deb.sh [version]  -> dist/usbridge_<version>_all.deb
set -eu
cd "$(dirname "$0")/.."
VER="${1:-$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)}"
VER="${VER#v}"
ROOT="$(mktemp -d)"; PKG="$ROOT/usbridge_${VER}_all"
install -d "$PKG/DEBIAN" "$PKG/usr/lib/python3/dist-packages" "$PKG/usr/bin" \
  "$PKG/usr/lib/systemd/system" "$PKG/usr/share/applications" "$PKG/usr/share/doc/usbridge"
cp -r usbridge "$PKG/usr/lib/python3/dist-packages/"
find "$PKG" -name __pycache__ -prune -exec rm -rf {} +
printf '#!/bin/sh\nexec python3 -m usbridge "$@"\n' > "$PKG/usr/bin/usbridge"
chmod 755 "$PKG/usr/bin/usbridge"
cat > "$PKG/usr/lib/systemd/system/usbridge.service" <<UNIT
[Unit]
Description=usbridge agent (USB over IP)
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=/usr/bin/usbridge agent
Restart=always

[Install]
WantedBy=multi-user.target
UNIT
cat > "$PKG/usr/share/applications/usbridge.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=usbridge
Comment=Partager / utiliser des périphériques USB sur le réseau
Exec=usbridge gui
Icon=drive-removable-media-usb
Categories=Utility;System;
DESK
cat > "$PKG/DEBIAN/control" <<CTL
Package: usbridge
Version: $VER
Architecture: all
Maintainer: Prunus <prunus@ecuri.es>
Section: utils
Homepage: https://github.com/OpenPrunus/usbridge
Priority: optional
Depends: python3 (>= 3.9), python3-pyside6.qtcore, python3-pyside6.qtgui, python3-pyside6.qtwidgets, python3-zeroconf, usbip, iw
Description: USB sur IP en clic-clic (équivalent libre de VirtualHere)
 Agent + interface graphique au-dessus de USB/IP : partage de périphériques
 USB (volants, manettes...) vers un autre PC, avec reconnexion automatique.
CTL
cat > "$PKG/DEBIAN/postinst" <<'PI'
#!/bin/sh
set -e
if [ "$1" = configure ] && [ -d /run/systemd/system ]; then
  systemctl daemon-reload || true
  systemctl enable --now usbridge.service || true
fi
PI
cat > "$PKG/DEBIAN/prerm" <<'PR'
#!/bin/sh
set -e
if [ "$1" = remove ] && [ -d /run/systemd/system ]; then
  systemctl disable --now usbridge.service || true
fi
PR
cat > "$PKG/usr/share/doc/usbridge/copyright" <<CR
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: usbridge
Source: https://github.com/OpenPrunus/usbridge

Files: *
Copyright: 2026 Prunus
License: GPL-3+
 Distribué sous GNU GPL v3 ou ultérieure (voir /usr/share/common-licenses/GPL-3).
CR
printf 'usbridge (%s) unstable; urgency=low\n\n  * Version %s.\n\n -- Prunus <prunus@ecuri.es>  %s\n' "$VER" "$VER" "$(date -R)" | gzip -9n > "$PKG/usr/share/doc/usbridge/changelog.gz"
find "$PKG" -type d -exec chmod 755 {} +
find "$PKG/usr" -type f ! -name usbridge -exec chmod 644 {} +
chmod 755 "$PKG/usr/bin/usbridge" "$PKG/DEBIAN/postinst" "$PKG/DEBIAN/prerm"
mkdir -p dist
dpkg-deb --root-owner-group --build "$PKG" "dist/usbridge_${VER}_all.deb" >/dev/null
echo "dist/usbridge_${VER}_all.deb"
