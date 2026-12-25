-- The job owns the workspace and its issuer. A workspace member only sees their own draft.
CREATE TABLE review_progress (
    job_id uuid REFERENCES jobs(id) ON DELETE CASCADE,
    reviewer text NOT NULL,
    version bigint NOT NULL,
    source_sha256 text NOT NULL,
    engine_revision text NOT NULL,
    entries jsonb NOT NULL,
    last_edited text,
    submitted_job uuid REFERENCES jobs(id) ON DELETE SET NULL,
    finished boolean NOT NULL DEFAULT false,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (job_id, reviewer)
);
CREATE INDEX review_submission ON review_progress(submitted_job) WHERE submitted_job IS NOT NULL;

-- Persistent preferences contain only digests, independent of the lifetime of a single run.
CREATE TABLE review_ignores (
    workspace_id uuid REFERENCES workspaces(id) ON DELETE CASCADE,
    reviewer text NOT NULL,
    ontology text NOT NULL,
    fingerprint text NOT NULL,
    PRIMARY KEY (workspace_id, reviewer, ontology, fingerprint)
);
