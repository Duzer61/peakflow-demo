# Схема PostgreSQL, ревизия 0001

Текущая голова этой ветки - `0012`.

Аддитивная `0008` добавляет singleton
`captcha_usage` с неотрицательным bigint-счётчиком успешных реальных проверок.
Накопление начинается с нуля при миграции, исторические проверки не восстанавливаются.
Дневник, аккаунты, права/квоты, сроки PDF/почты и операторское отключение не меняются.
Downgrade с удалением показаний не предусмотрен. Миграция не выполняется при
старте приложения; в задаче локальной реализации применялась только в тестовых
схемах. Development и существующий закрытый VPS автоматически не мигрировать.

Единственный источник начальной DDL — versions/0001.sql; Alembic 0001 исполняет
его без подстановки настроек/секретов. Изменения схемы после фиксации — только
новыми ревизиями, не изменением 0001. SQL содержит только простые statements;
если будущая миграция требует процедур, она использует отдельный корректный
механизм, а не этот разделитель по `;`. Метаданные ORM не являются второй
независимой схемой: будут отражать миграции при реализации репозиториев.

```bash
# Из корня, после bootstrap; только локальный профиль:
source scripts/common
"$uv_bin" run --project backend --frozen alembic -c backend/alembic.ini upgrade head --sql
PEAKFLOW_RUNTIME=development "$uv_bin" run --project backend --frozen alembic -c backend/alembic.ini upgrade head
```

Приложение не выполняет миграции при старте. Проверки используют временную схему
выделенной test-БД и откатывают транзакцию целиком. DEVELOPMENT даёт команды check.
Значения вроде synthetic-only относятся только к локальному контуру.

## Таблицы и ограничения

Во всех сущностях ID — сгенерированный приложением UUID; время — timestamptz,
календарные поля — DATE, текст — обычный Unicode. Нет постоянных таблиц агрегатов,
сырого OTP, session-token или резервной копии удалённой записи ради Undo.

| Таблицы | Поля/ключи и назначение индексов |
| --- | --- |
| accounts | PK id; email/email_key, password_hash, name ≤100, 3 публичные ревизии, security_revision, deletion/purge; unique active email_key с WHERE deleted_at IS NULL; индекс очереди purge |
| comparison_settings | PK/FK account_id, birth_date ≥1900, sex nullable male/female; отсутствие строки читается как пустые параметры |
| height_history / personal_history / mode_history | PK id, FK account, effective_on nullable; NULL — единственная база без нижней даты, partial unique базы и (account,date); positive integer / 1..999 / personal,predicted |
| measurements | PK id, FK account, DATE ≥2010, am/pm, smallint 1..999, 4 boolean отметки, comment ≤500, revision≥1; UNIQUE(account,date,period) обслуживает и keyset/поиск дат |
| browser_contexts | PK id, unique token_hash, csrf_hash, абсолютный expires_at; индекс expiry |
| sessions | PK id, FK account/browser, unique token_hash, security_revision, authenticated/last_activity/absolute/revoked; индексы account/expiry; общий предел ≤90 дней |
| auth_flows | PK id, browser/tab/purpose, account nullable, security_revision, адреса/хеш pending-пароля/имя, стороны подтверждения, grant_hash/expiry, общий дедлайн/status_until; unique активный purpose на вкладку; индексы account/cleanup |
| auth_codes | PK(flow,recipient), generation, keyed verifier/key_id, failures 0..3, issued/expiry/resend/consumed; код ≤10 минут, resend≥60 секунд; индекс expiry |
| rate_subjects / rate_events | PK keyed hash субъекта / UUID события; тип address/account/IP, password pause/window; события code_mail/code_failure/code_check/password_check/password_failure; индекс (subject,action,time) для скользящих окон и time для очистки |
| operation_receipts | PK(browser,operation UUID), account nullable, kind/target, request_digest, resource ID/ревизии, admitted/permit-expiry/committed/cleanup; без пользовательского payload; индекс cleanup/account |
| service_control | Единственная строка id=1; поколение/состояние/heartbeat/подтверждение остановки renderer и captcha_disabled_until; сериализует общую ёмкость |
| report_jobs | PK id + UNIQUE(id,account), FK account, request_digest, краткоживущие параметры, status/attempt≤2/generation/deadlines, file-key/size/digest; partial unique unfinished/account, индексы deadline/cleanup |
| report_requests | PK UUID принятого запроса, FK account, accepted_at; индекс account/time сохраняет бюджет независимо от карточки |
| report_snapshots | PK job, composite FK(job,account), format/calculation_version, payload/prepared/cleanup; индекс cleanup; отдельный неизменный набор до окончания рендера |
| report_transfers | PK UUID, composite job/owner и session/owner, generation/start/deadline/heartbeat/stopped; индекс активных передач владельца; срок ≤10 минут |
| mail_jobs | PK UUID, account/flow ON DELETE SET NULL, kind, code-generation/recipient, state, фиксированные event/send-until, attempt/deadline/cleanup; индексы готовой очереди, account/flow/cleanup |
| mail_payloads | PK/FK job CASCADE, key_id, ciphertext (AEAD-конверт с nonce/tag), cleanup; адрес/OTP/шаблон только внутри ciphertext; индекс cleanup |
| outbox | PK UUID, ровно один report_id/mail_id FK CASCADE + unique, available/lease/published/attempts; partial ready index; Redis получает только ID |

База защищает локальные инварианты. Владелец, состояние доступа, будущие даты,
IANA-сегодня, существование базы при переходах, применимость формул, лимиты очереди,
одноразовость и CAS ревизий проверяются сценариями в транзакции. CHECK не должен
зависеть от изменяющегося now() или другой таблицы. Сессия проверяет также idle
30 дней и security_revision; физическая очистка не является механизмом истечения.

Справочник научных версий реализован в коде calculations (этап 2): идентификатор,
дата действия, источник, реализация и тесты прежних версий. Общая версия расчётного
содержимого меняется и при исправлении реализации; сохраняется в read-context и
report snapshot. Таблица с изменяемыми коэффициентами не создаётся.

## Совместимость и восстановление

0001 — начальное расширение, совместимо с `/healthz` этапа 0, который БД не читает.
Автоматический downgrade запрещён: DROP исходной схемы уничтожил бы дневники.
Перед будущим выпуском применяется ровно один Alembic upgrade под операторской
блокировкой; start API не инициирует его повторно. expand → совместимый код →
отдельный поздний contract; удаление/переименование столбцов не в том же релизе,
который впервые перестал их использовать. Проверяется предыдущая рабочая версия
на новой схеме, включая форматы snapshots и pending mail. Несовместимый формат
отчёта даёт известную окончательную ошибку, не пересчёт из новых данных.

До любых миграций нужна разрешённая схема выпуска этапа 8. При неизвестном
результате проверяются alembic_version и статус, миграция не запускается вслепую.
Совместимый возврат образа без downgrade или исправление вперёд выбирает оператор.
Выбор хранения копий/поставщика и правовой блок здесь не делаются.

Первичные механизмы: [PostgreSQL constraints](https://www.postgresql.org/docs/current/ddl-constraints.html),
[partial indexes](https://www.postgresql.org/docs/current/indexes-partial.html),
[isolation](https://www.postgresql.org/docs/current/transaction-iso.html),
[Alembic offline migrations](https://alembic.sqlalchemy.org/en/latest/offline.html).


## Аддитивная ревизия 0002

0001 сохраняется без изменения. 0002 добавляет в report_jobs только числовой
comment_codepoints и допускает report_empty/report_comments_limit в error_code.
Это безопасная диагностика отказа RR-снимка, без пользовательского текста.
Дневник/старые jobs не переписываются; downgrade с удалением данных запрещён.


## Аддитивная ревизия 0003

accounts.report_quota_exempt boolean NOT NULL DEFAULT false — отдельное право
освобождения только от PDF-квот 3/60мин и 6/24ч. Миграция не раздаёт права и не
переписывает дневник; 0001/0002 сохранены. Выдача/отзыв по UUID под account lock —
операторским модулем accounts.report_permission. Начиная с 0007 это же
право меняют администраторы и владельцы через админку.
Предыдущий код совместим с добавленным столбцом; downgrade запрещён.


## Аддитивная ревизия 0004

`report_jobs.ready_utc_offset_seconds` хранит смещение зоны заказа на момент
готовности файла. Существующие готовые задания имеют `NULL` и выдаются в UTC.
Снимок и параметры очищаются в прежние сроки. Предыдущий код совместим с
добавленным столбцом. Downgrade с потерей метаданных запрещён.

## Аддитивные ревизии 0005 и 0006

0005 добавляет действующие режим, рост, личную ПСВ, последнее личное значение
и закрытую `comparison_daily_history` с ключом (account_id, changed_on).
Однократный срез выбирает для каждого параметра последний переход не позже
даты миграции, иначе базу. Будущие переходы и исходные архивы сохраняются.
Аккаунты, замеры, ревизии и PDF-права не переписываются. 0006 добавляет
`report_jobs.downloaded` с исходным значением false, без обработки готовых файлов.

Перед отдельно порученной миграцией development зафиксируйте местную дату среза.
На старой схеме сравните действующие значения и переходы на границе даты.
После сверки передайте согласованную дату в Alembic:

```bash
PEAKFLOW_RUNTIME=development "$uv_bin" run --project backend --frozen alembic \
  -c backend/alembic.ini -x comparison_cutover_date=YYYY-MM-DD upgrade head
```

Синтетическая проверка задаёт ту же дату через Alembic Config. Для общего
экспорта SQL без параметра срез выражается как CURRENT_DATE. После перехода
старый API пишет в архив и несовместим с новой действующей настройкой. Готовые
файлы обоих форматов выдаются из существующего хранилища.


## Аддитивная ревизия 0007

Ревизия добавляет роль аккаунта, версии роли и подтверждённого адреса,
nullable-время последнего явного входа и версию роли в сессии. Существующие
аккаунты остаются обычными, история входов начинается пустой. Первая роль
назначается отдельной командой. Адреса штатной регистрации подтверждены
до появления строки аккаунта.

Журнал хранит устойчивые ID и результаты 90 дней. Для активной массовой
рассылки используется уникальный частичный индекс. Существующая очередь
получает привязку к операции и ID адресата. Привязка к адресату сохраняет UUID
после удаления аккаунта и позволяет формировать пачки без блокировки всех
получателей через внешний ключ. Состав и содержимое не записываются в журнал.

Ревизия сохраняет существующие PDF-права, сессии, измерения, карточки и
зашифрованные служебные письма. Старый worker не обслуживает новый тип
заданий, поэтому комплект 0006 не используется как совместимый откат 0007.
Downgrade запрещён.

## Аддитивная ревизия 0009

`backup_account_deletions` хранит только UUID аккаунта и время удаления.
Таблица без внешнего ключа на аккаунт, чтобы его физическая очистка не удаляла
отметку. Миграция переносит UUID и время для аккаунтов, ещё ожидающих очистки.
Для самостоятельного и административного удаления отметка создаётся той же
транзакцией, что и отзыв доступа. Downgrade запрещён.


## Аддитивная ревизия 0010

В `auth_flows` сохраняются редакции соглашения, политики и согласия.
При создании аккаунта после почтового кода эти редакции и серверное время
приёма формы записываются атомарно. В существующих аккаунтах новые поля
остаются пустыми, вход работает как прежде. Заявки без действующих редакций
истекают при следующем обращении или при новой регистрации в том же браузере.

## Аддитивная ревизия 0011

`backup_account_deletions.exported_at` заполняет фоновая задача только после
успешной записи в S3 или побайтной сверки существующего объекта. При переходе
с `0010` все старые отметки ждут сверки. Частичный индекс обслуживает очередь
без подтверждения. Транзакция удаления аккаунта по-прежнему записывает UUID
и время удаления. Схема восстановления `0011` начинает сверку подтверждений
заново, сохраняя сами отметки и дату удаления.

## Аддитивная ревизия 0012

Добавляет `activity_events`, две даты активности в `accounts`, одноразовую
связь отмены с исходным подтверждением в `operation_receipts` и расписание
уборки `activity_cleanup`. Даты старых аккаунтов пусты, журнал начинается с
первого нового действия. Удаление аккаунта убирает строки активности сразу,
восстановление снимка применяет внешние отметки удаления с каскадом по UUID.
Суточный цикл сохраняет расписание и исторические даты в базе. При откате
транзакции та же порция остаётся доступной следующему проходу обслуживания.
