-- Provider calls do not hold a database lock. A short lease excludes duplicate calls
-- from other tabs. Completed drafts remain separate from any accepted or edited text.
CREATE TABLE draft_candidates (
    job_id uuid REFERENCES jobs(id) ON DELETE CASCADE,
    reviewer text NOT NULL,
    suggestion_id text NOT NULL,
    lease uuid NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now(),
    candidate jsonb,
    PRIMARY KEY (job_id, reviewer, suggestion_id)
);
