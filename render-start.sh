#!/usr/bin/env bash
set -o errexit

export NLTK_DATA="${NLTK_DATA:-$PWD/.nltk_data}"
exec gunicorn --bind 0.0.0.0:"$PORT" --workers 1 --threads 4 --timeout 120 app:app
