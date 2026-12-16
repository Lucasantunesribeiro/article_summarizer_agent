"""Configuração do gunicorn, usada pelo Render (render-start.sh) e pela imagem Docker.

Fica num lugar só para o log de acesso ser igual nos dois ambientes.
"""

from __future__ import annotations

import os

bind = f"0.0.0.0:{os.getenv('PORT', '8080')}"

# Processos. Com mais de 1, o rate limit em memória conta por processo:
# defina REDIS_URL para um limite único (ver modules/rate_limiter.py).
workers = int(os.getenv("WEB_CONCURRENCY", "1"))
threads = 4
timeout = 120

accesslog = "-"
errorlog = "-"

# Log de acesso sem IP, navegador, referer nem query string (ver
# /privacidade): hora, método, rota, status, bytes, duração e o id do
# pedido. O id é o mesmo do cabeçalho X-Request-ID da resposta e do campo
# request_id dos logs da aplicação, então um erro relatado por alguém
# pode ser achado pelo id que aparece no navegador.
access_log_format = '%(t)s "%(m)s %(U)s" %(s)s %(b)s %(M)sms req=%({x-request-id}o)s'
