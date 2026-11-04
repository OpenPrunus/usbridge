# usbridge

GUI clic-clic + agent au-dessus de USB/IP (équivalent open source de VirtualHere).

## Prérequis
- Linux : `sudo apt install usbip iw` ; Windows : installer **usbip-win2** (pilote + `usbip.exe`, dans le PATH).
- Python 3.9+ : `python -m venv .venv && .venv/bin/pip install -e .`

## Utilisation
1. Sur chaque PC : `usbridge gui` → bouton « Installer / démarrer l'agent » (une fois, demande l'admin).
2. PC portable (serveur) : onglet *Partager* → cocher le volant + « Auto ».
3. PC de jeu (client) : onglet *Utiliser* → « Rechercher sur le réseau » → cocher « Connecté » + « Auto ».
   Le pilote Thrustmaster doit être installé sur le PC de jeu.

## Wi-Fi
Bouton « Tester la liaison » (latence/gigue/pertes). L'agent Linux coupe l'économie d'énergie Wi-Fi.
Préférer le 5 GHz ; le câble reste le meilleur choix pour le retour de force.

## Sécurité
usbipd (port 3240) n'a pas d'authentification : réseau local de confiance uniquement
(ou restreindre le port 3240 à l'IP du PC de jeu par pare-feu).

## Tests
`.venv/bin/python tests/test_all.py` (faux `usbip`, sans matériel).

## Exécutable Windows
Construit par GitHub Actions (`.github/workflows/build.yml`) : artefact `usbridge-windows` à chaque push,
et `usbridge.exe` joint à la release lors d'un tag `vX.Y.Z`. usbip-win2 reste à installer séparément.
