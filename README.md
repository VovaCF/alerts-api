# Alerts API

API-сервіс моніторингу повітряних тривог в Україні з власною історією та аналітикою.
Курсова робота. Автор: Боряк В.В.

- API: https://api.volodymyr-boriak.politechlinux.webuniverseua.com
- Інтерфейс: https://volodymyr-boriak.politechlinux.webuniverseua.com
- Документація (Swagger): https://api.volodymyr-boriak.politechlinux.webuniverseua.com/docs

## Архітектура
Клієнт → Nginx (HTTPS, зворотний проксі) → FastAPI (127.0.0.1:8001, systemd) → PostgreSQL.
Фонова задача раз на хвилину опитує зовнішнє джерело (siren.pp.ua) і веде історію тривог у БД.
Якщо джерело недоступне, цикл пропускається, помилка видна в `/health`, API віддає останні дані.

## Автентифікація
Усі основні ендпоінти потребують заголовок `X-API-Key`. Без ключа або з неправильним ключем
повертається `401`. У БД зберігається лише SHA-256 хеш ключа. Ключ створюється командою
`python create_key.py <назва>` і показується один раз. Ліміт: 60 запитів на хвилину на ключ,
понад ліміт повертається `429` із заголовком `Retry-After`. Усі запити журналюються
в таблицю `request_log`.

## Службові ендпоінти (без ключа)
| Метод | Шлях | Опис |
|---|---|---|
| GET | /health | стан сервісу та останньої синхронізації збирача |
| GET | /version | версія застосунку та git-хеш коміту |
| GET | /docs, /openapi.json | карта ендпоінтів (Swagger / OpenAPI) |

## Основні ендпоінти (з ключем)
| Метод | Шлях | Опис |
|---|---|---|
| GET | /alerts/active | активні тривоги |
| GET | /regions | список областей |
| GET | /regions/{id}/status | стан області |
| GET | /regions/{id}/history?from=&to=&limit= | історія тривог |
| GET | /regions/{id}/stats?period=day\|week\|month | кількість і тривалість |
| GET | /stats/top?period=&limit= | області за сумарною тривалістю |
| GET | /stats/by-hour?period= | розподіл за годинами доби |
| POST | /subscriptions | підписка ключа на область |
| GET | /subscriptions | підписки ключа |
| PATCH | /subscriptions/{id} | увімкнути/вимкнути підписку |
| DELETE | /subscriptions/{id} | видалити підписку |
| GET | /subscriptions/feed?since= | події по підписаних областях |
| GET | /usage | статистика запитів ключа за годину |

## Запуск локально
    python -m venv .venv
    .venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    # створіть .env за зразком .env.example
    uvicorn app.main:app --reload
    python create_key.py my-key

## Змінні середовища
| Змінна | Опис |
|---|---|
| DATABASE_URL | рядок підключення до PostgreSQL (обов'язкова) |
| RATE_LIMIT | запитів на хвилину на ключ (за замовчуванням 60) |
| COLLECT_INTERVAL | період опитування джерела, с (60) |
| CORS_ORIGINS | дозволені origin фронтенду, через кому |

## Git-версія
`/version` визначає хеш коміту командою `git rev-parse --short HEAD` під час старту застосунку,
тому після `git pull` сервіс треба перезапускати.