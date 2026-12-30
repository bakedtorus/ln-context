"""Broker-owned tables; no knowledge of session or node tables."""

STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS mpmc_identity (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        version INTEGER NOT NULL, broker_id TEXT NOT NULL,
        max_messages INTEGER NOT NULL, max_payload_bytes INTEGER NOT NULL,
        max_pending_per_address INTEGER NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS mpmc_address (
        address_id TEXT PRIMARY KEY, state TEXT NOT NULL CHECK(state IN ('active','retired')),
        next_seq INTEGER NOT NULL CHECK(next_seq > 0))""",
    """CREATE TABLE IF NOT EXISTS mpmc_message (
        message_id TEXT PRIMARY KEY, sender_id TEXT NOT NULL REFERENCES mpmc_address(address_id),
        request_id TEXT NOT NULL, request_digest TEXT NOT NULL, kind TEXT NOT NULL,
        payload_state TEXT NOT NULL CHECK(payload_state IN ('retained','reclaimed')),
        payload TEXT, payload_bytes INTEGER NOT NULL,
        UNIQUE(sender_id,request_id))""",
    """CREATE TABLE IF NOT EXISTS mpmc_delivery (
        delivery_id TEXT PRIMARY KEY, message_id TEXT NOT NULL REFERENCES mpmc_message(message_id),
        recipient_id TEXT NOT NULL REFERENCES mpmc_address(address_id), queue_id TEXT NOT NULL,
        queue_seq INTEGER NOT NULL, state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
        UNIQUE(message_id,recipient_id), UNIQUE(queue_id,queue_seq))""",
    "CREATE INDEX IF NOT EXISTS mpmc_delivery_pending ON mpmc_delivery(recipient_id,state)",
    # whether a queue holds unsettled work, without reading its settled past. A reader's condition must
    # repeat this WHERE term as it stands here, or SQLite does not take the index.
    "CREATE INDEX IF NOT EXISTS mpmc_delivery_queue_unsettled ON mpmc_delivery(queue_id,state) "
    "WHERE state NOT IN ('acknowledged','skipped','dead_letter')",
)

# Version 1 publication rows remain intact. Version 1 readers refuse version 2.
CLAIM_MIGRATION = (
    "ALTER TABLE mpmc_delivery ADD COLUMN claim_id TEXT",
    "ALTER TABLE mpmc_delivery ADD COLUMN owner_epoch INTEGER",
    "ALTER TABLE mpmc_delivery ADD COLUMN claim_deadline REAL",
    "ALTER TABLE mpmc_delivery ADD COLUMN available_at REAL",
    "ALTER TABLE mpmc_delivery ADD COLUMN failure_reason TEXT",
    """CREATE TABLE mpmc_owner (
        queue_id TEXT PRIMARY KEY REFERENCES mpmc_address(address_id),
        epoch INTEGER NOT NULL, lifetime TEXT NOT NULL,
        max_attempts INTEGER NOT NULL, backoff REAL NOT NULL, claim_timeout REAL NOT NULL)""",
    "UPDATE mpmc_identity SET version=2 WHERE singleton=1",
)

# Version 5: the header records the request's first_sent_at. Rows written before it get
# the opening time, so their identity lives one more retention window from the upgrade. The opening
# time is bound by the caller as the single parameter of the UPDATE.
FIRST_SENT_MIGRATION = (
    "ALTER TABLE mpmc_message ADD COLUMN first_sent_at REAL",
)
FIRST_SENT_BACKFILL = "UPDATE mpmc_message SET first_sent_at=? WHERE first_sent_at IS NULL"
