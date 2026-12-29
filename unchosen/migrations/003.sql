ALTER TABLE runs ADD COLUMN lease_expires_at TEXT;
ALTER TABLE runs ADD COLUMN last_heartbeat TEXT;
ALTER TABLE runs ADD COLUMN end_reason TEXT;
CREATE INDEX active_deadlines ON runs(lease_expires_at) WHERE ended IS NULL;
