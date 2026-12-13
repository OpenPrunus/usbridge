# Module noyau `usbip-host` corrigé

Copie de `drivers/usb/usbip` (Linux 7.3) avec `short-control.patch` déjà appliqué. Licence : GPL-2.0-or-later (voir `COPYING`), comme l'original.

**Pourquoi :** usbip-win2 demande une erreur (`URB_SHORT_NOT_OK`) quand une lecture de contrôle est plus courte que prévu. Un vrai port USB l'accepte. Les bases Thrustmaster répondent court pendant leur initialisation : sans ce correctif, leur pilote Windows échoue avec le code 10.

**Pour qui :** le PC Linux qui partage un volant Thrustmaster vers Windows. Inutile pour les autres périphériques, sauf échec similaire.

## Installation (DKMS)

```sh
sudo apt install dkms linux-headers-amd64
sudo mkdir -p /usr/src/usbridge-usbip-host-1.0
sudo cp Kbuild dkms.conf *.c *.h /usr/src/usbridge-usbip-host-1.0/
sudo dkms install usbridge-usbip-host/1.0
sudo modprobe -r usbip_host && sudo modprobe usbip-host
```

Seuls les noyaux 7.3.x sont pris en charge. Pour un autre noyau, reprendre les fichiers de sa version, réappliquer `short-control.patch` et adapter `BUILD_EXCLUSIVE_KERNEL` dans `dkms.conf`. Avec Secure Boot, la clé de DKMS doit être enregistrée (`mokutil --import`).

Retrait : `sudo dkms remove usbridge-usbip-host/1.0 --all`.
