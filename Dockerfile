# ── Estágio 1: compila o SPA React (Vite grava em ../static/dist) ──────────────
FROM node:22-alpine AS frontend

WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ── Estágio 2: aplicação Python ───────────────────────────────────────────────
FROM python:3.13-slim

# Install OS-level dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies first (better layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Download NLTK data required at runtime. Vai para uma pasta do sistema que o
# NLTK já procura; em /root/nltk_data o usuário appuser não conseguiria ler.
ENV NLTK_DATA=/usr/local/share/nltk_data
RUN python -m nltk.downloader -d "$NLTK_DATA" punkt punkt_tab stopwords wordnet

# Copy application code
COPY . .
COPY --from=frontend /build/static/dist ./static/dist

# Create non-root user for security
RUN useradd -m -u 1000 appuser && \
    mkdir -p outputs .cache && \
    chown -R appuser:appuser /app

USER appuser

EXPOSE 8080

# O gunicorn lê WEB_CONCURRENCY como número de processos quando --workers
# não é passado; o docker-compose de desenvolvimento usa 1.
ENV WEB_CONCURRENCY=2

# Use Gunicorn for production; PORT is set by Cloud Run automatically
# Log de acesso sem IP, navegador, referer nem query string: hora, método,
# rota, status, bytes e duração bastam para operar (ver /privacidade).
CMD ["gunicorn", \
     "--bind", "0.0.0.0:8080", \
     "--threads", "4", \
     "--timeout", "120", \
     "--access-logfile", "-", \
     "--access-logformat", "%(t)s \"%(m)s %(U)s\" %(s)s %(b)s %(M)sms", \
     "--error-logfile", "-", \
     "app:app"]
