"""Rate limit por IP: Redis quando REDIS_URL existe, memória do processo senão.

Onde o contador vive importa quando o gunicorn tem mais de um processo
(WEB_CONCURRENCY > 1, como na imagem Docker):

- Redis (Upstash grátis, por exemplo): um contador só para todos os
  processos e instâncias. O limite configurado é o limite real.
- Memória: cada processo conta sozinho e o balanceamento entre eles é
  livre, então um IP pode fazer até N x RATE_LIMIT_MAX pedidos na janela,
  sendo N o número de processos. Com 1 processo (Render free, ver
  render-start.sh) a conta é exata.

Se o Redis cair depois de o app subir, o pedido é contado na memória do
processo em vez de passar livre, e o Redis volta a ser usado assim que
responder de novo.
"""

from __future__ import annotations

import logging
import os
import time
from abc import ABC, abstractmethod
from collections import defaultdict
from threading import Lock

logger = logging.getLogger(__name__)


class RateLimiter(ABC):
    @abstractmethod
    def is_allowed(self, ip: str) -> bool: ...


class RedisRateLimiter(RateLimiter):
    def __init__(self, redis_url: str, max_requests: int, window_seconds: int) -> None:
        import redis as redis_lib

        # Timeout curto: um Redis lento não pode segurar o pedido da pessoa.
        self._r = redis_lib.from_url(redis_url, socket_connect_timeout=2, socket_timeout=2)
        self._max = max_requests
        self._window = window_seconds
        self._fallback = InMemoryRateLimiter(max_requests, window_seconds)
        self._degraded = False

    def is_allowed(self, ip: str) -> bool:
        try:
            key = f"ratelimit:{ip}:{int(time.time()) // self._window}"
            pipe = self._r.pipeline()
            pipe.incr(key)
            pipe.expire(key, self._window)
            count, _ = pipe.execute()
        except Exception as exc:
            # Só o tipo do erro: a mensagem pode trazer o endereço do Redis.
            if not self._degraded:
                logger.warning(
                    "Redis rate-limit error (%s): counting in this process's memory.",
                    type(exc).__name__,
                )
                self._degraded = True
            return self._fallback.is_allowed(ip)
        if self._degraded:
            logger.info("Redis rate limiter is back.")
            self._degraded = False
        return count <= self._max


class InMemoryRateLimiter(RateLimiter):
    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self._max = max_requests
        self._window = window_seconds
        self._windows: dict[str, list] = defaultdict(list)
        self._lock = Lock()
        self._last_sweep = time.time()

    def _sweep(self, now: float) -> None:
        """Apaga os IPs sem pedido na janela atual.

        Sem isso, cada IP que já passou ficava no dicionário até o processo
        reiniciar: memória crescendo sem limite e IP guardado por mais tempo
        do que o rate limit precisa. Com a varredura a cada janela, um IP
        some em no máximo duas janelas depois do último pedido.
        """
        stale = [ip for ip, ts in self._windows.items() if not ts or now - ts[-1] >= self._window]
        for ip in stale:
            del self._windows[ip]
        self._last_sweep = now

    def is_allowed(self, ip: str) -> bool:
        now = time.time()
        with self._lock:
            if now - self._last_sweep >= self._window:
                self._sweep(now)
            ts = self._windows[ip]
            self._windows[ip] = [t for t in ts if now - t < self._window]
            if len(self._windows[ip]) >= self._max:
                return False
            self._windows[ip].append(now)
            return True


def create_rate_limiter(max_requests: int, window_seconds: int) -> RateLimiter:
    redis_url = os.getenv("REDIS_URL", "")
    if redis_url:
        try:
            limiter = RedisRateLimiter(redis_url, max_requests, window_seconds)
            limiter._r.ping()
            logger.info("Rate limiter: Redis")
            return limiter
        except Exception as exc:
            logger.warning(
                "Redis unavailable for rate limiter (%s): using per-process memory.",
                type(exc).__name__,
            )
    logger.info("Rate limiter: in-memory")
    return InMemoryRateLimiter(max_requests, window_seconds)
