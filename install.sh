#!/usr/bin/env bash
# Installe Atoll sur un Ubuntu Server (ou Debian) en une commande :
#
#   docker run --rm ghcr.io/badyssblt/atoll:latest cat /dist/install.sh | sudo bash
#
# Aucun code source n'est nécessaire : l'image publiée contient Atoll et ses fichiers d'installation (docker-compose.yml,
# commande `atoll`…). Le script les extrait dans /opt/atoll. (Lancé depuis une copie des sources, il construit l'image sur place.)
# Le script : installe Docker et Tailscale si besoin, prépare la configuration (.env), télécharge et démarre Atoll,
# l'expose uniquement sur Tailscale (HTTPS si possible), puis affiche l'adresse et le code d'installation.
# Tout le reste (compte administrateur, fuseau horaire, corbeille…) se règle ensuite dans l'application.
# Relancer le script est sans danger : la configuration, les secrets et les données sont conservés.
set -euo pipefail

# Image proposée par défaut (remplacée à la construction par celle de la version : voir le Dockerfile).
IMAGE_DEFAULT="ghcr.io/badyssblt/atoll:latest"
IMAGE="${ATOLL_IMAGE:-$IMAGE_DEFAULT}"
DIR="/opt/atoll"
SHARE=""
SHARE_ARG=0
DISK_WRITE=0
TS_SERVE=1
GPU="auto"
DRY=0
UNITS_ONLY=0   # --units-only : (re)crée seulement les services de l'hôte (appelé par « atoll update »)
RUN_USER="${SUDO_USER:-}"

say()  { printf '\033[1;34m▸\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m✗\033[0m %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<USAGE
Installation d'Atoll.
  --image REF          image à installer (défaut : $IMAGE_DEFAULT ; ex. ghcr.io/badyssblt/atoll:1.2.0 pour fixer une version)
  --dir DIR            dossier d'installation (défaut : /opt/atoll)
  --share DIR          dossier partagé (défaut : /srv/partage)
  --user NOM           utilisateur Linux dont on voit les sessions tmux / Claude Code (défaut : l'utilisateur de sudo)
  --disk-write         monter le disque de l'hôte en lecture-écriture (Atoll garde un interrupteur dans Réglages, éteint par défaut)
  --no-tailscale-serve ne pas essayer le HTTPS de Tailscale : écouter directement sur l'IP Tailscale (http)
  --gpu | --no-gpu     forcer ou refuser la réservation du GPU Nvidia (défaut : détection)
  --units-only         ne (re)crée que les services de l'hôte (atoll-claude, atoll-expose…), sans toucher à Atoll ni au .env
  --dry-run            ne rien installer ni démarrer : affiche seulement la configuration qui serait écrite
USAGE
}

while [ $# -gt 0 ]; do
  case "$1" in
    --image) IMAGE="${2:?--image demande une référence}"; shift ;;
    --dir) DIR="${2:?--dir demande un dossier}"; shift ;;
    --share) SHARE="${2:?--share demande un dossier}"; SHARE_ARG=1; shift ;;
    --user) RUN_USER="${2:?--user demande un nom}"; shift ;;
    --disk-write) DISK_WRITE=1 ;;
    --no-tailscale-serve) TS_SERVE=0 ;;
    --gpu) GPU=yes ;;
    --no-gpu) GPU=no ;;
    --units-only) UNITS_ONLY=1 ;;
    --dry-run) DRY=1 ;;
    -h|--help) usage; exit 0 ;;
    *) usage; die "option inconnue : $1" ;;
  esac
  shift
done

# ---------- vérifications ----------
[ "$(uname -s)" = "Linux" ] || [ "$DRY" = 1 ] || die "Atoll s'installe sur Linux (Ubuntu Server recommandé)."
if [ -r /etc/os-release ]; then
  . /etc/os-release
  case "${ID:-}${ID_LIKE:-}" in *ubuntu*|*debian*) ;; *) warn "Système non testé (${PRETTY_NAME:-inconnu}) : prévu pour Ubuntu / Debian." ;; esac
fi
if [ "$DRY" = 0 ] && [ "$(id -u)" -ne 0 ]; then
  [ -f "$0" ] || die "Lance la commande avec « sudo bash » (ex. : curl -fsSL <adresse> | sudo bash)."
  say "Droits administrateur nécessaires : relance avec sudo."
  exec sudo -E bash "$0" "$@"
fi
[ -n "$RUN_USER" ] && [ "$RUN_USER" != root ] || RUN_USER="$(logname 2>/dev/null || true)"
if [ -z "$RUN_USER" ] || [ "$RUN_USER" = root ]; then
  [ "$DRY" = 1 ] && RUN_USER="${USER:-user}" || die "Lance le script avec « sudo » depuis ton compte habituel (ou ajoute --user NOM) : Atoll doit savoir dont il montre les sessions tmux."
fi
id "$RUN_USER" >/dev/null 2>&1 || die "Utilisateur introuvable : $RUN_USER"
APP_UID="$(id -u "$RUN_USER")"
RUN_HOME="$(getent passwd "$RUN_USER" 2>/dev/null | cut -d: -f6 || true)"; RUN_HOME="${RUN_HOME:-/home/$RUN_USER}"
SHARE="${SHARE:-/srv/partage}"

run() { if [ "$DRY" = 1 ]; then echo "  (dry-run) $*"; else "$@"; fi; }
rand_hex()  { if command -v openssl >/dev/null; then openssl rand -hex "$1"; else head -c "$1" /dev/urandom | od -An -tx1 | tr -d ' \n'; fi; }
rand_code() { local c; c="$(LC_ALL=C tr -dc 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789' < /dev/urandom | head -c 12 || true)"; echo "${c:0:4}-${c:4:4}-${c:8:4}"; }

# Mode « sources » : le script est dans une copie des sources (Dockerfile à côté) -> on construit l'image sur place.
# Mode « image » (normal) : on télécharge l'image et on en extrait les fichiers d'installation dans $DIR.
SRC="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"
BUILD=0
if [ -n "$SRC" ] && [ -f "$SRC/docker-compose.yml" ] && [ -f "$SRC/Dockerfile" ]; then
  BUILD=1; DIR="$SRC"; IMAGE="atoll:local"
fi
ENV_FILE="$DIR/.env"
envget() { [ -f "$ENV_FILE" ] && sed -n "s/^$1=//p" "$ENV_FILE" | tail -1 || true; }
# Réinstallation : on garde le dossier partagé déjà choisi, sauf --share explicite.
[ "$SHARE_ARG" = 1 ] || [ -z "$(envget SHARE_DIR)" ] || SHARE="$(envget SHARE_DIR)"

# ---------- Docker ----------
if [ "$DRY" = 0 ]; then
  if ! command -v docker >/dev/null; then
    say "Installation de Docker…"
    curl -fsSL https://get.docker.com | sh
  fi
  docker compose version >/dev/null 2>&1 || die "« docker compose » est introuvable : installe le plugin docker-compose-plugin."
  systemctl enable --now docker >/dev/null 2>&1 || true
fi

# ---------- Tailscale ----------
TS_IP=""; TS_DNS=""
if [ "$DRY" = 0 ]; then
  if ! command -v tailscale >/dev/null; then
    say "Installation de Tailscale…"
    curl -fsSL https://tailscale.com/install.sh | sh
  fi
  if ! tailscale ip -4 >/dev/null 2>&1; then
    say "Connexion à ton réseau Tailscale : ouvre le lien affiché ci-dessous pour autoriser cette machine."
    tailscale up
  fi
  TS_IP="$(tailscale ip -4 | head -1)"
  TS_DNS="$(tailscale status --json 2>/dev/null | sed -n 's/.*"DNSName": *"\([^"]*\)".*/\1/p' | head -1 | sed 's/\.$//')"
  [ -n "$TS_IP" ] || die "Impossible d'obtenir l'adresse Tailscale (tailscale ip -4)."
else
  TS_IP="100.64.0.1"; TS_DNS="atoll.exemple.ts.net"
fi

# ---------- fichiers d'installation ----------
if [ "$BUILD" = 1 ]; then
  say "Sources détectées dans $DIR : l'image sera construite sur place."
elif [ "$UNITS_ONLY" = 1 ]; then
  :   # les fichiers d'installation viennent d'être extraits par « atoll update »
else
  say "Téléchargement de l'image $IMAGE"
  if [ "$DRY" = 0 ]; then
    docker pull "$IMAGE" || die "Impossible de télécharger $IMAGE (réseau, ou image non publique : voir docs/INSTALL.md)."
    mkdir -p "$DIR"
    # Les fichiers d'installation sont dans l'image : on les extrait sans toucher au .env existant.
    docker run --rm --entrypoint tar "$IMAGE" -C /dist -cf - . | tar -C "$DIR" -xf -
    chmod 755 "$DIR/install.sh" "$DIR/atoll"
  fi
fi

# ---------- dossiers ----------
say "Préparation des dossiers (partage : $SHARE)"
run mkdir -p "$SHARE/apps"
run chown "$RUN_USER" "$SHARE" "$SHARE/apps"
# Le socket tmux est dans /tmp, vidé à chaque redémarrage : on le recrée au démarrage, avant Docker, pour qu'il appartienne bien à l'utilisateur.
if [ "$DRY" = 0 ]; then
  # /run/atoll : boîte aux lettres d'Atoll vers l'hôte (voir atoll-power plus bas), accessible à cet utilisateur seul.
  printf 'd /tmp/tmux-%s 0700 %s - -\nd /run/atoll 0700 %s - -\n' "$APP_UID" "$RUN_USER" "$RUN_USER" > /etc/tmpfiles.d/atoll.conf
  systemd-tmpfiles --create /etc/tmpfiles.d/atoll.conf 2>/dev/null || install -d -m 700 -o "$RUN_USER" "/tmp/tmux-$APP_UID" /run/atoll
fi
# Serveur tmux de l'hôte : le terminal d'Atoll ouvre ses shells dedans. Il doit tourner en permanence (sinon « Nouveau shell » refuse
# de démarrer un tmux dans le conteneur). Ne fait rien si la session « main » existe déjà (`new-session -A` essaierait alors
# de s'y attacher et échouerait sans terminal).
if [ "$DRY" = 0 ]; then
  if ! command -v tmux >/dev/null; then
    say "Installation de tmux…"
    apt-get install -y tmux >/dev/null 2>&1 || warn "tmux n'a pas pu être installé : installe-le à la main (apt install tmux)."
  fi
  if command -v tmux >/dev/null && [ -d /run/systemd/system ]; then
    cat > /etc/systemd/system/atoll-tmux.service <<UNIT
[Unit]
Description=Serveur tmux pour le terminal d'Atoll
After=systemd-tmpfiles-setup.service

[Service]
Type=forking
User=$RUN_USER
ExecStart=/bin/sh -c '$(command -v tmux) has-session -t main 2>/dev/null || exec $(command -v tmux) new-session -d -s main'

[Install]
WantedBy=multi-user.target
UNIT
    systemctl daemon-reload && systemctl enable --now atoll-tmux.service >/dev/null 2>&1 \
      || warn "Le service atoll-tmux n'a pas démarré : lance « tmux new -d -s main » à la main (voir journalctl -u atoll-tmux)."
  fi
  if [ -d /run/systemd/system ]; then
    # Redémarrer / éteindre depuis Réglages : Atoll n'a aucun droit sur l'hôte, il dépose seulement « reboot » ou « poweroff »
    # dans /run/atoll/power ; ce service (root) ne comprend que ces deux mots, supprime le fichier puis agit.
    install -d /usr/local/sbin
    cat > /usr/local/sbin/atoll-power <<'POWER'
#!/bin/sh
f=/run/atoll/power
a="$(head -c 16 "$f" 2>/dev/null)"
rm -f "$f"
case "$a" in
  reboot) exec systemctl reboot ;;
  poweroff) exec systemctl poweroff ;;
esac
POWER
    chmod 755 /usr/local/sbin/atoll-power
    cat > /etc/systemd/system/atoll-power.path <<'UNIT'
[Unit]
Description=Demande de redémarrage ou d'arrêt venant d'Atoll

[Path]
PathExists=/run/atoll/power

[Install]
WantedBy=multi-user.target
UNIT
    cat > /etc/systemd/system/atoll-power.service <<'UNIT'
[Unit]
Description=Redémarrer ou éteindre le serveur à la demande d'Atoll

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/atoll-power
UNIT
    systemctl daemon-reload && systemctl enable --now atoll-power.path >/dev/null 2>&1 \
      || warn "Le service atoll-power n'a pas démarré : « Redémarrer / Éteindre » restera indisponible dans Réglages."
    # Mettre à jour Atoll depuis l'interface : Atoll dépose seulement un numéro de version (X.Y.Z) dans /run/atoll/update ; ce service (root)
    # vérifie le format, lance « atoll update --version X.Y.Z » (qui remplace le conteneur d'Atoll : d'où un service sur l'hôte) et note la
    # progression dans /run/atoll/update.status, que l'interface lit. Le journal complet est dans /run/atoll/update.log.
    cat > /usr/local/sbin/atoll-update <<'UPDATE'
#!/bin/sh
d=/run/atoll
v="$(head -c 32 "$d/update" 2>/dev/null | tr -d '\n')"
rm -f "$d/update"
printf '%s' "$v" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$' || exit 0
state() {
  printf '{"state":"%s","version":"%s"}\n' "$1" "$v" > "$d/update.status.tmp" && chmod 644 "$d/update.status.tmp" \
    && mv "$d/update.status.tmp" "$d/update.status"
}
state running
if /usr/local/bin/atoll update --version "$v" > "$d/update.log" 2>&1; then state done; else state failed; fi
UPDATE
    chmod 755 /usr/local/sbin/atoll-update
    cat > /etc/systemd/system/atoll-update.path <<'UNIT'
[Unit]
Description=Demande de mise à jour venant d'Atoll

[Path]
PathExists=/run/atoll/update

[Install]
WantedBy=multi-user.target
UNIT
    cat > /etc/systemd/system/atoll-update.service <<'UNIT'
[Unit]
Description=Mettre à jour Atoll à la demande de l'interface

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/atoll-update
UNIT
    systemctl daemon-reload && systemctl enable --now atoll-update.path >/dev/null 2>&1 \
      || warn "Le service atoll-update n'a pas démarré : « Mettre à jour » restera indisponible dans l'interface (atoll update sur le serveur)."
    # Mises à jour du système depuis l'interface : Atoll dépose seulement « check » ou « upgrade » dans /run/atoll/apt ; ce service (root) lance
    # alors $DIR/atoll-apt.py (apt-get update, puis upgrade : jamais de suppression de paquets) et écrit son état dans /run/atoll/apt.json.
    # Le script est lu dans $DIR (propriété de root) : « atoll update » le tient à jour sans rejouer cette installation.
    if [ -f "$DIR/atoll-apt.py" ] && command -v python3 >/dev/null && command -v apt-get >/dev/null; then
      cat > /etc/systemd/system/atoll-apt.path <<'UNIT'
[Unit]
Description=Demande de mise à jour du système venant d'Atoll

[Path]
PathExists=/run/atoll/apt

[Install]
WantedBy=multi-user.target
UNIT
      cat > /etc/systemd/system/atoll-apt.service <<UNIT
[Unit]
Description=Mettre à jour le système à la demande d'Atoll

[Service]
Type=oneshot
ExecStart=$(command -v python3) $DIR/atoll-apt.py
UNIT
      systemctl daemon-reload && systemctl enable --now atoll-apt.path >/dev/null 2>&1         || warn "Le service atoll-apt n'a pas démarré : les mises à jour du système resteront indisponibles dans Réglages (apt sur le serveur)."
    fi
    # Mode silencieux (Moniteur) : Atoll dépose seulement « quiet », « balanced » ou « full » dans /run/atoll/perf ; ce service (root) lance
    # $DIR/atoll-perf.py, qui règle le turbo et le plafond de fréquence du processeur dans /sys, et rétablit le dernier choix à chaque démarrage.
    if [ -f "$DIR/atoll-perf.py" ] && command -v python3 >/dev/null; then
      cat > /etc/systemd/system/atoll-perf.path <<'UNIT'
[Unit]
Description=Demande de réglage de performance venant d'Atoll

[Path]
PathExists=/run/atoll/perf

[Install]
WantedBy=multi-user.target
UNIT
      cat > /etc/systemd/system/atoll-perf.service <<UNIT
[Unit]
Description=Régler la performance du processeur à la demande d'Atoll

[Service]
Type=oneshot
ExecStart=$(command -v python3) $DIR/atoll-perf.py
UNIT
      cat > /etc/systemd/system/atoll-perf-boot.service <<UNIT
[Unit]
Description=Rétablir le dernier réglage de performance choisi dans Atoll

[Service]
Type=oneshot
ExecStart=$(command -v python3) $DIR/atoll-perf.py boot

[Install]
WantedBy=multi-user.target
UNIT
      systemctl daemon-reload && systemctl enable --now atoll-perf.path atoll-perf-boot.service >/dev/null 2>&1         || warn "Le service atoll-perf n'a pas démarré : le mode silencieux restera indisponible dans le Moniteur."
    fi
    # Disques (app Stockage) : Atoll dépose seulement « scan », « mount NOM », « unmount NOM » ou « snapshot JEU » dans /run/atoll/storage ;
    # ce service (root) lance $DIR/atoll-storage.py, qui revérifie le nom contre lsblk / zfs list (disques USB seulement, montés sous
    # /media/atoll en nosuid,nodev,noexec ; instantanés ZFS sans jamais rien supprimer) et écrit l'état dans /run/atoll/storage.json.
    if [ -f "$DIR/atoll-storage.py" ] && command -v python3 >/dev/null; then
      cat > /etc/systemd/system/atoll-storage.path <<'UNIT'
[Unit]
Description=Demande venant d'Atoll pour les disques

[Path]
PathExists=/run/atoll/storage

[Install]
WantedBy=multi-user.target
UNIT
      cat > /etc/systemd/system/atoll-storage.service <<UNIT
[Unit]
Description=Disques USB, RAID et ZFS à la demande d'Atoll

[Service]
Type=oneshot
Environment=ATOLL_UID=$APP_UID
ExecStart=$(command -v python3) $DIR/atoll-storage.py
UNIT
      systemctl daemon-reload && systemctl enable --now atoll-storage.path >/dev/null 2>&1         || warn "Le service atoll-storage n'a pas démarré : l'app Stockage ne pourra pas monter de disque USB."
    fi
    # Exposer une app sur Internet : Atoll dépose seulement « scan », « on PORT CIBLE » ou « off PORT » dans /run/atoll/expose ; ce service (root)
    # lance $DIR/atoll-expose.py, qui n'accepte que les ports publics 8443 et 10000, vérifie que CIBLE est un port d'app du Centre d'apps
    # (docker ps) puis appelle « tailscale funnel ». État dans /run/atoll/expose.json.
    if [ -f "$DIR/atoll-expose.py" ] && command -v python3 >/dev/null && command -v tailscale >/dev/null; then
      cat > /etc/systemd/system/atoll-expose.path <<'UNIT'
[Unit]
Description=Demande de publication sur Internet venant d'Atoll

[Path]
PathExists=/run/atoll/expose

[Install]
WantedBy=multi-user.target
UNIT
      cat > /etc/systemd/system/atoll-expose.service <<UNIT
[Unit]
Description=Publier une app sur Internet (Tailscale Funnel) à la demande d'Atoll

[Service]
Type=oneshot
ExecStart=$(command -v python3) $DIR/atoll-expose.py
UNIT
      systemctl daemon-reload && systemctl enable --now atoll-expose.path >/dev/null 2>&1         || warn "Le service atoll-expose n'a pas démarré : « Exposer sur Internet » restera indisponible."
    fi
    # Limiter la charge de la batterie : Atoll dépose seulement « limit NOM POURCENT » dans /run/atoll/battery ; ce service (root) lance
    # $DIR/atoll-battery.py, qui revérifie le nom et borne le pourcentage (50-100) avant d'écrire le seuil du noyau. Il le réapplique aussi au démarrage.
    if [ -f "$DIR/atoll-battery.py" ] && command -v python3 >/dev/null; then
      cat > /etc/systemd/system/atoll-battery.path <<'UNIT'
[Unit]
Description=Demande de limite de charge de la batterie venant d'Atoll

[Path]
PathExists=/run/atoll/battery

[Install]
WantedBy=multi-user.target
UNIT
      cat > /etc/systemd/system/atoll-battery.service <<UNIT
[Unit]
Description=Limite de charge de la batterie à la demande d'Atoll

[Service]
Type=oneshot
ExecStart=$(command -v python3) $DIR/atoll-battery.py

[Install]
WantedBy=multi-user.target
UNIT
      systemctl daemon-reload && systemctl enable --now atoll-battery.path >/dev/null 2>&1 && systemctl enable atoll-battery.service >/dev/null 2>&1         || warn "Le service atoll-battery n'a pas démarré : la limite de charge de la batterie restera indisponible."
    fi
    # Wi-Fi allumé / éteint : Atoll dépose seulement « on » ou « off » dans /run/atoll/wifi ; ce service (root) lance $DIR/atoll-wifi.py,
    # qui bloque ou débloque la radio (rfkill) et refuse d'éteindre sans connexion filaire.
    if [ -f "$DIR/atoll-wifi.py" ] && command -v python3 >/dev/null; then
      cat > /etc/systemd/system/atoll-wifi.path <<'UNIT'
[Unit]
Description=Demande Wi-Fi allumé ou éteint venant d'Atoll

[Path]
PathExists=/run/atoll/wifi

[Install]
WantedBy=multi-user.target
UNIT
      cat > /etc/systemd/system/atoll-wifi.service <<UNIT
[Unit]
Description=Wi-Fi allumé ou éteint à la demande d'Atoll

[Service]
Type=oneshot
ExecStart=$(command -v python3) $DIR/atoll-wifi.py
UNIT
      systemctl daemon-reload && systemctl enable --now atoll-wifi.path >/dev/null 2>&1         || warn "Le service atoll-wifi n'a pas démarré : l'interrupteur Wi-Fi restera indisponible."
    fi
    # Réseau (ports en écoute, appareils, Wake-on-LAN, test de débit, pare-feu ufw) : Atoll dépose une ligne dans /run/atoll/net ; ce service (root)
    # lance $DIR/atoll-net.py, qui revérifie chaque argument. speedtest-cli et ufw ne sont pas installés d'office : le panneau le dit.
    if [ -f "$DIR/atoll-net.py" ] && command -v python3 >/dev/null; then
      cat > /etc/systemd/system/atoll-net.path <<'UNIT'
[Unit]
Description=Demande réseau venant d'Atoll

[Path]
PathExists=/run/atoll/net

[Install]
WantedBy=multi-user.target
UNIT
      cat > /etc/systemd/system/atoll-net.service <<UNIT
[Unit]
Description=Réseau : scan, réveil, débit et pare-feu à la demande d'Atoll

[Service]
Type=oneshot
ExecStart=$(command -v python3) $DIR/atoll-net.py
UNIT
      systemctl daemon-reload && systemctl enable --now atoll-net.path >/dev/null 2>&1         || warn "Le service atoll-net n'a pas démarré : le panneau Réseau local restera indisponible."
    fi
    # Copie chiffrée hors site (restic) : les identifiants du dépôt restent sur le serveur (« sudo atoll offsite » écrit /etc/atoll/offsite.json, root).
    # Atoll dépose seulement « run » dans /run/atoll/offsite ; un minuteur lance la copie chaque nuit. Sans configuration, ces services ne font rien.
    if [ -f "$DIR/atoll-offsite.py" ] && command -v python3 >/dev/null; then
      cat > /etc/systemd/system/atoll-offsite.path <<'UNIT'
[Unit]
Description=Demande de copie hors site venant d'Atoll

[Path]
PathExists=/run/atoll/offsite
PathExists=/run/atoll/offsite-config

[Install]
WantedBy=multi-user.target
UNIT
      cat > /etc/systemd/system/atoll-offsite.service <<UNIT
[Unit]
Description=Copie hors site à la demande d'Atoll (état au démarrage)

[Service]
Type=oneshot
Nice=10
IOSchedulingClass=idle
ExecStart=$(command -v python3) $DIR/atoll-offsite.py

[Install]
WantedBy=multi-user.target
UNIT
      cat > /etc/systemd/system/atoll-offsite-run.service <<UNIT
[Unit]
Description=Copie hors site de la nuit

[Service]
Type=oneshot
Nice=10
IOSchedulingClass=idle
ExecStart=$(command -v python3) $DIR/atoll-offsite.py run
UNIT
      cat > /etc/systemd/system/atoll-offsite-run.timer <<'UNIT'
[Unit]
Description=Copie hors site chaque nuit

[Timer]
OnCalendar=*-*-* 03:30:00
RandomizedDelaySec=15m
Persistent=true

[Install]
WantedBy=timers.target
UNIT
      systemctl daemon-reload && systemctl enable --now atoll-offsite.path atoll-offsite-run.timer >/dev/null 2>&1 && systemctl enable atoll-offsite.service >/dev/null 2>&1         || warn "Les services de copie hors site n'ont pas démarré : « sudo atoll offsite » ne fonctionnera pas."
    fi
    # Conversations Claude Code depuis l'app : Atoll ne lance rien lui-même. Ce service (sous TON utilisateur, jamais root) écoute sur
    # /run/atoll/claude.sock (visible d'Atoll en /ctl, lisible par toi seul) et ne comprend que quelques ordres JSON fixes : lancer ou
    # reprendre « claude -p » dans un dossier existant (permissions toujours demandées), lui envoyer un message, l'interrompre.
    if [ -f "$DIR/claude-runner.py" ] && command -v python3 >/dev/null; then
      cat > /etc/systemd/system/atoll-claude.service <<UNIT
[Unit]
Description=Lanceur de Claude Code pour Atoll
After=network.target

[Service]
User=$RUN_USER
ExecStart=$(command -v python3) $DIR/claude-runner.py
Restart=on-failure

[Install]
WantedBy=multi-user.target
UNIT
      systemctl daemon-reload && systemctl enable --now atoll-claude.service >/dev/null 2>&1 \
        || warn "Le service atoll-claude n'a pas démarré : les conversations Claude Code depuis l'app resteront indisponibles (journalctl -u atoll-claude)."
      su - "$RUN_USER" -c 'command -v claude || test -x "$HOME/.local/bin/claude"' >/dev/null 2>&1 \
        || warn "Claude Code n'est pas installé pour $RUN_USER : installe-le (https://claude.com/claude-code) pour discuter avec lui depuis l'app."
    fi
    # Services de l'hôte (démarrer / arrêter depuis l'app Services, ex. un éditeur Unity ou un serveur de jeu). Même principe : un service
    # sous TON utilisateur, socket /run/atoll/services.sock, trois ordres fixes (liste, démarrer/arrêter/redémarrer) et SEULEMENT les services
    # de tes unités systemd « --user » écrites dans ~/.config/atoll/host-services (une par ligne). Atoll ne peut pas allonger cette liste.
    if [ -f "$DIR/host-services.py" ] && command -v python3 >/dev/null; then
      HS_FILE="$(getent passwd "$RUN_USER" | cut -d: -f6)/.config/atoll/host-services"
      if [ ! -f "$HS_FILE" ]; then
        install -d -o "$RUN_USER" "$(dirname "$HS_FILE")"
        printf '# Services (unités « systemctl --user ») que l'\''app Services peut démarrer et arrêter, un nom par ligne.\n# Exemple : unity-editor\n' > "$HS_FILE"
        chown "$RUN_USER" "$HS_FILE"
      fi
      loginctl enable-linger "$RUN_USER" >/dev/null 2>&1 || true   # le bus « --user » doit exister même sans session ouverte
      cat > /etc/systemd/system/atoll-services.service <<UNIT
[Unit]
Description=Services de l'hôte pour Atoll
After=network.target

[Service]
User=$RUN_USER
ExecStart=$(command -v python3) $DIR/host-services.py
Restart=on-failure

[Install]
WantedBy=multi-user.target
UNIT
      systemctl daemon-reload && systemctl enable --now atoll-services.service >/dev/null 2>&1 \
        || warn "Le service atoll-services n'a pas démarré : la section « Serveur » de l'app Services restera vide (journalctl -u atoll-services)."
    fi
    # Santé des disques (SMART) : le conteneur ne touche à aucun disque. Ce service (root) relève chaque disque avec smartctl toutes les
    # 10 minutes et dépose le résultat en lecture seule dans /run/atoll/smart ; Atoll le lit (Moniteur, alertes ntfy).
    command -v smartctl >/dev/null || apt-get install -y smartmontools >/dev/null 2>&1 \
      || warn "smartmontools n'a pas pu être installé : la santé des disques restera vide (apt install smartmontools)."
    cat > /usr/local/sbin/atoll-smart <<'SMART'
#!/bin/sh
d=/run/atoll/smart
mkdir -p "$d" && chmod 755 "$d"
find "$d" -name '*.json' -mmin +30 -delete
smartctl --scan | while read -r dev rest; do
  n="$(basename "$dev")"
  smartctl --json -H -A -i "$dev" > "$d/$n.tmp" 2>/dev/null   # le code de sortie signale un disque en défaut, pas une erreur : on garde le JSON
  chmod 644 "$d/$n.tmp" && mv "$d/$n.tmp" "$d/$n.json"
done
SMART
    chmod 755 /usr/local/sbin/atoll-smart
    cat > /etc/systemd/system/atoll-smart.service <<'UNIT'
[Unit]
Description=Relevé SMART des disques pour Atoll

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/atoll-smart
UNIT
    cat > /etc/systemd/system/atoll-smart.timer <<'UNIT'
[Unit]
Description=Relevé SMART des disques toutes les 10 minutes

[Timer]
OnBootSec=1min
OnUnitActiveSec=10min

[Install]
WantedBy=timers.target
UNIT
    systemctl daemon-reload && systemctl enable --now atoll-smart.timer >/dev/null 2>&1 \
      || warn "Le service atoll-smart n'a pas démarré : la santé des disques restera vide dans le Moniteur."
  fi
fi
CLAUDE_DIR="$RUN_HOME/.claude"
run mkdir -p "$CLAUDE_DIR"; run chown "$RUN_USER" "$CLAUDE_DIR"
[ "$UNITS_ONLY" = 1 ] && { say "Services de l'hôte à jour."; exit 0; }

# ---------- GPU ----------
# Installe nvidia-container-toolkit (dépôt apt Nvidia) et l'active dans Docker, pour que les conteneurs voient le GPU.
ensure_nvidia_runtime() {
  docker info 2>/dev/null | grep -qi nvidia && return 0
  command -v apt-get >/dev/null || return 1
  if ! command -v nvidia-ctk >/dev/null; then
    curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | gpg --dearmor --yes -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg || return 1
    curl -fsSL https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list       | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#'       > /etc/apt/sources.list.d/nvidia-container-toolkit.list || return 1
    apt-get update -qq && apt-get install -y -qq nvidia-container-toolkit || return 1
  fi
  nvidia-ctk runtime configure --runtime=docker >/dev/null && systemctl restart docker && docker info 2>/dev/null | grep -qi nvidia
}
COMPOSE_FILES="docker-compose.yml"
[ "$BUILD" = 0 ] || COMPOSE_FILES="$COMPOSE_FILES:docker-compose.build.yml"
case "$GPU" in
  yes) COMPOSE_FILES="$COMPOSE_FILES:docker-compose.gpu.yml" ;;
  auto) if [ "$DRY" = 0 ] && command -v nvidia-smi >/dev/null && { docker info 2>/dev/null | grep -qi nvidia || { say "GPU Nvidia sans nvidia-container-toolkit : installation…"; ensure_nvidia_runtime || { warn "Toolkit non installé : relance « atoll reconfigure --gpu » plus tard."; false; }; }; }; then
          COMPOSE_FILES="$COMPOSE_FILES:docker-compose.gpu.yml"; say "GPU Nvidia détecté : le moniteur affichera ses mesures."
        fi ;;
esac

# ---------- Tailscale serve (HTTPS) ----------
BIND_IP="$TS_IP"; ATOLL_URL="http://$TS_IP:8080"; PORT=8080
if [ "$TS_SERVE" = 1 ] && [ "$DRY" = 0 ]; then
  # `timeout` : si le HTTPS n'est pas activé sur le tailnet, « tailscale serve » attend en silence qu'on l'active dans la console et bloquerait l'installation.
  if timeout 20 tailscale serve --bg --https=443 "http://127.0.0.1:$PORT" >/dev/null 2>&1 </dev/null && [ -n "$TS_DNS" ]; then
    BIND_IP="127.0.0.1"; ATOLL_URL="https://$TS_DNS"
  else
    warn "HTTPS Tailscale indisponible (à activer dans la console Tailscale : DNS → HTTPS Certificates). Atoll écoutera en http sur $TS_IP."
  fi
elif [ "$DRY" = 1 ] && [ "$TS_SERVE" = 1 ]; then
  BIND_IP="127.0.0.1"; ATOLL_URL="https://$TS_DNS"
fi

# ---------- .env (les valeurs existantes sont conservées) ----------
HOOK_TOKEN="$(envget HOOK_TOKEN)"; HOOK_TOKEN="${HOOK_TOKEN:-$(rand_hex 24)}"
SETUP_CODE="$(envget SETUP_CODE)"; SETUP_CODE="${SETUP_CODE:-$(rand_code)}"
TZ_NAME="$(envget TZ)"; TZ_NAME="${TZ_NAME:-$(timedatectl show -p Timezone --value 2>/dev/null || cat /etc/timezone 2>/dev/null || echo UTC)}"
MODE="ro"; [ "$DISK_WRITE" = 1 ] && MODE="rw"; [ "$DISK_WRITE" = 0 ] && [ -n "$(envget HOST_MOUNT_MODE)" ] && MODE="$(envget HOST_MOUNT_MODE)"

ENV_TEXT="$(cat <<ENVEOF
# Généré par install.sh — modifiable avec « atoll reconfigure » ; les secrets sont conservés à la réinstallation.
COMPOSE_FILE=$COMPOSE_FILES
APP_UID=$APP_UID
TZ=$TZ_NAME
BIND_IP=$BIND_IP
ATOLL_PORT=$PORT
ATOLL_URL=$ATOLL_URL
TAILSCALE_IP=$TS_IP
SHARE_DIR=$SHARE
SHARE_HOST_PATH=$SHARE
STORE_DATA_ROOT=$SHARE/apps
CLAUDE_DIR=$CLAUDE_DIR
HOST_MOUNT_MODE=$MODE
HOOK_TOKEN=$HOOK_TOKEN
SETUP_CODE=$SETUP_CODE
ATOLL_DIR=$DIR
ATOLL_IMAGE=$IMAGE
ENVEOF
)"

if [ "$DRY" = 1 ]; then
  say "Configuration qui serait écrite dans $ENV_FILE :"
  echo "$ENV_TEXT" | sed 's/^\(HOOK_TOKEN\|SETUP_CODE\)=.*/\1=(généré)/'
  exit 0
fi
umask 077
printf '%s\n' "$ENV_TEXT" > "$ENV_FILE"
chmod 600 "$ENV_FILE"

# ---------- commande « atoll » ----------
# La commande connaît le dossier d'Atoll (et ne dépend de rien d'autre).
SCRIPT_ATOLL="$DIR/atoll"; [ -f "$SCRIPT_ATOLL" ] || SCRIPT_ATOLL="$DIR/scripts/atoll"
sed "s|^DIR=.*|DIR=\"\${ATOLL_DIR:-$DIR}\"|" "$SCRIPT_ATOLL" > /usr/local/bin/atoll
chmod 755 /usr/local/bin/atoll

# ---------- démarrage ----------
if [ "$BUILD" = 1 ]; then
  say "Construction et démarrage d'Atoll (la première fois, quelques minutes)…"
  (cd "$DIR" && docker compose up -d --build)
else
  say "Démarrage d'Atoll…"
  (cd "$DIR" && docker compose pull && docker compose up -d)
fi

say "Attente du démarrage…"
ok=0
for _ in $(seq 1 90); do
  if curl -fsS -m 3 "http://$BIND_IP:$PORT/api/health" >/dev/null 2>&1; then ok=1; break; fi
  sleep 2
done
[ "$ok" = 1 ] || { warn "Atoll ne répond pas encore. Regarde : atoll logs"; }

ME="$(curl -fsS -m 3 "http://$BIND_IP:$PORT/api/auth/me" 2>/dev/null || true)"
echo
printf '\033[1;32m✔ Atoll est installé.\033[0m\n\n'
printf '  Adresse             %s   (depuis un appareil de ton réseau Tailscale)\n' "$ATOLL_URL"
case "$ME" in
  *'"setup":true'*) printf '  Code d'"'"'installation  \033[1m%s\033[0m   (à saisir à la première connexion)\n' "$SETUP_CODE" ;;
  *'"setup":false'*) printf '  Compte administrateur déjà créé : connecte-toi avec tes identifiants.\n' ;;
esac
echo
echo "  Ensuite : crée ton compte dans le navigateur, tout se règle dans l'app (Réglages)."
echo "  Sur le serveur : « atoll status », « atoll update », « atoll logs », « atoll reconfigure »."
[ "$MODE" = rw ] && echo "  Le disque est monté en lecture-écriture : l'écriture reste coupée tant que tu ne l'autorises pas dans Réglages."
exit 0
