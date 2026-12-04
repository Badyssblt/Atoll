#!/bin/sh
# Démarre en root juste le temps de donner /data à l'utilisateur de l'hôte (APP_UID), puis abandonne les droits :
# l'image est la même pour tout le monde, mais le serveur uvicorn tourne avec l'UID du propriétaire de tmux
# (il doit pouvoir se connecter à son socket, dans un dossier en 0700).
set -e
uid="${APP_UID:-1000}"
if [ "$(id -u)" = "0" ]; then
  chown "$uid:$uid" /data 2>/dev/null || true
  [ -d /traefik ] && chown "$uid:$uid" /traefik 2>/dev/null || true
  exec setpriv --reuid="$uid" --regid="$uid" --clear-groups -- "$@"
fi
exec "$@"
