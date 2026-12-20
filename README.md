# Подключение продавцов маркетплейса

[![CI/CD](https://github.com/glebtyryshkin/dsa-rgz-27-final/actions/workflows/pipeline.yml/badge.svg?branch=main)](https://github.com/glebtyryshkin/dsa-rgz-27-final/actions/workflows/pipeline.yml)

РГЗ, вариант 27. Продавец подаёт заявку. Модератор может вернуть её на доработку, отклонить или передать на проверку. Для одобрения нужны два положительных ответа: от службы безопасности и финансового отдела.

## Запуск

Нужны Docker Compose, Python 3 и свободный порт 8000. При первом запуске создайте файл `.env` с паролем для PostgreSQL:

```sh
(umask 077; set -C; python3 -c 'import secrets; print("POSTGRES_PASSWORD="+secrets.token_urlsafe(32))' > .env)
```

```sh
docker compose up -d --build
python3 scripts/smoke.py
```

Проверка ждёт ответа от [`/health`](http://127.0.0.1:8000/health), создаёт тестовую заявку (`201 draft`) и отправляет её на модерацию (`200 moderation`). Контейнер `migrate` готовит БД и завершается с кодом 0. Остановка: `docker compose down`. Данные и `.env` остаются для следующего запуска; при обновлении сначала остановите стенд той же командой, без `-v`.

В [Swagger](http://127.0.0.1:8000/docs) можно вызвать методы `/api/v1/seller-applications`. При изменении заявки укажите заголовки `X-Role` (например, `seller`) и `X-Actor` (например, `Ivan`). Это не авторизация: для доступа только с этого компьютера замените `8000:8000` на `127.0.0.1:8000:8000` в `compose.yaml`.

## Тесты

Нужны Python 3.12 и отдельная тестовая БД PostgreSQL 16. Задайте её параметры в окружении: `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m scripts.create_schema
ruff check .
pytest
```

При PR в `main` запускаются `lint`, `test` и `build`. После слияния в `main` проверки повторяются, затем `deploy` поднимает временный стенд и запускает smoke-тест. [Время работы CI до и после изменений](docs/benchmark.md).

## Схемы

- [Процесс подключения](docs/onboarding.png) и [модерация крупнее](docs/moderation-detail.png). Исходники: [BPMN](docs/onboarding.bpmn), [draw.io](docs/onboarding.drawio).
- [Состояния заявки](docs/states.png), [исходник draw.io](docs/states.drawio) и [таблица переходов](docs/transitions.md).
