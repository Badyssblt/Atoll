# --- Front (Svelte) : construit une seule fois, sur la plate-forme de la machine de build (le résultat est indépendant de l'architecture) ---
FROM --platform=$BUILDPLATFORM node:22-alpine AS front
WORKDIR /front
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# --- tmux : un client et un serveur tmux de versions différentes ne se parlent pas (« server exited unexpectedly »).
# Compilé ici à la même version que celle de l'hôte (tmux -V) ; sur la même base que l'image finale. Autre version : --build-arg TMUX_VERSION=...
FROM python:3.12-slim AS tmux
ARG TMUX_VERSION=3.6
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl build-essential bison pkg-config libevent-dev libncurses-dev \
 && curl -fsSL "https://github.com/tmux/tmux/releases/download/${TMUX_VERSION}/tmux-${TMUX_VERSION}.tar.gz" | tar xz -C /tmp \
 && cd "/tmp/tmux-${TMUX_VERSION}" && ./configure && make -j"$(nproc)" && make install DESTDIR=/out

# --- Backend + front servi par FastAPI ---
FROM python:3.12-slim
WORKDIR /srv
ARG ATOLL_VERSION=dev
ENV PYTHONUNBUFFERED=1 STATIC_DIR=/srv/static ATOLL_VERSION=$ATOLL_VERSION
COPY backend/requirements.txt ./
# tmux : terminal ; tzdata : fuseau horaire choisi dans l'interface (horaires des sauvegardes).
RUN pip install --no-cache-dir -r requirements.txt \
 && apt-get update && apt-get install -y --no-install-recommends tmux libncursesw6 tzdata \
 && rm -rf /var/lib/apt/lists/*
# Le tmux compilé plus haut passe avant celui d'apt (/usr/local/bin) ; le « tmux -V » fait échouer la construction s'il ne démarre pas.
COPY --from=tmux /out/usr/local/bin/tmux /usr/local/bin/tmux
RUN tmux -V
COPY backend/app ./app
COPY --from=front /front/dist ./static

# Fichiers d'installation embarqués : un serveur n'a besoin que de l'image (voir install.sh).
# IMAGE_REF (donné par le workflow) devient l'image proposée par défaut par install.sh de cette version.
ARG IMAGE_REF=ghcr.io/badyssblt/atoll:latest
COPY install.sh docker-compose.yml docker-compose.gpu.yml docker-compose.build.yml /dist/
COPY scripts/atoll /dist/atoll
COPY scripts/claude-runner.py scripts/host-services.py scripts/atoll-apt.py scripts/atoll-perf.py scripts/atoll-storage.py scripts/atoll-expose.py scripts/atoll-battery.py scripts/atoll-offsite.py scripts/atoll-wifi.py scripts/atoll-net.py scripts/hostops.py scripts/hosttasks.py scripts/hostunity.py /dist/
COPY hook/ /dist/hook/
RUN sed -i "s|^IMAGE_DEFAULT=.*|IMAGE_DEFAULT=\"${IMAGE_REF}\"|" /dist/install.sh && chmod 755 /dist/install.sh /dist/atoll

COPY scripts/entrypoint.sh /entrypoint.sh
RUN mkdir /data && chmod 755 /entrypoint.sh
VOLUME /data
EXPOSE 8000
# Démarre en root pour préparer /data, puis passe à l'UID de l'hôte (APP_UID).
ENTRYPOINT ["/entrypoint.sh"]
# Un seul worker : l'instantané Docker est partagé en mémoire.
CMD ["uvicorn", "app.main:get_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
