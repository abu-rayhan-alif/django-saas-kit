# WebSockets (Django Channels)

Real-time notifications use Django Channels over Redis.

## Endpoints

| Environment | How WebSockets are served |
|-------------|---------------------------|
| Local (`runserver` / Channels) | ASGI via `config.asgi:application` — path `ws/notifications/` |
| Production Compose | Dedicated `ws` service: `uvicorn config.asgi:application --port 8001` |
| Nginx | Proxies `/ws/` → `ws:8001` with `Upgrade` / `Connection` headers; HTTP stays on Gunicorn `web:8000` |

## Auth

Connect with a JWT access token (see `JWTAuthMiddlewareStack` in `config/asgi.py`), typically as a query param or header depending on your client stack.

Example (query param clients):

```text
ws://tenant1.localhost/ws/notifications/?token=<access_jwt>
```

Unauthenticated sockets are closed with code `4001`.

## Ops notes

- Keep a single Redis `CHANNEL_LAYERS` backend shared by `web`, `ws`, and Celery.
- Do not expect WebSockets on the Gunicorn WSGI workers — use the `ws` service in production.
