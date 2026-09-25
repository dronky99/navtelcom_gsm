-- Пользователи и сессии веб-интерфейса.
CREATE TABLE IF NOT EXISTS web_users (
    id             bigserial   PRIMARY KEY,
    username       text        NOT NULL UNIQUE CHECK (username ~ '^[A-Za-z0-9_.-]{2,64}$'),
    password_hash  text        NOT NULL,                 -- scrypt$N$r$p$salt$hash
    is_superuser   boolean     NOT NULL DEFAULT false,
    is_active      boolean     NOT NULL DEFAULT true,
    created_at     timestamptz NOT NULL DEFAULT now(),
    created_by     bigint      REFERENCES web_users (id),
    last_login_at  timestamptz
);

CREATE TABLE IF NOT EXISTS web_sessions (
    token_hash   text        PRIMARY KEY,                 -- sha256 от токена в cookie
    user_id      bigint      NOT NULL REFERENCES web_users (id) ON DELETE CASCADE,
    created_at   timestamptz NOT NULL DEFAULT now(),
    expires_at   timestamptz NOT NULL,
    ip           inet,
    user_agent   text
);

CREATE INDEX IF NOT EXISTS web_sessions_user_idx ON web_sessions (user_id);
CREATE INDEX IF NOT EXISTS web_sessions_expires_idx ON web_sessions (expires_at);
