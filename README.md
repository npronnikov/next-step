# Следующий шаг

Рабочий прототип и новая модульная архитектура развиваются рядом, чтобы не
ломать существующие сценарии во время миграции.

## Запуск текущего приложения

```bash
./restart-dev.sh
```

- текущий интерфейс: <http://127.0.0.1:8000/>
- новый React-интерфейс: <http://127.0.0.1:8000/v2/>
- OpenAPI: <http://127.0.0.1:8000/docs>

Перед первым открытием нового интерфейса:

```bash
pnpm install
pnpm build:web
```

## Нормализованная база

Для локальной проверки используется отдельный `data/next_step_v2.db`:

```bash
.venv/bin/alembic upgrade head
.venv/bin/python scripts/import_legacy_state.py
```

Исходный `data/app.db` импортёр не изменяет. Для PostgreSQL скопируйте
`.env.example`, задайте секреты и `DATABASE_URL`; локальный контейнер описан в
`compose.yaml`.

Архитектурные границы и правила миграции описаны в [ARCHITECTURE.md](ARCHITECTURE.md).
