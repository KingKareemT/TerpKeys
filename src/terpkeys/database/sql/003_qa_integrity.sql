-- Bind financial evidence to the structured values it supports.
ALTER TABLE field_evidence ADD COLUMN financial_fingerprint TEXT
    CHECK (financial_fingerprint IS NULL OR length(trim(financial_fingerprint)) > 0);

-- The one-time upgrade binds existing immutable evidence, then restores the
-- immutability trigger before any application writes can occur.
DROP TRIGGER preserve_evidence;

UPDATE field_evidence
SET financial_fingerprint = (
    SELECT json_array('price', advertised_cents, pricing_basis, qualifier, lease_context)
    FROM rental_offers WHERE rental_offers.evidence_id = field_evidence.id
)
WHERE EXISTS (SELECT 1 FROM rental_offers WHERE rental_offers.evidence_id = field_evidence.id);

UPDATE field_evidence
SET financial_fingerprint = (
    SELECT json_array(
        'fee',
        CASE WHEN owner_community_id IS NOT NULL THEN 'community'
             WHEN floor_plan_id IS NOT NULL THEN 'floor_plan'
             ELSE 'rental_offer' END,
        coalesce(owner_community_id, floor_plan_id, rental_offer_id),
        name, amount_cents, frequency, scope, mandatory_status, inclusion,
        applicability, payer, quantity, share_numerator, share_denominator
    )
    FROM fee_items WHERE fee_items.evidence_id = field_evidence.id
)
WHERE EXISTS (SELECT 1 FROM fee_items WHERE fee_items.evidence_id = field_evidence.id);

CREATE TRIGGER preserve_evidence BEFORE UPDATE ON field_evidence BEGIN
    SELECT RAISE(ABORT, 'Insert new evidence for a correction');
END;

CREATE TRIGGER evidence_matches_price_insert BEFORE INSERT ON rental_offers
WHEN NEW.evidence_id IS NOT NULL
 AND typeof(NEW.advertised_cents) IN ('integer', 'null')
 AND typeof(NEW.pricing_basis)='text' AND typeof(NEW.qualifier)='text'
 AND typeof(NEW.price_status)='text' AND typeof(NEW.lease_context) IN ('text', 'null')
 AND coalesce(
    (SELECT financial_fingerprint FROM field_evidence WHERE id=NEW.evidence_id), '')
    <> json_array('price', NEW.advertised_cents, NEW.pricing_basis, NEW.qualifier,
                  NEW.lease_context)
BEGIN
    SELECT RAISE(ABORT, 'Price evidence does not support these financial values');
END;

CREATE TRIGGER evidence_matches_price_update BEFORE UPDATE ON rental_offers
WHEN NEW.evidence_id IS NOT NULL
 AND typeof(NEW.advertised_cents) IN ('integer', 'null')
 AND typeof(NEW.pricing_basis)='text' AND typeof(NEW.qualifier)='text'
 AND typeof(NEW.price_status)='text' AND typeof(NEW.lease_context) IN ('text', 'null')
 AND coalesce(
    (SELECT financial_fingerprint FROM field_evidence WHERE id=NEW.evidence_id), '')
    <> json_array('price', NEW.advertised_cents, NEW.pricing_basis, NEW.qualifier,
                  NEW.lease_context)
BEGIN
    SELECT RAISE(ABORT, 'Price evidence does not support these financial values');
END;

CREATE TRIGGER evidence_matches_fee_insert BEFORE INSERT ON fee_items
WHEN NEW.evidence_id IS NOT NULL
 AND typeof(NEW.amount_cents) IN ('integer', 'null')
 AND typeof(NEW.quantity) IN ('integer', 'null')
 AND typeof(NEW.share_numerator) IN ('integer', 'null')
 AND typeof(NEW.share_denominator) IN ('integer', 'null')
 AND coalesce(
    (SELECT financial_fingerprint FROM field_evidence WHERE id=NEW.evidence_id), '')
    <> json_array(
        'fee',
        CASE WHEN NEW.owner_community_id IS NOT NULL THEN 'community'
             WHEN NEW.floor_plan_id IS NOT NULL THEN 'floor_plan'
             ELSE 'rental_offer' END,
        coalesce(NEW.owner_community_id, NEW.floor_plan_id, NEW.rental_offer_id),
        NEW.name, NEW.amount_cents, NEW.frequency, NEW.scope, NEW.mandatory_status,
        NEW.inclusion, NEW.applicability, NEW.payer, NEW.quantity,
        NEW.share_numerator, NEW.share_denominator)
BEGIN
    SELECT RAISE(ABORT, 'Fee evidence does not support these financial values');
END;

CREATE TRIGGER evidence_matches_fee_update BEFORE UPDATE ON fee_items
WHEN NEW.evidence_id IS NOT NULL
 AND typeof(NEW.amount_cents) IN ('integer', 'null')
 AND typeof(NEW.quantity) IN ('integer', 'null')
 AND typeof(NEW.share_numerator) IN ('integer', 'null')
 AND typeof(NEW.share_denominator) IN ('integer', 'null')
 AND coalesce(
    (SELECT financial_fingerprint FROM field_evidence WHERE id=NEW.evidence_id), '')
    <> json_array(
        'fee',
        CASE WHEN NEW.owner_community_id IS NOT NULL THEN 'community'
             WHEN NEW.floor_plan_id IS NOT NULL THEN 'floor_plan'
             ELSE 'rental_offer' END,
        coalesce(NEW.owner_community_id, NEW.floor_plan_id, NEW.rental_offer_id),
        NEW.name, NEW.amount_cents, NEW.frequency, NEW.scope, NEW.mandatory_status,
        NEW.inclusion, NEW.applicability, NEW.payer, NEW.quantity,
        NEW.share_numerator, NEW.share_denominator)
BEGIN
    SELECT RAISE(ABORT, 'Fee evidence does not support these financial values');
END;

CREATE TRIGGER demo_offer_has_no_official_evidence_insert BEFORE INSERT ON rental_offers
WHEN NEW.price_status='demo' AND
     (NEW.evidence_id IS NOT NULL OR NEW.fees_review_evidence_id IS NOT NULL
      OR NEW.approved_by IS NOT NULL OR NEW.approved_at IS NOT NULL)
BEGIN
    SELECT RAISE(ABORT, 'Fictional offers cannot claim official evidence or approval');
END;

CREATE TRIGGER demo_offer_has_no_official_evidence_update BEFORE UPDATE ON rental_offers
WHEN NEW.price_status='demo' AND
     (NEW.evidence_id IS NOT NULL OR NEW.fees_review_evidence_id IS NOT NULL
      OR NEW.approved_by IS NOT NULL OR NEW.approved_at IS NOT NULL)
BEGIN
    SELECT RAISE(ABORT, 'Fictional offers cannot claim official evidence or approval');
END;

-- Active records form a complete active hierarchy. This prevents a child from
-- becoming student-visible beneath an inactive parent.
CREATE TRIGGER active_floor_plan_parent_insert BEFORE INSERT ON floor_plans
WHEN NEW.active=1 AND NOT EXISTS (
    SELECT 1 FROM communities WHERE id=NEW.community_id AND active=1)
BEGIN
    SELECT RAISE(ABORT, 'Active floor plan requires an active community');
END;

CREATE TRIGGER active_floor_plan_parent_update BEFORE UPDATE ON floor_plans
WHEN NEW.active=1 AND NOT EXISTS (
    SELECT 1 FROM communities WHERE id=NEW.community_id AND active=1)
BEGIN
    SELECT RAISE(ABORT, 'Active floor plan requires an active community');
END;

CREATE TRIGGER active_offer_parent_insert BEFORE INSERT ON rental_offers
WHEN NEW.active=1 AND NOT EXISTS (
    SELECT 1 FROM floor_plans p JOIN communities c ON c.id=p.community_id
    WHERE p.id=NEW.floor_plan_id AND p.community_id=NEW.community_id
      AND p.active=1 AND c.active=1)
BEGIN
    SELECT RAISE(ABORT, 'Active offer requires an active floor plan and community');
END;

CREATE TRIGGER active_offer_parent_update BEFORE UPDATE ON rental_offers
WHEN NEW.active=1 AND NOT EXISTS (
    SELECT 1 FROM floor_plans p JOIN communities c ON c.id=p.community_id
    WHERE p.id=NEW.floor_plan_id AND p.community_id=NEW.community_id
      AND p.active=1 AND c.active=1)
BEGIN
    SELECT RAISE(ABORT, 'Active offer requires an active floor plan and community');
END;

CREATE TRIGGER active_community_amenity_parent_insert BEFORE INSERT ON community_amenities
WHEN NEW.active=1 AND NOT EXISTS (
    SELECT 1 FROM communities WHERE id=NEW.community_id AND active=1)
BEGIN
    SELECT RAISE(ABORT, 'Active amenity requires an active community');
END;

CREATE TRIGGER active_community_amenity_parent_update BEFORE UPDATE ON community_amenities
WHEN NEW.active=1 AND NOT EXISTS (
    SELECT 1 FROM communities WHERE id=NEW.community_id AND active=1)
BEGIN
    SELECT RAISE(ABORT, 'Active amenity requires an active community');
END;

CREATE TRIGGER active_floor_amenity_parent_insert BEFORE INSERT ON floor_plan_amenities
WHEN NEW.active=1 AND NOT EXISTS (
    SELECT 1 FROM floor_plans p JOIN communities c ON c.id=p.community_id
    WHERE p.id=NEW.floor_plan_id AND p.community_id=NEW.community_id
      AND p.active=1 AND c.active=1)
BEGIN
    SELECT RAISE(ABORT, 'Active amenity requires an active floor plan and community');
END;

CREATE TRIGGER active_floor_amenity_parent_update BEFORE UPDATE ON floor_plan_amenities
WHEN NEW.active=1 AND NOT EXISTS (
    SELECT 1 FROM floor_plans p JOIN communities c ON c.id=p.community_id
    WHERE p.id=NEW.floor_plan_id AND p.community_id=NEW.community_id
      AND p.active=1 AND c.active=1)
BEGIN
    SELECT RAISE(ABORT, 'Active amenity requires an active floor plan and community');
END;

CREATE TRIGGER active_fee_parent_insert BEFORE INSERT ON fee_items
WHEN NEW.active=1 AND NOT (
    (NEW.owner_community_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM communities WHERE id=NEW.owner_community_id AND active=1))
    OR (NEW.floor_plan_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM floor_plans p JOIN communities c ON c.id=p.community_id
        WHERE p.id=NEW.floor_plan_id AND p.active=1 AND c.active=1))
    OR (NEW.rental_offer_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM rental_offers o JOIN floor_plans p ON p.id=o.floor_plan_id
        JOIN communities c ON c.id=p.community_id
        WHERE o.id=NEW.rental_offer_id AND o.active=1 AND p.active=1 AND c.active=1)))
BEGIN
    SELECT RAISE(ABORT, 'Active fee requires an active owner hierarchy');
END;

CREATE TRIGGER active_fee_parent_update BEFORE UPDATE ON fee_items
WHEN NEW.active=1 AND NOT (
    (NEW.owner_community_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM communities WHERE id=NEW.owner_community_id AND active=1))
    OR (NEW.floor_plan_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM floor_plans p JOIN communities c ON c.id=p.community_id
        WHERE p.id=NEW.floor_plan_id AND p.active=1 AND c.active=1))
    OR (NEW.rental_offer_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM rental_offers o JOIN floor_plans p ON p.id=o.floor_plan_id
        JOIN communities c ON c.id=p.community_id
        WHERE o.id=NEW.rental_offer_id AND o.active=1 AND p.active=1 AND c.active=1)))
BEGIN
    SELECT RAISE(ABORT, 'Active fee requires an active owner hierarchy');
END;

-- Parent deactivation must use the repository's child-first operations.
CREATE TRIGGER deactivate_community_with_active_children BEFORE UPDATE OF active ON communities
WHEN OLD.active=1 AND NEW.active=0 AND (
    EXISTS (SELECT 1 FROM floor_plans WHERE community_id=OLD.id AND active=1)
    OR EXISTS (SELECT 1 FROM rental_offers WHERE community_id=OLD.id AND active=1)
    OR EXISTS (SELECT 1 FROM fee_items WHERE community_id=OLD.id AND active=1)
    OR EXISTS (SELECT 1 FROM community_amenities WHERE community_id=OLD.id AND active=1)
    OR EXISTS (SELECT 1 FROM floor_plan_amenities WHERE community_id=OLD.id AND active=1))
BEGIN
    SELECT RAISE(ABORT, 'Deactivate community children first');
END;

CREATE TRIGGER deactivate_floor_with_active_children BEFORE UPDATE OF active ON floor_plans
WHEN OLD.active=1 AND NEW.active=0 AND (
    EXISTS (SELECT 1 FROM rental_offers WHERE floor_plan_id=OLD.id AND active=1)
    OR EXISTS (SELECT 1 FROM fee_items WHERE floor_plan_id=OLD.id AND active=1)
    OR EXISTS (SELECT 1 FROM floor_plan_amenities WHERE floor_plan_id=OLD.id AND active=1))
BEGIN
    SELECT RAISE(ABORT, 'Deactivate floor-plan children first');
END;

CREATE TRIGGER deactivate_offer_with_active_fees BEFORE UPDATE OF active ON rental_offers
WHEN OLD.active=1 AND NEW.active=0 AND EXISTS (
    SELECT 1 FROM fee_items WHERE rental_offer_id=OLD.id AND active=1)
BEGIN
    SELECT RAISE(ABORT, 'Deactivate offer fees first');
END;

-- Validate any rows that predate these triggers.
UPDATE floor_plans SET active=active;
UPDATE rental_offers SET active=active;
UPDATE community_amenities SET active=active;
UPDATE floor_plan_amenities SET active=active;
UPDATE fee_items SET active=active;
