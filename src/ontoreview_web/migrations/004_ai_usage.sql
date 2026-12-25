-- Shared across web replicas and workspaces. Never store prompts or responses here.
CREATE TABLE draft_usage (
    day date NOT NULL,
    account text NOT NULL,
    attempts integer NOT NULL CHECK (attempts > 0),
    PRIMARY KEY (day, account)
);
