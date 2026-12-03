# --- Front (Svelte) ---
FROM node:22-alpine AS front
WORKDIR /front
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# --- Backend + front servi par FastAPI ---
FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 STATIC_DIR=/srv/static
COPY backend/requirements.txt ./
# tmux : terminal ; tzdata : fuseau horaire choisi dans l'interface (horaires des sauvegardes).
RUN pip install --no-cache-dir -r requirements.txt \
 && apt-get update && apt-get install -y --no-install-recommends tmux tzdata \
 && rm -rf /var/lib/apt/lists/*
COPY backend/app ./app
COPY --from=front /front/dist ./static
# Même UID que l'utilisateur de l'hôte : il faut pouvoir se connecter à son socket tmux (dossier en 0700).
ARG APP_UID=1000
RUN mkdir /data && chown ${APP_UID} /data
VOLUME /data
USER ${APP_UID}
EXPOSE 8000
# Un seul worker : l'instantané Docker est partagé en mémoire.
CMD ["uvicorn", "app.main:get_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
