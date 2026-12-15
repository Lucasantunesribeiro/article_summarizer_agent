#!/usr/bin/env bash
set -o errexit

export NLTK_DATA="${NLTK_DATA:-$PWD/.nltk_data}"
# Porta, threads, timeout e log de acesso vêm de gunicorn.conf.py.
# 1 processo: cabe nos 512 MB do plano free e deixa o rate limit em memória
# exato mesmo sem Redis.
exec gunicorn --config gunicorn.conf.py --workers 1 app:app
