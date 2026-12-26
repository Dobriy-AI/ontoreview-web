-- Client-reported deployment receipts are private to each publisher, even in shared workspaces.
CREATE TABLE pages_publications (
    job_id uuid REFERENCES jobs(id) ON DELETE CASCADE,
    publisher text NOT NULL,
    repository text NOT NULL,
    branch text NOT NULL,
    revision text NOT NULL,
    status text NOT NULL CHECK (status IN ('pushed','building','live','failed')),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (job_id, publisher, repository, branch, revision)
);
CREATE INDEX pages_recent ON pages_publications(job_id, publisher, updated_at DESC);
