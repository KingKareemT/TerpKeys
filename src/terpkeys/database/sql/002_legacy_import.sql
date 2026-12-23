-- Durable seed identity and explicit contact semantics for demonstration data.
ALTER TABLE rental_offers ADD COLUMN legacy_option_id TEXT
    CHECK (legacy_option_id IS NULL OR length(trim(legacy_option_id)) > 0);
CREATE UNIQUE INDEX idx_offers_legacy_option
    ON rental_offers(legacy_option_id) WHERE legacy_option_id IS NOT NULL;

ALTER TABLE communities ADD COLUMN contact_status TEXT NOT NULL DEFAULT 'unknown'
    CHECK (contact_status IN ('unknown', 'verified', 'fictional_unavailable'));

CREATE TRIGGER validate_community_contact_insert BEFORE INSERT ON communities
WHEN (NEW.is_demo = 1 AND NEW.contact_status = 'verified')
  OR (NEW.is_demo = 0 AND NEW.contact_status = 'fictional_unavailable')
  OR (NEW.contact_status = 'verified' AND NEW.leasing_phone IS NULL)
BEGIN
    SELECT RAISE(ABORT, 'Contact status contradicts community classification');
END;

CREATE TRIGGER validate_community_contact_update BEFORE UPDATE ON communities
WHEN (NEW.is_demo = 1 AND NEW.contact_status = 'verified')
  OR (NEW.is_demo = 0 AND NEW.contact_status = 'fictional_unavailable')
  OR (NEW.contact_status = 'verified' AND NEW.leasing_phone IS NULL)
BEGIN
    SELECT RAISE(ABORT, 'Contact status contradicts community classification');
END;
