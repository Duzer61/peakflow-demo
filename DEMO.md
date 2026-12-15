# Локальная демонстрация ПикДневника

В локальном запуске Vite направляет запросы браузера к FastAPI. PostgreSQL,
Redis и Mailpit запускаются через Docker Compose.

## Запуск на своём компьютере

Проверенный вариант для Linux. Нужны Git, Bash, Python 3 с venv (или uv), Node
с npm, Docker Compose и доступ к реестрам зависимостей. `scripts/bootstrap`
готовит закреплённые версии инструментов и устанавливает зависимости.
Для тестов PDF установите `pdftotext` из Poppler.

Выполните команды из корня клона.

```bash
scripts/bootstrap
scripts/local-services up -d --wait
source scripts/common
PEAKFLOW_RUNTIME=development "$uv_bin" run --project backend --frozen \
  alembic -c backend/alembic.ini upgrade head
```

Запустите каждый процесс в отдельном терминале из того же каталога.

```bash
scripts/dev-api
scripts/dev-web
scripts/dev-mail worker
scripts/dev-mail maintenance
scripts/dev-reports worker
scripts/dev-reports maintenance
```

Откройте [дневник](http://127.0.0.1:5173/) или
[пример без регистрации](http://127.0.0.1:5173/ru/#example).
Для личного дневника зарегистрируйте вымышленный адрес, например
`demo@example.invalid`. Возьмите код регистрации в [Mailpit](http://127.0.0.1:58025/).
Можно добавить вымышленные замеры 420 и 450 л/мин и скачать PDF. Используйте
только синтетические данные. Почта остаётся в локальном Mailpit.

Сервисы используют порты loopback 55431/55432 (PostgreSQL), 56379 (Redis),
51025/51026 и 58025/58026 (Mailpit). Интерфейс и API занимают 5173 и 8000.
Перед запуском эти порты должны быть свободны. Для остановки завершите процессы
в терминалах и выполните `scripts/local-services down`. Том с демонстрационным
дневником сохраняется. Проверочные тесты используют отдельную временную БД.

## Проверки

`scripts/check unit` запускает проверки Python, TypeScript и синтетические тесты
без сервисов. `scripts/check` добавляет PostgreSQL, Mailpit и браузерные тесты
Chromium. Для полной проверки остановите процессы UI и API, чтобы освободить
порты для Playwright. `scripts/build` собирает и проверяет локальные образы API и
веб-клиента.

## Авторы и уведомления

ПикДневник (Peakflow) - проект Duzer61. Снимок подготовлен для демонстрации.
Лицензии и уведомления сторонних ресурсов находятся рядом с
[данными SecLists](backend/src/peakflow/auth/common-password-blocklist.LICENSE),
[шрифтом DejaVu](backend/src/peakflow/reports/fonts/DejaVu-LICENSE.txt)
и [шрифтом Noto](backend/src/peakflow/reports/fonts/Noto-LICENSE.txt).
