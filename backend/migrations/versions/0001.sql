-- Неизменяемая начальная ревизия. Значения лимитов фиксируют состояние контракта 1.0.
-- Изменение правил в будущем требует новой миграции, а не правки этой ревизии.
CREATE TABLE accounts (
    id uuid PRIMARY KEY,
    email text NOT NULL,
    email_key text NOT NULL,
    password_hash text NOT NULL,
    name text CHECK (char_length(name) <= 100),
    profile_revision bigint NOT NULL DEFAULT 1 CHECK (profile_revision BETWEEN 1 AND 9007199254740991),
    measurements_revision bigint NOT NULL DEFAULT 0 CHECK (measurements_revision BETWEEN 0 AND 9007199254740991),
    comparison_revision bigint NOT NULL DEFAULT 0 CHECK (comparison_revision BETWEEN 0 AND 9007199254740991),
    security_revision bigint NOT NULL DEFAULT 1 CHECK (security_revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    purge_due_at timestamptz
);
CREATE UNIQUE INDEX accounts_active_email ON accounts (email_key) WHERE deleted_at IS NULL;
CREATE INDEX accounts_purge ON accounts (purge_due_at) WHERE deleted_at IS NOT NULL;

CREATE TABLE comparison_settings (
    account_id uuid PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
    birth_date date CHECK (birth_date >= DATE '1900-01-01'),
    sex text CHECK (sex IN ('male', 'female'))
);
CREATE TABLE height_history (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    effective_on date CHECK (effective_on >= DATE '2010-01-01'),
    value integer NOT NULL CHECK (value > 0)
);
CREATE UNIQUE INDEX height_base ON height_history (account_id) WHERE effective_on IS NULL;
CREATE UNIQUE INDEX height_transition ON height_history (account_id, effective_on) WHERE effective_on IS NOT NULL;
CREATE TABLE personal_history (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    effective_on date CHECK (effective_on >= DATE '2010-01-01'),
    value integer NOT NULL CHECK (value BETWEEN 1 AND 999)
);
CREATE UNIQUE INDEX personal_base ON personal_history (account_id) WHERE effective_on IS NULL;
CREATE UNIQUE INDEX personal_transition ON personal_history (account_id, effective_on) WHERE effective_on IS NOT NULL;
CREATE TABLE mode_history (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    effective_on date CHECK (effective_on >= DATE '2010-01-01'),
    value text NOT NULL CHECK (value IN ('personal', 'predicted'))
);
CREATE UNIQUE INDEX mode_base ON mode_history (account_id) WHERE effective_on IS NULL;
CREATE UNIQUE INDEX mode_transition ON mode_history (account_id, effective_on) WHERE effective_on IS NOT NULL;

CREATE TABLE measurements (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    measured_on date NOT NULL CHECK (measured_on >= DATE '2010-01-01'),
    period text NOT NULL CHECK (period IN ('am', 'pm')),
    pef smallint NOT NULL CHECK (pef BETWEEN 1 AND 999),
    cough boolean NOT NULL DEFAULT false,
    breathlessness boolean NOT NULL DEFAULT false,
    wheezing boolean NOT NULL DEFAULT false,
    chest_tightness boolean NOT NULL DEFAULT false,
    comment text NOT NULL DEFAULT '' CHECK (char_length(comment) <= 500),
    revision bigint NOT NULL DEFAULT 1 CHECK (revision BETWEEN 1 AND 9007199254740991),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT measurements_slot UNIQUE (account_id, measured_on, period)
);

CREATE TABLE browser_contexts (
    id uuid PRIMARY KEY,
    token_hash bytea NOT NULL UNIQUE,
    csrf_hash bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL CHECK (expires_at > created_at)
);
CREATE INDEX browser_expiry ON browser_contexts (expires_at);
CREATE TABLE sessions (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    browser_id uuid NOT NULL REFERENCES browser_contexts(id) ON DELETE CASCADE,
    token_hash bytea NOT NULL UNIQUE,
    security_revision bigint NOT NULL,
    authenticated_at timestamptz NOT NULL,
    last_activity_at timestamptz NOT NULL,
    absolute_expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    CONSTRAINT session_owner UNIQUE (id, account_id),
    CHECK (absolute_expires_at <= authenticated_at + interval '90 days'),
    CHECK (last_activity_at >= authenticated_at)
);
CREATE INDEX session_account ON sessions (account_id);
CREATE INDEX session_expiry ON sessions (absolute_expires_at);

CREATE TABLE auth_flows (
    id uuid PRIMARY KEY,
    browser_id uuid NOT NULL REFERENCES browser_contexts(id) ON DELETE CASCADE,
    tab_id uuid NOT NULL,
    account_id uuid REFERENCES accounts(id) ON DELETE CASCADE,
    purpose text NOT NULL CHECK (purpose IN ('registration', 'recovery', 'email_change')),
    state text NOT NULL DEFAULT 'code' CHECK (state IN ('code', 'new_password', 'completed', 'expired', 'cancelled')),
    security_revision bigint,
    email text,
    email_key text,
    new_email text,
    new_email_key text,
    pending_password_hash text,
    pending_name text CHECK (char_length(pending_name) <= 100),
    old_confirmed_at timestamptz,
    new_confirmed_at timestamptz,
    grant_hash bytea,
    grant_expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL CHECK (expires_at > created_at),
    completed_at timestamptz,
    status_until timestamptz NOT NULL,
    CHECK (purpose = 'registration' OR pending_password_hash IS NULL),
    CHECK (purpose = 'recovery' OR grant_hash IS NULL),
    CHECK ((grant_hash IS NULL) = (grant_expires_at IS NULL))
);
CREATE UNIQUE INDEX flow_tab_active ON auth_flows (browser_id, tab_id, purpose) WHERE state IN ('code', 'new_password');
CREATE INDEX flow_account ON auth_flows (account_id);
CREATE INDEX flow_cleanup ON auth_flows (status_until);
CREATE TABLE auth_codes (
    flow_id uuid NOT NULL REFERENCES auth_flows(id) ON DELETE CASCADE,
    recipient text NOT NULL CHECK (recipient IN ('primary', 'old', 'new')),
    generation integer NOT NULL CHECK (generation > 0),
    verifier bytea NOT NULL,
    key_id text NOT NULL,
    failures smallint NOT NULL DEFAULT 0 CHECK (failures BETWEEN 0 AND 3),
    issued_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    resend_at timestamptz NOT NULL,
    consumed_at timestamptz,
    PRIMARY KEY (flow_id, recipient),
    CHECK (expires_at > issued_at AND expires_at <= issued_at + interval '10 minutes'),
    CHECK (resend_at >= issued_at + interval '60 seconds')
);
CREATE INDEX code_expiry ON auth_codes (expires_at);

-- HMAC субъектов без открытых email/IP. События нужны для точных скользящих окон.
CREATE TABLE rate_subjects (
    subject_hash bytea PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('address', 'account', 'ip')),
    password_failures integer NOT NULL DEFAULT 0 CHECK (password_failures >= 0),
    password_window_at timestamptz,
    blocked_until timestamptz,
    expires_at timestamptz NOT NULL
);
CREATE INDEX rate_subject_expiry ON rate_subjects (expires_at);
CREATE TABLE rate_events (
    id uuid PRIMARY KEY,
    subject_hash bytea NOT NULL REFERENCES rate_subjects(subject_hash) ON DELETE CASCADE,
    action text NOT NULL CHECK (action IN ('code_mail', 'code_failure', 'code_check', 'password_check', 'password_failure')),
    occurred_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX rate_window ON rate_events (subject_hash, action, occurred_at);
CREATE INDEX rate_cleanup ON rate_events (occurred_at);

-- Срок permit достоверен после удаления receipt: MAC проверяется независимо от БД.
CREATE TABLE operation_receipts (
    browser_id uuid NOT NULL REFERENCES browser_contexts(id) ON DELETE CASCADE,
    operation_id uuid NOT NULL,
    account_id uuid REFERENCES accounts(id) ON DELETE SET NULL,
    kind text NOT NULL,
    target_id uuid,
    request_digest bytea NOT NULL,
    resource_id uuid,
    resource_revision bigint,
    measurements_revision bigint,
    comparison_revision bigint,
    admitted_at timestamptz NOT NULL,
    permit_expires_at timestamptz NOT NULL,
    committed_at timestamptz NOT NULL DEFAULT now(),
    cleanup_at timestamptz NOT NULL,
    PRIMARY KEY (browser_id, operation_id),
    CHECK (admitted_at <= permit_expires_at),
    CHECK (cleanup_at >= permit_expires_at)
);
CREATE INDEX operation_cleanup ON operation_receipts (cleanup_at);
CREATE INDEX operation_account ON operation_receipts (account_id);

-- Единственная строка сериализует ёмкость PDF, физическое поколение и режим капчи.
CREATE TABLE service_control (
    id integer PRIMARY KEY CHECK (id = 1),
    render_generation bigint NOT NULL DEFAULT 0 CHECK (render_generation >= 0),
    renderer_id uuid,
    renderer_state text NOT NULL DEFAULT 'stopped' CHECK (renderer_state IN ('stopped', 'running', 'suspect', 'stopping')),
    heartbeat_at timestamptz,
    stopped_at timestamptz,
    captcha_disabled_until timestamptz
);
INSERT INTO service_control (id) VALUES (1);
CREATE TABLE report_jobs (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    request_digest bytea NOT NULL,
    parameters jsonb,
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'preparing', 'rendering', 'ready', 'failed', 'cancelled', 'expired')),
    attempt smallint NOT NULL DEFAULT 0 CHECK (attempt BETWEEN 0 AND 2),
    generation bigint NOT NULL DEFAULT 0 CHECK (generation >= 0),
    accepted_at timestamptz NOT NULL DEFAULT now(),
    first_start_until timestamptz NOT NULL DEFAULT (now() + interval '10 minutes'),
    deadline_at timestamptz NOT NULL DEFAULT (now() + interval '20 minutes'),
    next_attempt_at timestamptz,
    heartbeat_at timestamptz,
    ready_at timestamptz,
    access_until timestamptz,
    terminal_at timestamptz,
    cleanup_at timestamptz,
    file_key uuid,
    file_size bigint CHECK (file_size >= 0),
    file_digest bytea,
    error_code text CHECK (error_code IN ('report_timeout', 'report_render_failed', 'report_file_lost', 'report_format_unsupported')),
    CONSTRAINT report_owner UNIQUE (id, account_id),
    CHECK (first_start_until <= accepted_at + interval '10 minutes'),
    CHECK (deadline_at <= accepted_at + interval '20 minutes'),
    CHECK (access_until IS NULL OR access_until = ready_at + interval '1 hour'),
    CHECK (state <> 'ready' OR (ready_at IS NOT NULL AND access_until IS NOT NULL AND file_key IS NOT NULL AND file_size IS NOT NULL AND file_digest IS NOT NULL))
);
CREATE UNIQUE INDEX report_one_active ON report_jobs (account_id) WHERE state IN ('queued', 'preparing', 'rendering');
CREATE INDEX report_deadlines ON report_jobs (deadline_at) WHERE state IN ('queued', 'preparing', 'rendering');
CREATE INDEX report_cleanup ON report_jobs (cleanup_at);
CREATE TABLE report_requests (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    accepted_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX report_request_budget ON report_requests (account_id, accepted_at);
CREATE TABLE report_snapshots (
    job_id uuid PRIMARY KEY,
    account_id uuid NOT NULL,
    format_version integer NOT NULL CHECK (format_version > 0),
    calculation_version text NOT NULL,
    prepared_at timestamptz NOT NULL DEFAULT now(),
    cleanup_at timestamptz,
    payload jsonb NOT NULL,
    FOREIGN KEY (job_id, account_id) REFERENCES report_jobs(id, account_id) ON DELETE CASCADE
);
CREATE INDEX snapshot_cleanup ON report_snapshots (cleanup_at);
CREATE TABLE report_transfers (
    id uuid PRIMARY KEY,
    job_id uuid NOT NULL,
    account_id uuid NOT NULL,
    session_id uuid NOT NULL,
    generation bigint NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now(),
    deadline_at timestamptz NOT NULL,
    heartbeat_at timestamptz NOT NULL DEFAULT now(),
    stopped_at timestamptz,
    FOREIGN KEY (job_id, account_id) REFERENCES report_jobs(id, account_id) ON DELETE CASCADE,
    FOREIGN KEY (session_id, account_id) REFERENCES sessions(id, account_id) ON DELETE CASCADE,
    CHECK (deadline_at <= started_at + interval '10 minutes')
);
CREATE INDEX transfer_active ON report_transfers (account_id, stopped_at);

-- Не CASCADE от аккаунта: уже созданное security-notice сохраняет исходное окно.
CREATE TABLE mail_jobs (
    id uuid PRIMARY KEY,
    account_id uuid REFERENCES accounts(id) ON DELETE SET NULL,
    flow_id uuid REFERENCES auth_flows(id) ON DELETE SET NULL,
    code_generation integer,
    recipient text CHECK (recipient IN ('primary', 'old', 'new')),
    kind text NOT NULL CHECK (kind IN ('code', 'security_notice')),
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'sending', 'accepted', 'failed', 'unknown', 'cancelled', 'expired')),
    event_at timestamptz NOT NULL,
    send_until timestamptz NOT NULL,
    next_attempt_at timestamptz,
    attempt integer NOT NULL DEFAULT 0 CHECK (attempt >= 0),
    attempt_id uuid,
    attempt_started_at timestamptz,
    attempt_deadline_at timestamptz,
    terminal_at timestamptz,
    cleanup_at timestamptz,
    CHECK (send_until > event_at),
    CHECK ((kind = 'code' AND send_until <= event_at + interval '2 minutes') OR
           (kind = 'security_notice' AND send_until <= event_at + interval '1 day'))
);
CREATE INDEX mail_account ON mail_jobs (account_id);
CREATE INDEX mail_flow ON mail_jobs (flow_id);
CREATE INDEX mail_ready ON mail_jobs (kind, next_attempt_at, send_until) WHERE state = 'queued';
CREATE INDEX mail_cleanup ON mail_jobs (cleanup_at);
CREATE TABLE mail_payloads (
    job_id uuid PRIMARY KEY REFERENCES mail_jobs(id) ON DELETE CASCADE,
    key_id text NOT NULL,
    ciphertext bytea NOT NULL,
    cleanup_at timestamptz
);
CREATE INDEX mail_payload_cleanup ON mail_payloads (cleanup_at);
CREATE TABLE outbox (
    id uuid PRIMARY KEY,
    report_id uuid REFERENCES report_jobs(id) ON DELETE CASCADE,
    mail_id uuid REFERENCES mail_jobs(id) ON DELETE CASCADE,
    available_at timestamptz NOT NULL DEFAULT now(),
    leased_until timestamptz,
    published_at timestamptz,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    CHECK ((report_id IS NOT NULL)::integer + (mail_id IS NOT NULL)::integer = 1),
    UNIQUE (report_id),
    UNIQUE (mail_id)
);
CREATE INDEX outbox_ready ON outbox (available_at) WHERE published_at IS NULL;
