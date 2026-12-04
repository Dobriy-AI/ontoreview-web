ALTER TABLE sessions ADD COLUMN is_guest boolean NOT NULL DEFAULT false;
ALTER TABLE workspaces ADD COLUMN expires_at timestamptz;
ALTER TABLE workspaces DROP CONSTRAINT workspaces_kind_check;
ALTER TABLE workspaces DROP CONSTRAINT workspaces_check;
ALTER TABLE workspaces ADD CONSTRAINT workspaces_kind_check
    CHECK (kind IN ('personal', 'organisation', 'guest'));
ALTER TABLE workspaces ADD CONSTRAINT workspaces_owner_check CHECK (
    (kind IN ('personal', 'guest') AND subject IS NOT NULL AND organisation_id IS NULL)
    OR (kind = 'organisation' AND organisation_id IS NOT NULL AND subject IS NULL)
);
ALTER TABLE workspaces ADD CONSTRAINT workspaces_expiry_check
    CHECK ((kind = 'guest') = (expires_at IS NOT NULL));
CREATE INDEX guest_workspaces_expiry ON workspaces (expires_at) WHERE kind = 'guest';
