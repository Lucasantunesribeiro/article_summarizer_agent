#!/usr/bin/env bash
# Render build script — installs Python dependencies, runs migrations, builds frontend.
set -o errexit

pip install -r requirements.txt
python -m alembic upgrade head
mkdir -p .nltk_data
export NLTK_DATA="$PWD/.nltk_data"
python -m nltk.downloader -d "$NLTK_DATA" punkt punkt_tab stopwords wordnet

# Build React SPA — required; deploy fails if this step fails
cd frontend && npm ci && npm run build && cd ..
