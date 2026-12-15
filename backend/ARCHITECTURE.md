# Транзакции и границы модулей Peakflow

Контракт будущих сценариев. Реализованы DTO, начальная схема и чистое
[расчётное ядро](src/peakflow/calculations/README.md) этапа 2 и [локальные auth-сценарии](src/peakflow/auth/README.md) этапа 3.
Дневник/сравнение подключены на этапе 4; PDF и полные workers ещё впереди. Источники: migrations/versions/0001.sql
и api/openapi.json. [Схема](migrations/README.md), [API](api/README.md).

## Владение данными и интерфейсы

Эффект сценария и receipt входят в одну транзакцию SQLAlchemy Session.begin;
auth дополнительно координирует короткие предварительные фазы, описанные ниже.
Репозитории принимают Session, не вызывают commit и не создают свой engine. Единственный config.py
создаёт настройки запуска; импорт модулей не устанавливает соединения. Session
закрывается в finally, rollback при исключении; SQL echo/параметры/исключения
не попадают в журнал. Пробные локальные statement_timeout 5с, lock_timeout 2с,
idle_in_transaction_session_timeout 10с; фактические значения подбираются по
измерениям до выпуска. Синхронный FastAPI def и репозитории используют sync Psycopg.

| Модуль | Вход → выход; собственные данные |
| --- | --- |
| auth | browser/session/CSRF/Origin → AccessContext(account_id, browser_id, security_revision, session_id); password/code/grant/flow → SessionState/FlowState и уведомления; sessions/browser/flows/codes/квоты |
| accounts | AccessContext + ProfileUpdate/AccountDelete → OperationResult; accounts/profile/delete; координирует отзыв через auth/reports/mail |
| measurements | AccessContext + MeasurementCreate/Update/RevisionMutation → receipt; owner-scoped get/list/dates; measurements и счётчик в accounts |
| comparison | AccessContext + proposed settings/revision → Preview или receipt; три истории и общие параметры; изменяет comparison_revision |
| operations | browser/account/kind/target + permit + canonical payload → Admit/Replay/Expired; receipts только служебные ID/ревизии; сценарий включает receipt в свою транзакцию |
| calculations | исходные DATE/AM-PM/PEF и истории + календарный диапазон/версия → рассчитанные записи/компактные точки/статистика; чистые функции без SQL/HTTP |
| diary queries | AccessContext + OverviewRequest/HistoryRequest/TodayRequest → DTO согласованного чтения; объединяет repository read и calculations |
| reports | AccessContext + ReportRequest → ReportStatus; job/snapshot/file/transfer; renderer получает только неизменный ReportModel, не Session и не account ID для чтения дневника |
| mail | созданное в транзакции поручение → обработка ID и минимальный итог SMTP; mail_jobs/payloads; Redis не получает адрес/код/текст |
| maintenance | серверное время/ID → адресные переходы сроков/outbox/очистки; не вычисляет новые медицинские значения |

Репозитории появляются при реализации соответствующих сценариев; универсального
base repository/заглушек сервисов в этапе 1 нет. DTO валидируют структуру и
статические пределы; use cases валидируют доступ, состояние, IANA-сегодня и
конкурирующие изменения. Неполная настройка законна и возвращает unavailable,
а не заполняет недостающие медицинские данные предположениями.

Внутренний ReportModel версии 1 содержит параметры диапазона/языка/имени/вида,
время подготовки, read-context, исходные записи со всеми симптомами/комментариями,
три истории/общие параметры, рассчитанные значения по каждой записи, полные
chart points/statistics, источники/идентификаторы применимых научных версий и
ревизию реализации. Порядок строк DATE ASC, am перед pm. Числа сохраняют точность
серверного расчёта, отображаемые строки/округления тоже фиксируются. Snapshot
JSONB — единственный временный источник renderer, format_version вне payload
и внутри него совпадают. При повторе не перечитывать дневник/формулы; изменение
дневника после подготовки не меняет snapshot. Типизированный расчётный результат
реализован в calculations/results.py; полный отчёт и совместимость renderer — этап 6.

## Единый порядок блокировок

READ COMMITTED для коротких записывающих сценариев, REPEATABLE READ READ ONLY для
обзора/истории/подготовки PDF. Любое чтение приватного объекта включает owner-фильтр
и проверку активного аккаунта, включая повтор GET/Range. UUID не является правом.

Если сценарий использует несколько групп, порядок такой:

1. service_control(id=1), когда затрагивается глобальная ёмкость, renderer,
   передача или удаление аккаунта.
2. rate_subjects в порядке bytes keyed hash (создать ON CONFLICT DO NOTHING,
   затем SELECT FOR UPDATE); одинаковый порядок всех сервисов.
3. browser_contexts, затем accounts по UUID (включая защиту idle/security_revision).
4. auth_flows → auth_codes либо measurements/истории → report_jobs → mail_jobs.
5. operation_receipts и новый outbox/payload в той же транзакции.

Нельзя ждать процесс, сеть, SMTP, Argon2 или рендер под этими блокировками.
При старте recovery владелец адреса находится после rate locks и включается
в упорядоченный набор accounts до блокировки flows. Адресные locks сериализуют
регистрацию/смену email, account lock - удаление; поздний owner SELECT в Flows.start
не инвертирует порядок относительно финального adminDelete.
Дорогая проверка пароля выполняется между резервированием бюджета и финальной
транзакцией; финал сверяет security_revision/действующий hash, иначе результат
не применяется. Код/flow проверяется под блокировкой; неверная попытка и её общие
бюджеты фиксируются как отдельный завершённый отказ, а не откатываются вместе
с исключением HTTP. Успех сбрасывает парольный счётчик, адресный/IP-бюджет нет.

Фоновый claim SKIP LOCKED выполняется коротко и отдельно, с lease и commit; потом
объекты заново блокируются по общему порядку. Не удерживать lock outbox и идти
назад к accounts. Lease/пустой heartbeat не доказывает смерть процесса. При
deadlock/serialization failure допускается ограниченный внутренний повтор
полностью откатившейся транзакции с тем же operation ID и исходным deadline;
внешний побочный эффект никогда так не повторяется. После неизвестного commit
сначала результат операции. Клиент mutation retry отключён.

## Permit, повтор и неизвестный ответ

Permit: version, key_id, browser_id, account_id nullable, security_revision nullable,
kind, target nullable, UUID, issued_at, expires_at = issued+1ч; канонический JSON
+ HMAC-SHA256, base64url. Сам target_id не содержит исходных полей. Проверка MAC
и контекста постоянным временем, серверный issued/expiry, не клиентский expires_at.
Новый permit всегда с новым UUID. Ключи задаются локально оператором на позднем
этапе; окружение/ключи агенту не раскрываются. Ротация сохраняет проверку старого
ключа минимум на окно permit/receipt; исчезнувший key_id не разрешает новый запрос.

Browser row FOR UPDATE сериализует параллельные операции этого контекста.
После admission в пределах срока проверить receipt; совпадающий keyed digest
канонического payload возвращает прежний минимальный результат без повторного
эффекта/ревизии. Другой payload — 409 operation_payload_changed. Payload digest
ключевой: нельзя перебирать короткие исходные значения по простому SHA.
При отсутствии receipt исполняется сценарий, его изменение и receipt коммитятся
вместе. Нет отдельного durable состояния pending, которое могло бы зависнуть
между записью и receipt. Lock timeout — operation_in_progress с последующей
сверкой, не подтверждение сохранения.

GET /operations/UUID требует исходный browser-контекст; для действующего аккаунта
проверяются права и состояние, после logout/delete разрешён лишь минимальный
receipt именно прежнему browser-контексту. Receipt не восстанавливает cookie,
код, пароль, snapshot или удалённые поля. Нет receipt — operation_unknown, не
«запись точно не сохранена». `not_committed` возможен только при доказанном
окончательном отказе, `unknown` не даёт права автоматически заменить UUID.
Допуск не позже expiry, транзакция может завершиться немного позже в рамках
таймаута. Очистка receipt после expiry+1ч, SKIP LOCKED; admission и commit видят
один permit deadline. Истёкший permit отклоняется до исполнения даже после
физической очистки receipt. Его ещё доступный результат можно прочитать.

Протокол используется также для auth mutations: после сетевой ошибки известный
flow/operation сверяется, resend не запускается заново. Запрос с новым UUID —
новое явное действие пользователя. Captcha-token исключён из semantic digest:
повтор доказывается permit/контекстом; уже принятая операция не требует нового
прохождения. Пароли/OTP входят только в keyed digest и никогда в receipt.

## Записывающие сценарии

| Действие | Атомарная граница и конфликт |
| --- | --- |
| Создать/восстановить запись | active account FOR UPDATE; уникальный owner/date/period; новый UUID/revision=1; measurements_revision+=1; receipt. Конфликт слота не перезаписывает строку |
| Изменить/перенести | owner-scoped запись, expected_revision; slot unique при переносе, revision+=1 и общий счётчик; receipt. Удалённый ID 404, чужой тот же 404 |
| Удалить запись | тот же CAS, физический DELETE+общая ревизия+receipt. Поля заранее держит вкладка, не receipt/soft-delete; Undo обычное создание нового UUID |
| Preview сравнения | прочитать settings+comparison_revision согласованно; посчитать полную область параметров (без количества записей/ограничения today). HMAC(browser/account/security_revision,revision,canonical proposed settings), без expiry таймера |
| Apply сравнения | account lock; тот же revision и MAC показанного варианта; обновить общие поля/базы/переходы, comparison_revision+=1 и receipt. measurements_revision не участвует в предупреждении |
| Profile name | expected profile_revision, name, revision+=1, receipt; email/password идут отдельными сценариями |
| Registration verify | browser+flow+code и адресный бюджет; подтвердить конкретный pending hash, создать НОВЫЙ account/comparison-settings при свободном active email; consumed code, flow completed, свежая session+receipt в одной транзакции. unique email разрешает одну победившую регистрацию; чужой pending hash не переносится |
| Recovery code / password | valid code потребляется с grant на 10 минут без доступа; новый пароль позже в той же связанной flow, сверка security_revision, hash change+security_revision+=1, отзыв всех sessions/reset/email flows, новая session, notice+payload+outbox, receipt |
| Password change | проверить текущий hash вне долгой транзакции, финал recheck security_revision; тот же атомарный отзыв/новая текущая session/notice/receipt |
| Email change | flow фиксирует оба адреса, security_revision и deadline от проверки пароля+30мин; каждая сторона подтверждается отдельно. Последний код атомарно меняет email/email_key, security_revision+=1, отзывает sessions/старые reset/email flows, выдаёт новую session, создаёт два notice+outbox+receipt. Конкурентно занятый адрес не перезаписывается |
| Исправить регистрационный адрес | browser+flow+бюджеты нового адреса; только незавершённая регистрация, обновить email/key, сохранить pending hash/общий дедлайн, отменить старый код/mail и выдать новый code+mail+outbox+receipt |
| Новый код / resend | исходный flow и recipient/generation, общие бюджеты всех назначений; generation+=1 только в этом flow; verifier/TTL≤10мин и ≤deadline, resend≥60с; отменить старый code mail, создать encrypted payload/job+outbox и receipt |
| Принять report | service lock→account; одинаковый digest активного запроса возвращает существующий ID без нового бюджета; другой report_active. До 10 unfinished глобально/6 новых за скользящий час/account; job+request-event+outbox+receipt атомарны |
| Удалить аккаунт | service→browser→account; current password/security recheck; deleted_at немедленно освобождает active email, отозвать sessions/flows/codes/code-mails и permits, cancelled jobs/закрытая выдача, cleanup task и receipt. Тело дневника удаляет maintenance адресно по прежнему account ID; notice не отменяется |

При проверке кода регистрация выдаёт session-cookie в ответе FlowState;
завершение смены почты аналогично. При утрате этой cookie статус completed не
даёт права выпускать session повторно. Адрес чужого аккаунта до подтверждения
владения не раскрывается. Email canonicalization — единая функция auth этапа 3:
trim внешних пробелов, NFC local-part и casefold для ключа, IDNA/lowercase домена;
исходный доставляемый адрес хранится отдельно. Один и тот же ключ применяется
при регистрации, входе, смене, quotas. Пароли не trim/NFC/casefold.

## Сроки auth и квот

Browser token/сессии/grant хранятся только как hash; OTP keyed hash с контекстом
flow/purpose/recipient/generation. Непрозрачные исходные значения не восстановить
по status. Один активный flow назначения/вкладку, максимум три назначения/browser
проверяются под browser lock. Не блокировать чужой email лимитом pending flows.

Регистрация час без продления; recovery code этап 10 минут от выдачи, после
успеха ограниченный grant ещё 10 минут; email-change 30 минут от password-check,
коды не дольше остатка. Resend/перезагрузка не продлевают общий deadline.
Сессия: min(last_activity+30сут, authenticated+90сут), каждый запрос проверяет
security_revision/deleted_at/revocation. Background probe/PDF-poll/refresh не
обновляют last_activity. Activity вызывается при реальном открытии/действии UI,
не таймером. Ротация не переносит authenticated_at; секретная ротация требует
проверок параллельных ответов на этапе 3.

Квоты — точные скользящие окна по событиям под sorted subject locks, без reset
от перезапуска/смены адреса/новой регистрации. Адрес/IP — HMAC стабильного
канонического субъекта, ключ доступен как минимум на максимальное окно+очистку;
поворот ключа внутри окна не должен сбрасывать защиту. Account ID отдельный
субъект, адрес/IP не CASCADE от аккаунта. Все допустимые checks IP учитываются до
проверки секрета, шесть неверных codes/address+account — только при ошибке.
Каждое code-письмо двум адресам отдельно расходует IP/account/address budget.
Password failure после 5 ошибок/15мин: паузы 1/2/4/8/16/30с; отклонённый в паузе
запрос её не продлевает. IP 30 checks/мин и 200/час. Code budgets 3/address/час,
5/account/час, 50/IP/час; 6 ошибок/address+account/час; IP60 checks/15мин.

После истечения/финала немедленно очищаются verifier/grant/pending hash и адреса,
минимальный flow status остаётся ещё час; cleanup не позже 10 минут работы
maintenance. Истёкший живой flow сначала переводится expired, потом очищается.
Rate events удаляются после максимального используемого окна (1ч), subjects после
отсутствия нужных events/паузы; перенос очистки не продлевает полномочий.
Нужные адреса для действующего письма остаются только в encrypted mail payload
в пределах согласованных окон. Политика рабочих метаданных не выбирает копии/11.2.

## Фон, физические эффекты и удаление

Outbox публикует ID после commit с lease; crash publish-before-mark может дать
дубликат. Job claim/status/generation в PG делают его безопасным. Redis не
авторитетен. При отсутствии сообщения maintenance повторно публикует допустимый
ID; число job attempts не сбрасывается. Удалённый ID ничего не создаёт.

Report prepare: активный владелец/дедлайн, один read-only RR снимок; закрыть
транзакцию; расчёт; короткая запись immutable model с format/calculation_version
и CAS job generation; затем рендер уникального temporary file. Не рендерить,
если подтверждённый snapshot не сохранён. Rename на том же volume после полной
проверки, затем guarded ready при текущем owner/job/generation; file без commit
не выдаётся. Два attempts всего, один автоматический повтор только transient/
crash с подтверждённой остановкой, не deterministic/OOM. Soft/hard 2/3мин,
первый старт≤10мин, job≤20мин, retry10с в исходном окне. Эти числа испытательные.

service_control хранит поколение/heartbeat10с; после30с suspect, не stopped.
Ожидание child stop проходит вне транзакции; только подтверждение supervisor
разрешает новый renderer generation. Плановая/аварийная grace210/30с. Старое
поколение не публикует ready. Snapshot не удаляется до подтверждённого stop;
готовый — в течение10мин ready, неуспешный — при окончательной ошибке.
Параметры с разовым именем очищаются вместе с медицинским набором; карточка
без содержимого ещё2ч после ready/terminal + cleanup≤10мин.

Каждый GET/Range получает свежие owner/session/job/time проверки, открывает
подтверждённый file inode, под service lock регистрирует слот (2/account,
10/service), deadline10мин/idle30с. HEAD слот не занимает. Просроченные строки
передачи без физического подтверждения stop не считаются свободными. Начатый
до expiry поток может закончиться, но deletion немедленно сигнализирует stop;
stream проверяет активный account между порциями и завершает передачу при
отказе/недоступной проверке. Удаление не ждёт долгой передачи под account lock.
Готовый файл убирается≤10мин после часа доступа, открытый fd не даёт нового GET.
Подозрительные файлы при недоступной БД не удаляются вслепую.

Mail claim читает актуальность flow/generation/owner по общему порядку. attempt_id
и bounded deadline фиксируются до SMTP; после снятия locks выполняется одна
попытка. Retry только temporary+доказанное непринятие. Crash/unknown после
возможного принятия → unknown без автоматической новой отправки. Новые попытки
code до2мин выдачи/актуальности, notice до24ч события; исходные получатели внутри
AEAD payload не меняются после изменения/удаления аккаунта. Payload удаляется
при терминале/неактуальности с catchup≤10мин; карточка ещё2ч+cleanup≤10мин.
Текущий SMTP sender останавливается подтверждённо при выпуске, очередь ожидающих
не опустошается и окна не сбрасываются.

После удаления немедленно блокируется дневник, отменяется PDF/дальнейшая выдача
и code mail. Уже созданное notice сохраняется в прежнем окне; FK account/flow
SET NULL не удаляет encrypted payload. Новый email-регистрант имеет новый UUID,
пустые данные/сессии; очистка старого ID никогда не ищет новый аккаунт по email.
Технические очереди не заменяют ранее согласованный целевой срок физической
очистки рабочих систем≤7 дней; копии/11.2 по-прежнему отложены.

## Матрица испытаний следующих этапов

Тесты схемы/DTO не доказывают корректность исполняемых конкурентных сценариев ниже.

| Этап | Обязательные гонки/сбои |
| --- | --- |
| 2 | 29фев/1мар, 5лет, версии и их исправления, отсутствие параметров/неприменимость, точные контрольные формулы |
| 3 | Два подтверждения кода; pre-hijack двух регистраций; revoke при восстановлении/смене почты; потерянная cookie; fake recovery; quota locks; captcha success/deny/unavailable/manual deadline |
| 4 | Одновременный slot create/move; stale update/delete; rollback revision; duplicate permit; истёкший после очистки receipt; changed preview/settings; keyset при изменении контекста |
| 6 | Admission 10/6/1; crash snapshot/rename/commit; renderer suspect vs stop; fencing; потерянный файл; expiry/Range/HEAD/передача+delete; полный максимальный PDF |
| 7 | Code generation vs sender; temporary/permanent/unknown SMTP; queue replay; account deletion+notice+новая регистрация |
| 8 | Обрыв/повтор выпуска, единичная миграция, подтверждённый stop, совместимый предыдущий образ, неизвестный reboot; журналы/ротация на синтетических маркерах |

Механизмы сверены с первичными источниками: PostgreSQL constraints/partial indexes,
transaction isolation; SQLAlchemy/Alembic; OpenAPI 3.1, RFC9457; openapi-typescript
и openapi-fetch через Context7. Ссылки — в продуктовых README и спецификации.

Этап 3: локальный GET session восстанавливает browser-контекст по действующей
сильной session-cookie при истечении прежнего browser, не меняя сроки самой сессии.
Старые flows/permits при этом не переносятся. Это предотвращает сокращение позднего
полноценного входа сроком первоначального browser. Подробности и границы local-key,
cookie, CAPTCHA и поддельной почты — в auth README.

## Исполняемые границы Python-бэкенда

`peakflow/api/bootstrap.py` собирает зависимости одного app и проверяет полноту
и отсутствие дублей 28 обработчиков по `contract/endpoints.py`. `api/boundary.py`
владеет middleware, безопасными ошибками/заголовками/событиями; `api/transport.py`
только извлекает HTTP-контекст и сериализует выходной DTO/cookie. Предметная точка
входа передаётся адаптером, общего доменного диспетчера в транспорте нет.
Engine/часы/hosts изолированы по app; logger настраивается идемпотентно.

Ручки находятся в `auth/http.py`, `accounts/http.py`, `operations/http.py`,
`measurements/http.py`, `comparison/http.py` и `diary/http.py`. AccountHTTP
использует прежние account/profile/password сценарии AuthService. DiaryService
обслуживает дневник/измерения/сравнение напрямую; AuthService дневник не импортирует.
Полное разделение предметных сценариев comparison не входит в этот рефакторинг.

`auth/context.py` загружает browser/account/session под locks и поддерживает
probe/rebind/new_session. `auth/access.py` предоставляет неизменяемый Access:
блокирующая проверка изменений и отдельная read-only проверка в Session текущего
RR-снимка без FOR UPDATE, собственного commit или открытия второй транзакции.
Дневник использует только этот публичный auth-интерфейс.

`operations/service.py` выдаёт/проверяет permit и управляет replay/receipt через
`operations/repository.py`. OperationContext содержит только browser/account ID,
security revision и момент. Для admission берутся права до эффекта, для receipt
после login/регистрации/смены безопасности — заново после эффекта. Resource и все
ревизии передаёт предметный сценарий; operations не выбирает профиль/измерение
по kind и не коммитит. Выдача permit/чтение результата имеют собственную точку
входа `operations/entrypoints.py`; прежний порядок subjects/locks сохранён.

Общие Rejected и тонкая execute/one/rows SQL-обёртка находятся в `errors.py` и
`db/queries.py`, без зависимости от auth или HTTP. Правила паролей и общий
лимит Argon2 принадлежат `auth/passwords.py`. Формат и загрузка локального
блоклиста находятся в `auth/password_blocklist.py`, canonical_email — в `auth/email.py`.

AuthService остаётся единственным владельцем auth-транзакций и порядка
admission/replay/receipt: C → HTTPS → U для реальной капчи; P → Argon2 либо
A → новый hash; затем F с повторным admission и атомарным effect/receipt.
Фазы применяются по действию, local/disabled не создают учёт U. U и резерв P
сохраняются после позднего отказа, persist обрабатывается только координатором.
`auth/password_attempts.py` отделяет reservation/preparation/recheck,
`auth/captcha_policy.py` - применение политики и SQL учёта без HTTPS,
`auth/flow_actions.py` - прикладные действия с живым Flows. Модули не создают
Session/engine, не коммитят, не импортируют координатор/HTTP/diary.
Контекст receipt формируется после эффекта; replay не перевыпускает cookie.
Конкурентные validate до receipt могут оба состояться и учитываются по факту,
при единственном auth-эффекте. Per-operation exactly-once для HTTPS не заявляется.
Нейтральные `security/primitives.py`, `signing.py`, `encryption.py` не импортируют
предметные модули. Канонический JSON, local-key/key ID, MAC purposes и AEAD-конверт
совместимы с прежними полномочиями/cursor/confirmation/сохранёнными письмами;
исторический signing purpose `permit` применяется и к cursor. Production запрещён.

Именованные функции не определяются внутри функций/методов; AST-guard в scripts/check
проверяет отслеживаемый Python, включая тесты и скрипты. Lambda разрешены.
Направления зависимостей дополнительно проверяются pytest по AST импортов.
Rates/Context могут выполнять SQL и брать locks при создании; Queries/репозитории
не делают commit. Сценарии владеют транзакциями, auth отдельно сохраняет persist-отказы.

## Дневник этапа 4

`diary/service.py` владеет короткими транзакциями, `repository.py` — owner-scoped
запросами без commit. Read-only RR материализуется в `Snapshot`; расчёты и сборка
DTO выполняются после закрытия Session. Keyset выбирает 15 дат с lookahead для
14 целых дней; cursor проверяет обе ревизии и версию расчётов. Preview сравнивает
полные интервалы двух историй, его MAC не зависит от количества записей/today.
Подробности и границы — [diary README](src/peakflow/diary/README.md).


## PDF этапа 6

ReportHTTP/ReportService подключены отдельно от AuthService; доступ только через
публичный auth/access. Изменение держит service→browser→account, затем job/receipt.
Worker и maintenance используют service→account→job; SQL/сеть/render не смешиваются
в одной долгой транзакции. Снимок read-only RR закрывается до calculations,
фиксированная модель сохраняется отдельным commit до renderer. Renderer не
получает Session/Engine. Параметры и read-context глубоко неизменны.

Физический flock private volume подтверждает stop, PG generation защищает запись/
публикацию. Heartbeat/lease сами не дают права второго рендера. Передачи держат
свои fd/flock, service lock сериализует open/слоты/cleanup. Неизвестный stop либо
недоступная БД не разрешают угадывать сиротство файлов. Детали и запуск —
reports/README.md. Это локальный single-host runtime; развёртывание/почта/полное
удаление аккаунта остаются отдельными этапами, проверки отзыва PDF уже включены.


## Локальный runtime этапа 7

`peakflow.mail` выполняет claim и guarded terminal в отдельных транзакциях;
SMTP между ними, без SQL locks. Redis/outbox передают только UUID. Sending
после неизвестного результата не возвращается в queued; явный temporary
ограничен исходным send_until и растущей паузой 15 секунд - 5 минут.
Доказанный сетевой отказ до DATA также допускает повтор; unknown не повторяется.
Подробности — mail/README.md.

AccountDelete использует прежний auth-парольный протокол и service lock до
rate/browser/account. accounts/deletion отзывает доступ и flows атомарно с
receipt. PDF guard останавливает renderer/выдачу; PDF maintenance после сверки
файлов и физических locks вызывает адресный purge старого UUID. Новая регистрация
не наследует данные или право. Notices сохраняют исходный шифрованный адрес.
Схема 0006 достаточна, новых миграций нет. Production/реальная почта не подключены.
