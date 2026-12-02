# ЛР9 — Балансування навантаження (nginx + docker compose + LocalStack)

```
                    ┌──────────── docker compose (мережа lab9_default) ────────────┐
 клієнт ──:8088──▶  │  nginx (round-robin, max_fails=1, fail_timeout=10s,           │
                    │         proxy_next_upstream, resolve)                         │
                    │     ├──▶ app1:8000 ─┐                                         │
                    │     ├──▶ app2:8000 ─┼──▶ LocalStack (DynamoDB, таблиця         │
                    │     └──▶ app3:8000 ─┘     Restaurants) — спільні дані          │
 клієнт ──:8001──▶  │  app1 напряму (для порівняння без балансування)               │
                    └───────────────────────────────────────────────────────────────┘
```

* `app/` — застосунок з ЛР8 у контейнері (Flask + gunicorn). Кожен екземпляр повертає `INSTANCE_ID`
  (у тілі й заголовку `X-Instance`); `/health` — 200, якщо екземпляр працює і бачить DynamoDB, інакше 503.
* `nginx/nginx.conf` — балансувальник: round-robin, пасивна перевірка (екземпляр без відповіді
  виключається на 10 с), повтор запиту на іншому екземплярі, перерезолв імен контейнерів.
* `docker-compose.yml` — LocalStack, app1–app3 (по 0.5 CPU, healthcheck на `/health`), nginx на :8088.
* `requests.ps1` — серія запитів і підрахунок розподілу між екземплярами.

Запуск: `$env:LOCALSTACK_AUTH_TOKEN="..."; docker compose -f lab9/docker-compose.yml up -d --build`
