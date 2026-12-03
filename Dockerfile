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
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY --from=front /front/dist ./static
RUN mkdir /data && chown 10001 /data
VOLUME /data
USER 10001
EXPOSE 8000
# Un seul worker : l'instantané Docker est partagé en mémoire.
CMD ["uvicorn", "app.main:get_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
