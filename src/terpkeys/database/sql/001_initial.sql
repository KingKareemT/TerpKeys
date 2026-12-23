-- Real facts are entered and reviewed manually. Demo children inherit their
-- community classification. All review timestamps are UTC to whole seconds.
CREATE TABLE communities (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    slug TEXT NOT NULL CHECK (length(trim(slug)) > 0) UNIQUE,
    is_demo INTEGER NOT NULL CHECK (is_demo IN (0, 1)),
    official_origin TEXT CHECK (official_origin IS NULL OR
        ((official_origin LIKE 'https://_%' OR official_origin LIKE 'http://_%')
         AND substr(official_origin, instr(official_origin, '://') + 3) NOT GLOB '*[/?#@ ]*')),
    address TEXT,
    leasing_phone TEXT,
    leasing_notes TEXT,
    latitude REAL CHECK (latitude BETWEEN -90 AND 90),
    longitude REAL CHECK (longitude BETWEEN -180 AND 180),
    distance_miles REAL CHECK (distance_miles >= 0),
    geographic_provenance TEXT,
    active INTEGER NOT NULL DEFAULT 0 CHECK (active IN (0, 1)),
    approved_by TEXT CHECK (approved_by IS NULL OR length(trim(approved_by)) > 0),
    approved_at TEXT CHECK (approved_at IS NULL OR (length(approved_at) = 20 AND strftime('%Y-%m-%dT%H:%M:%SZ', approved_at, '+0 seconds') IS approved_at)),
    evidence_id INTEGER,
    evidence_kind TEXT GENERATED ALWAYS AS ('community') VIRTUAL,
    evidence_key TEXT GENERATED ALWAYS AS (id) VIRTUAL,
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_at IS NULL OR evidence_id IS NOT NULL),
    FOREIGN KEY (evidence_id, id, evidence_kind, evidence_key)
        REFERENCES field_evidence(id, community_id, subject_kind, subject_key),
    CHECK ((latitude IS NULL) = (longitude IS NULL)),
    CHECK ((latitude IS NULL AND distance_miles IS NULL) OR
        (geographic_provenance IS NOT NULL AND length(trim(geographic_provenance)) > 0)),
    CHECK (is_demo = 0 OR official_origin IS NULL),
    CHECK (active = 0 OR is_demo = 1 OR approved_at IS NOT NULL),
    UNIQUE (id, official_origin)
) STRICT;

CREATE TRIGGER keep_community_classification BEFORE UPDATE OF is_demo ON communities
WHEN OLD.is_demo <> NEW.is_demo BEGIN
    SELECT RAISE(ABORT, 'Demo classification is permanent');
END;

-- An owner manually confirms the origin belongs to this property. The FK and
-- path boundary prevent a different community or lookalike host supplying facts.
CREATE TABLE source_pages (
    id INTEGER PRIMARY KEY,
    community_id INTEGER NOT NULL REFERENCES communities(id),
    official_origin TEXT NOT NULL,
    url TEXT NOT NULL CHECK (url = official_origin OR
        substr(url, 1, length(official_origin) + 1) = official_origin || '/'),
    checked_by TEXT NOT NULL CHECK (length(trim(checked_by)) > 0),
    checked_at TEXT CHECK (checked_at IS NULL OR (length(checked_at) = 20 AND strftime('%Y-%m-%dT%H:%M:%SZ', checked_at, '+0 seconds') IS checked_at)) NOT NULL,
    UNIQUE (id, community_id),
    UNIQUE (community_id, url, checked_at),
    FOREIGN KEY (community_id, official_origin) REFERENCES communities(id, official_origin)
) STRICT;

CREATE TABLE field_evidence (
    id INTEGER PRIMARY KEY,
    community_id INTEGER NOT NULL REFERENCES communities(id),
    source_page_id INTEGER NOT NULL,
    subject_kind TEXT NOT NULL CHECK (subject_kind IN ('community', 'floor_plan', 'rental_offer', 'fee_item', 'community_amenity', 'floor_plan_amenity')),
    subject_key TEXT NOT NULL CHECK (length(trim(subject_key)) > 0),
    field_name TEXT NOT NULL CHECK (length(trim(field_name)) > 0),
    supporting_text TEXT NOT NULL CHECK (length(trim(supporting_text)) > 0),
    verified_by TEXT NOT NULL CHECK (length(trim(verified_by)) > 0),
    verified_at TEXT CHECK (verified_at IS NULL OR (length(verified_at) = 20 AND strftime('%Y-%m-%dT%H:%M:%SZ', verified_at, '+0 seconds') IS verified_at)) NOT NULL,
    UNIQUE (id, community_id, subject_kind, subject_key),
    UNIQUE (id, community_id, subject_kind, subject_key, field_name),
    FOREIGN KEY (source_page_id, community_id) REFERENCES source_pages(id, community_id)
) STRICT;

CREATE TRIGGER evidence_after_source_check BEFORE INSERT ON field_evidence
WHEN NEW.verified_at < (SELECT checked_at FROM source_pages WHERE id = NEW.source_page_id)
BEGIN
    SELECT RAISE(ABORT, 'Evidence verification precedes source check');
END;

CREATE TRIGGER preserve_observation BEFORE UPDATE ON source_pages BEGIN
    SELECT RAISE(ABORT, 'Insert a new source observation for a recheck');
END;

CREATE TRIGGER preserve_evidence BEFORE UPDATE ON field_evidence BEGIN
    SELECT RAISE(ABORT, 'Insert new evidence for a correction');
END;

CREATE TABLE floor_plans (
    id INTEGER PRIMARY KEY,
    community_id INTEGER NOT NULL REFERENCES communities(id),
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    bedrooms INTEGER CHECK (bedrooms >= 0),
    -- 1 unit = 0.5 bathrooms. NULL means unknown.
    bathroom_half_units INTEGER CHECK (bathroom_half_units >= 0),
    square_feet INTEGER CHECK (square_feet > 0),
    availability TEXT,
    active INTEGER NOT NULL DEFAULT 0 CHECK (active IN (0, 1)),
    approved_by TEXT CHECK (approved_by IS NULL OR length(trim(approved_by)) > 0),
    approved_at TEXT CHECK (approved_at IS NULL OR (length(approved_at) = 20 AND strftime('%Y-%m-%dT%H:%M:%SZ', approved_at, '+0 seconds') IS approved_at)),
    evidence_id INTEGER,
    evidence_kind TEXT GENERATED ALWAYS AS ('floor_plan') VIRTUAL,
    evidence_key TEXT GENERATED ALWAYS AS (id) VIRTUAL,
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_at IS NULL OR evidence_id IS NOT NULL),
    FOREIGN KEY (evidence_id, community_id, evidence_kind, evidence_key)
        REFERENCES field_evidence(id, community_id, subject_kind, subject_key),
    UNIQUE (community_id, name),
    UNIQUE (id, community_id)
) STRICT;

CREATE TABLE rental_offers (
    id INTEGER PRIMARY KEY,
    community_id INTEGER NOT NULL REFERENCES communities(id),
    floor_plan_id INTEGER NOT NULL,
    lease_context TEXT,
    pricing_basis TEXT NOT NULL CHECK (pricing_basis IN ('per_bedroom', 'per_person', 'whole_unit')),
    advertised_cents ANY CHECK (advertised_cents IS NULL OR (typeof(advertised_cents) = 'integer' AND advertised_cents > 0)),
    qualifier TEXT NOT NULL CHECK (qualifier IN ('fixed', 'starting', 'other', 'unknown')),
    price_status TEXT NOT NULL CHECK (price_status IN ('published_fixed', 'published_starting', 'stale', 'not_published', 'verification_unavailable', 'conflicting', 'demo')),
    fees_review TEXT NOT NULL DEFAULT 'unknown' CHECK (fees_review IN ('unknown', 'complete')),
    fees_review_evidence_id INTEGER,
    fees_field TEXT GENERATED ALWAYS AS ('mandatory_fee_review') VIRTUAL,
    price_field TEXT GENERATED ALWAYS AS ('price_terms') VIRTUAL,
    active INTEGER NOT NULL DEFAULT 0 CHECK (active IN (0, 1)),
    approved_by TEXT CHECK (approved_by IS NULL OR length(trim(approved_by)) > 0),
    approved_at TEXT CHECK (approved_at IS NULL OR (length(approved_at) = 20 AND strftime('%Y-%m-%dT%H:%M:%SZ', approved_at, '+0 seconds') IS approved_at)),
    evidence_id INTEGER,
    evidence_kind TEXT GENERATED ALWAYS AS ('rental_offer') VIRTUAL,
    evidence_key TEXT GENERATED ALWAYS AS (id) VIRTUAL,
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_at IS NULL OR evidence_id IS NOT NULL),
    FOREIGN KEY (evidence_id, community_id, evidence_kind, evidence_key)
        REFERENCES field_evidence(id, community_id, subject_kind, subject_key),
    CHECK (price_status NOT IN ('published_fixed','published_starting') OR advertised_cents IS NOT NULL),
    CHECK (price_status <> 'published_fixed' OR qualifier = 'fixed'),
    CHECK (price_status <> 'published_fixed' OR
           (lease_context IS NOT NULL AND length(trim(lease_context)) > 0)),
    CHECK (price_status <> 'published_starting' OR qualifier = 'starting'),
    CHECK (price_status NOT IN ('not_published','verification_unavailable','conflicting') OR
        (advertised_cents IS NULL AND qualifier = 'unknown')),
    CHECK (price_status IN ('demo','verification_unavailable') OR evidence_id IS NOT NULL),
    CHECK ((fees_review = 'complete') = (fees_review_evidence_id IS NOT NULL)),
    FOREIGN KEY (fees_review_evidence_id, community_id, evidence_kind, evidence_key, fees_field)
        REFERENCES field_evidence(id, community_id, subject_kind, subject_key, field_name),
    FOREIGN KEY (evidence_id, community_id, evidence_kind, evidence_key, price_field)
        REFERENCES field_evidence(id, community_id, subject_kind, subject_key, field_name),
    UNIQUE (id, community_id),
    FOREIGN KEY (floor_plan_id, community_id) REFERENCES floor_plans(id, community_id)
) STRICT;

CREATE TABLE fee_items (
    id INTEGER PRIMARY KEY,
    community_id INTEGER NOT NULL REFERENCES communities(id),
    -- community_id identifies provenance for every fee. Only one owner applies.
    owner_community_id INTEGER REFERENCES communities(id),
    floor_plan_id INTEGER,
    rental_offer_id INTEGER,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    amount_cents ANY CHECK (amount_cents IS NULL OR (typeof(amount_cents) = 'integer' AND amount_cents > 0)),
    frequency TEXT NOT NULL CHECK (frequency IN ('monthly', 'one_time', 'annual', 'other', 'unknown')),
    scope TEXT NOT NULL CHECK (scope IN ('per_person', 'per_bedroom', 'per_unit', 'unknown')),
    mandatory_status TEXT NOT NULL CHECK (mandatory_status IN ('mandatory', 'optional', 'unknown')),
    inclusion TEXT NOT NULL CHECK (inclusion IN ('included', 'additional', 'unknown')),
    applicability TEXT NOT NULL CHECK (applicability IN ('applicable', 'not_applicable', 'unknown')),
    payer TEXT NOT NULL CHECK (payer IN ('leaseholder', 'specified_share', 'whole_unit', 'unknown')),
    quantity ANY CHECK (quantity IS NULL OR (typeof(quantity) = 'integer' AND quantity > 0)),
    -- Exact fraction, retained only when the official terms specify a share.
    share_numerator ANY CHECK (share_numerator IS NULL OR (typeof(share_numerator) = 'integer' AND share_numerator > 0)),
    share_denominator ANY CHECK (share_denominator IS NULL OR (typeof(share_denominator) = 'integer' AND share_denominator > 0)),
    active INTEGER NOT NULL DEFAULT 0 CHECK (active IN (0, 1)),
    approved_by TEXT CHECK (approved_by IS NULL OR length(trim(approved_by)) > 0),
    approved_at TEXT CHECK (approved_at IS NULL OR (length(approved_at) = 20 AND strftime('%Y-%m-%dT%H:%M:%SZ', approved_at, '+0 seconds') IS approved_at)),
    evidence_id INTEGER,
    evidence_kind TEXT GENERATED ALWAYS AS ('fee_item') VIRTUAL,
    terms_field TEXT GENERATED ALWAYS AS ('fee_terms') VIRTUAL,
    evidence_key TEXT GENERATED ALWAYS AS (id) VIRTUAL,
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_at IS NULL OR evidence_id IS NOT NULL),
    FOREIGN KEY (evidence_id, community_id, evidence_kind, evidence_key)
        REFERENCES field_evidence(id, community_id, subject_kind, subject_key),
    CHECK ((owner_community_id IS NOT NULL) + (floor_plan_id IS NOT NULL) + (rental_offer_id IS NOT NULL) = 1),
    CHECK (owner_community_id IS NULL OR owner_community_id = community_id),
    CHECK ((share_numerator IS NOT NULL) = (payer = 'specified_share')),
    CHECK ((share_denominator IS NOT NULL) = (payer = 'specified_share')),
    CHECK (share_numerator <= share_denominator),
    CHECK (payer = 'unknown' OR (evidence_id IS NOT NULL AND scope <> 'unknown')),
    CHECK (payer <> 'whole_unit' OR scope = 'per_unit'),
    FOREIGN KEY (evidence_id, community_id, evidence_kind, evidence_key, terms_field)
        REFERENCES field_evidence(id, community_id, subject_kind, subject_key, field_name),
    CHECK (quantity IS NULL OR (payer <> 'unknown' AND applicability = 'applicable')),
    CHECK (applicability = 'unknown' OR evidence_id IS NOT NULL),
    FOREIGN KEY (floor_plan_id, community_id) REFERENCES floor_plans(id, community_id),
    FOREIGN KEY (rental_offer_id, community_id) REFERENCES rental_offers(id, community_id)
) STRICT;

CREATE TABLE amenities (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL CHECK (length(trim(code)) > 0) UNIQUE,
    label TEXT NOT NULL CHECK (length(trim(label)) > 0)
) STRICT;

-- Missing relationships and explicit unknown observations both mean unknown.
CREATE TABLE community_amenities (
    community_id INTEGER NOT NULL REFERENCES communities(id),
    amenity_id INTEGER NOT NULL REFERENCES amenities(id),
    presence TEXT NOT NULL CHECK (presence IN ('present', 'absent', 'unknown')),
    active INTEGER NOT NULL DEFAULT 0 CHECK (active IN (0, 1)),
    approved_by TEXT CHECK (approved_by IS NULL OR length(trim(approved_by)) > 0),
    approved_at TEXT CHECK (approved_at IS NULL OR (length(approved_at) = 20 AND strftime('%Y-%m-%dT%H:%M:%SZ', approved_at, '+0 seconds') IS approved_at)),
    evidence_id INTEGER,
    evidence_kind TEXT GENERATED ALWAYS AS ('community_amenity') VIRTUAL,
    evidence_key TEXT GENERATED ALWAYS AS (community_id || ':' || amenity_id) VIRTUAL,
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_at IS NULL OR evidence_id IS NOT NULL),
    FOREIGN KEY (evidence_id, community_id, evidence_kind, evidence_key)
        REFERENCES field_evidence(id, community_id, subject_kind, subject_key),
    PRIMARY KEY (community_id, amenity_id)
) STRICT;

-- Missing relationships and explicit unknown observations both mean unknown.
CREATE TABLE floor_plan_amenities (
    community_id INTEGER NOT NULL REFERENCES communities(id),
    floor_plan_id INTEGER NOT NULL,
    amenity_id INTEGER NOT NULL REFERENCES amenities(id),
    presence TEXT NOT NULL CHECK (presence IN ('present', 'absent', 'unknown')),
    active INTEGER NOT NULL DEFAULT 0 CHECK (active IN (0, 1)),
    approved_by TEXT CHECK (approved_by IS NULL OR length(trim(approved_by)) > 0),
    approved_at TEXT CHECK (approved_at IS NULL OR (length(approved_at) = 20 AND strftime('%Y-%m-%dT%H:%M:%SZ', approved_at, '+0 seconds') IS approved_at)),
    evidence_id INTEGER,
    evidence_kind TEXT GENERATED ALWAYS AS ('floor_plan_amenity') VIRTUAL,
    evidence_key TEXT GENERATED ALWAYS AS (floor_plan_id || ':' || amenity_id) VIRTUAL,
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_at IS NULL OR evidence_id IS NOT NULL),
    FOREIGN KEY (evidence_id, community_id, evidence_kind, evidence_key)
        REFERENCES field_evidence(id, community_id, subject_kind, subject_key),
    FOREIGN KEY (floor_plan_id, community_id) REFERENCES floor_plans(id, community_id),
    PRIMARY KEY (floor_plan_id, amenity_id)
) STRICT;

CREATE TRIGGER validate_floor_plans_insert BEFORE INSERT ON floor_plans
WHEN (SELECT is_demo FROM communities WHERE id = NEW.community_id) = 0
     AND NEW.active = 1 AND NEW.approved_at IS NULL
BEGIN
    SELECT RAISE(ABORT, 'Invalid activation or demo classification');
END;

CREATE TRIGGER validate_floor_plans_update BEFORE UPDATE ON floor_plans
WHEN (SELECT is_demo FROM communities WHERE id = NEW.community_id) = 0
     AND NEW.active = 1 AND NEW.approved_at IS NULL
BEGIN
    SELECT RAISE(ABORT, 'Invalid activation or demo classification');
END;

CREATE TRIGGER validate_rental_offers_insert BEFORE INSERT ON rental_offers
WHEN (SELECT is_demo FROM communities WHERE id = NEW.community_id) = 0
     AND NEW.active = 1 AND NEW.approved_at IS NULL
     OR (NEW.price_status = 'demo') <> (SELECT is_demo FROM communities WHERE id = NEW.community_id)
BEGIN
    SELECT RAISE(ABORT, 'Invalid activation or demo classification');
END;

CREATE TRIGGER validate_rental_offers_update BEFORE UPDATE ON rental_offers
WHEN (SELECT is_demo FROM communities WHERE id = NEW.community_id) = 0
     AND NEW.active = 1 AND NEW.approved_at IS NULL
     OR (NEW.price_status = 'demo') <> (SELECT is_demo FROM communities WHERE id = NEW.community_id)
BEGIN
    SELECT RAISE(ABORT, 'Invalid activation or demo classification');
END;

CREATE TRIGGER validate_fee_items_insert BEFORE INSERT ON fee_items
WHEN (SELECT is_demo FROM communities WHERE id = NEW.community_id) = 0
     AND NEW.active = 1 AND NEW.approved_at IS NULL
BEGIN
    SELECT RAISE(ABORT, 'Invalid activation or demo classification');
END;

CREATE TRIGGER validate_fee_items_update BEFORE UPDATE ON fee_items
WHEN (SELECT is_demo FROM communities WHERE id = NEW.community_id) = 0
     AND NEW.active = 1 AND NEW.approved_at IS NULL
BEGIN
    SELECT RAISE(ABORT, 'Invalid activation or demo classification');
END;

CREATE TRIGGER validate_community_amenities_insert BEFORE INSERT ON community_amenities
WHEN (SELECT is_demo FROM communities WHERE id = NEW.community_id) = 0
     AND NEW.active = 1 AND NEW.approved_at IS NULL
BEGIN
    SELECT RAISE(ABORT, 'Invalid activation or demo classification');
END;

CREATE TRIGGER validate_community_amenities_update BEFORE UPDATE ON community_amenities
WHEN (SELECT is_demo FROM communities WHERE id = NEW.community_id) = 0
     AND NEW.active = 1 AND NEW.approved_at IS NULL
BEGIN
    SELECT RAISE(ABORT, 'Invalid activation or demo classification');
END;

CREATE TRIGGER validate_floor_plan_amenities_insert BEFORE INSERT ON floor_plan_amenities
WHEN (SELECT is_demo FROM communities WHERE id = NEW.community_id) = 0
     AND NEW.active = 1 AND NEW.approved_at IS NULL
BEGIN
    SELECT RAISE(ABORT, 'Invalid activation or demo classification');
END;

CREATE TRIGGER validate_floor_plan_amenities_update BEFORE UPDATE ON floor_plan_amenities
WHEN (SELECT is_demo FROM communities WHERE id = NEW.community_id) = 0
     AND NEW.active = 1 AND NEW.approved_at IS NULL
BEGIN
    SELECT RAISE(ABORT, 'Invalid activation or demo classification');
END;

CREATE INDEX idx_plans_active ON floor_plans(community_id, active);
CREATE INDEX idx_offers_active ON rental_offers(floor_plan_id, active);
CREATE INDEX idx_fee_community ON fee_items(owner_community_id);
CREATE INDEX idx_fee_plan ON fee_items(floor_plan_id);
CREATE INDEX idx_fee_offer ON fee_items(rental_offer_id);
CREATE INDEX idx_evidence_source ON field_evidence(source_page_id);
CREATE INDEX idx_evidence_subject ON field_evidence(community_id, subject_kind, subject_key, field_name);

-- A correction to reviewed terms requires a new observation or a return to draft.
CREATE TRIGGER recheck_price_terms BEFORE UPDATE ON rental_offers
WHEN OLD.evidence_id IS NOT NULL AND NEW.evidence_id IS OLD.evidence_id
 AND ((NEW.floor_plan_id, NEW.lease_context, NEW.pricing_basis, NEW.advertised_cents, NEW.qualifier)
     IS NOT (OLD.floor_plan_id, OLD.lease_context, OLD.pricing_basis, OLD.advertised_cents, OLD.qualifier)
     OR (NEW.price_status <> OLD.price_status AND NEW.price_status <> 'stale'))
BEGIN
    SELECT RAISE(ABORT, 'Changed price terms require fresh evidence');
END;

CREATE TRIGGER recheck_fee_terms BEFORE UPDATE ON fee_items
WHEN OLD.evidence_id IS NOT NULL AND NEW.evidence_id IS OLD.evidence_id
 AND (NEW.owner_community_id, NEW.floor_plan_id, NEW.rental_offer_id, NEW.name,
      NEW.amount_cents, NEW.frequency, NEW.scope, NEW.mandatory_status, NEW.inclusion,
      NEW.applicability, NEW.payer, NEW.quantity, NEW.share_numerator, NEW.share_denominator)
     IS NOT (OLD.owner_community_id, OLD.floor_plan_id, OLD.rental_offer_id, OLD.name,
      OLD.amount_cents, OLD.frequency, OLD.scope, OLD.mandatory_status, OLD.inclusion,
      OLD.applicability, OLD.payer, OLD.quantity, OLD.share_numerator, OLD.share_denominator)
BEGIN
    SELECT RAISE(ABORT, 'Changed fee terms require fresh evidence');
END;
