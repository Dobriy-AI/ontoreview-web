-- Independent rollout switches. An upgrade alone never enables transfers.
CREATE TABLE external_services (
    service text PRIMARY KEY,
    enabled boolean NOT NULL DEFAULT false,
    changed_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO external_services(service) VALUES ('oops'), ('iri'), ('ols'), ('endpoints');

-- Quotas outlive deleted reviews until the next UTC day. No submitted content.
CREATE TABLE external_usage (
    ticket uuid PRIMARY KEY,
    account text NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished boolean NOT NULL DEFAULT false
);

CREATE TABLE external_results (
    ticket uuid PRIMARY KEY,
    job_id uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    reviewer text NOT NULL,
    service text NOT NULL REFERENCES external_services(service),
    target integer NOT NULL,
    consented_at timestamptz NOT NULL DEFAULT now(),
    outcome jsonb
);
CREATE INDEX external_results_review ON external_results(job_id, reviewer, consented_at DESC);
