CREATE TABLE workspaces (
    id uuid PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('personal', 'organisation')),
    issuer text NOT NULL,
    subject text,
    organisation_id text,
    name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((kind = 'personal' AND subject IS NOT NULL AND organisation_id IS NULL)
        OR (kind = 'organisation' AND organisation_id IS NOT NULL AND subject IS NULL)),
    UNIQUE (issuer, subject),
    UNIQUE (issuer, organisation_id)
);

CREATE TABLE sessions (
    token_hash text PRIMARY KEY,
    issuer text NOT NULL,
    subject text NOT NULL,
    name text NOT NULL,
    email text,
    origin text NOT NULL,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX sessions_expiry ON sessions (expires_at);

CREATE TABLE jobs (
    id uuid PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES workspaces(id),
    created_by text NOT NULL,
    state text NOT NULL CHECK (state IN ('uploading','queued','running','completed','failed','cancelled','deleting')),
    original_name text NOT NULL,
    source_key text NOT NULL UNIQUE,
    source_sha256 text,
    source_bytes bigint CHECK (source_bytes >= 0),
    engine_revision text NOT NULL,
    profile text NOT NULL DEFAULT 'rules',
    result_key text,
    summary jsonb,
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz,
    lease_token uuid,
    lease_until timestamptz,
    CHECK (state = 'uploading' OR state IN ('failed','deleting') OR source_sha256 IS NOT NULL)
);
CREATE INDEX jobs_history ON jobs (workspace_id, created_at DESC);
CREATE INDEX jobs_queue ON jobs (created_at) WHERE state = 'queued';
CREATE UNIQUE INDEX one_active_job_per_user ON jobs (created_by)
    WHERE state IN ('uploading','queued','running');
