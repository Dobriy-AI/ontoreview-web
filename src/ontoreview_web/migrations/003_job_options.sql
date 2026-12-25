-- Existing and queued reviews keep the hosted defaults.
ALTER TABLE jobs ADD COLUMN options jsonb NOT NULL DEFAULT '{}'::jsonb;
