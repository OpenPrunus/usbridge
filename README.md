# usbridge

Partager un périphérique USB d'un PC à l'autre par le réseau, en quelques clics : une interface et un agent au-dessus de USB/IP.

*Share USB devices between PCs over your LAN: a small GUI and agent on top of USB/IP, from Linux to Linux or Windows. The interface is in French.*

Écrit pour jouer sur un PC Windows avec un volant Thrustmaster branché sur un portable Linux, retour de force compris.

| | Partager un périphérique | Utiliser un périphérique distant |
|---|---|---|
| **Linux** | oui | oui |
| **Windows** | non (usbip-win2 est client seulement) | oui |

## Installation

Les paquets sont dans les [releases](https://github.com/OpenPrunus/usbridge/releases).

- **Debian 13 et dérivés :** `sudo apt install ./usbridge_*_all.deb`. L'agent démarre avec le système.
- **Windows 10/11 :**
  1. Installer [usbip-win2](https://github.com/vadimgrn/usbip-win2/releases).
  2. Copier `usbridge.exe` dans `C:\Program Files\usbridge`. L'agent tourne avec tous les droits : ne le laissez pas dans un dossier modifiable sans droits d'administrateur, comme Téléchargements.
  3. Le lancer et cliquer sur « Installer / démarrer l'agent ».
- **Depuis les sources :** `sudo apt install usbip iw`, puis `python3 -m venv .venv && .venv/bin/pip install -e .`

`usbridge.exe` n'est pas signé : Windows SmartScreen peut afficher un avertissement. Chaque release fournit les empreintes dans `SHA256SUMS`.

## Utilisation

1. **PC qui partage** (Linux), onglet *Partager* : cocher le périphérique.
2. **PC qui utilise**, onglet *Utiliser* : « Rechercher sur le réseau », puis cocher « Connecté ».

La case « Auto » rend l'autorisation **permanente pour toute la marque du périphérique** (même identifiant de vendeur USB). À réserver au volant. Ne partagez pas une clé USB encore montée : éjectez-la d'abord.

### Volants Thrustmaster

- Installer le pilote Thrustmaster sur le PC Windows.
- Sur le PC Linux, installer le module noyau corrigé : [`kmod/`](kmod/README.md). Sans lui, le pilote Windows échoue avec le code 10.
- Testé avec une base TX et Le Mans Ultimate sous Windows 11.
- Mettre à jour le firmware du volant en branchement direct, jamais à travers le réseau.

### Réseau

Préférer le câble, surtout pour le retour de force. « Tester la liaison » mesure la latence, la gigue et les pertes. En Wi-Fi, utiliser le 5 GHz ; l'agent Linux coupe l'économie d'énergie de la carte.

## Sécurité

À utiliser **uniquement sur un réseau local de confiance** :

- `usbipd` (port 3240) n'a ni authentification ni chiffrement : toute machine du réseau peut prendre un périphérique partagé. Limitez ce port par pare-feu à l'adresse du PC client.
- L'API de l'agent (port 3241) est protégée par un jeton, mais passe en HTTP non chiffré. Tous les comptes du PC peuvent lire ce jeton.

Pour signaler une faille : `prunus@ecuri.es`, plutôt qu'une issue publique.

## Développement

```sh
.venv/bin/pip install coverage
for t in all unit cov gui; do QT_QPA_PLATFORM=offscreen .venv/bin/python tests/test_$t.py; done
```

Les tests utilisent un faux `usbip` : ni matériel ni droits root. La CI exige 100 % de couverture. Les issues et pull requests sont bienvenues.

Publier une version : mettre à jour `pyproject.toml` et `usbridge/__init__.py`, puis pousser un tag `vX.Y.Z`. La CI construit le `.deb`, le `.exe` et la release.

## Licence

[GPL-3.0-or-later](LICENSE), © 2026 Prunus. Le dossier `kmod/` vient du noyau Linux et reste sous [GPL-2.0-or-later](kmod/COPYING).

Projet indépendant, sans lien avec Thrustmaster, VirtualHere ou usbip-win2. Les marques citées appartiennent à leurs propriétaires.
