ALTER TABLE alternatives RENAME COLUMN retrospective TO legacy_retrospective;
ALTER TABLE alternatives ADD COLUMN retrospective INTEGER CHECK (retrospective IN (0, 1));
UPDATE alternatives SET retrospective = 1 WHERE legacy_retrospective = 1;
ALTER TABLE alternatives DROP COLUMN legacy_retrospective;
