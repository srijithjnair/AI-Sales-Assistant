"""SQLite persistence for BrightBench CRM leads and follow-up drafts."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


DB_PATH = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "crm.sqlite3"
)

VALID_STATUSES = {
    "New",
    "Approved",
    "Rejected",
    "Won",
    "Lost",
}


@contextmanager
def db_connection():
    """Provide one SQLite connection with consistent transaction handling."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _has_unique_column(
    connection: sqlite3.Connection,
    table_name: str,
    column_name: str,
) -> bool:
    """Return True when a single-column unique index exists for a column."""
    indexes = connection.execute(
        f"PRAGMA index_list({table_name})"
    ).fetchall()

    for index in indexes:
        if not index["unique"]:
            continue

        index_columns = connection.execute(
            f"PRAGMA index_info({index['name']})"
        ).fetchall()

        if [row["name"] for row in index_columns] == [column_name]:
            return True

    return False


def migrate_leads_table(connection: sqlite3.Connection) -> None:
    """Rebuild an older leads table into the current schema, preserving data."""
    columns = {
        row["name"]: dict(row)
        for row in connection.execute("PRAGMA table_info(leads)")
    }

    if not columns:
        raise RuntimeError("The CRM leads table does not exist.")

    required_source_columns = {"lead_id", "customer_name"}
    missing_required = required_source_columns - columns.keys()

    if missing_required:
        raise RuntimeError(
            "Unsupported CRM database schema. Missing required columns: "
            f"{sorted(missing_required)}"
        )

    expected_columns = {
        "lead_id",
        "workflow_thread_id",
        "customer_name",
        "email",
        "company",
        "enquiry_message",
        "enquiry_json",
        "quote_reference",
        "quotation_total",
        "quotation_json",
        "lead_score",
        "status",
        "approval_notes",
        "followup_date",
        "created_at",
        "updated_at",
    }

    quotation_columns = {
        "quote_reference",
        "quotation_total",
        "quotation_json",
    }

    table_sql_row = connection.execute(
        """
        SELECT sql
        FROM sqlite_master
        WHERE type = 'table' AND name = 'leads'
        """
    ).fetchone()

    table_sql = table_sql_row["sql"] if table_sql_row else ""

    legacy_status_constraint = (
        "'Quoted'" in table_sql
        and "'Approved'" not in table_sql
    )

    migration_required = (
    # Rebuild the table if its status constraint still uses Quoted.
        legacy_status_constraint

        # Check for missing or incorrectly defined columns.
        or not expected_columns.issubset(columns)
        or not columns.get("lead_id", {}).get("pk")
        or not columns.get("customer_name", {}).get("notnull")
        or not columns.get("enquiry_message", {}).get("notnull")

        # Quotation columns must allow NULL.
        or any(
            columns.get(name, {}).get("notnull")
            for name in quotation_columns
        )

        # Ensure quote_reference has a unique constraint.
        or not _has_unique_column(
            connection,
            "leads",
            "quote_reference",
        )
    )

    if not migration_required:
        return

        

    # SQLite only allows foreign-key enforcement to be toggled outside a
    # transaction. Commit any DDL already performed by initialize_database.
    foreign_keys_enabled = connection.execute(
        "PRAGMA foreign_keys"
    ).fetchone()[0]
    connection.commit()
    connection.execute("PRAGMA foreign_keys = OFF")

    def source_column(name: str, default_sql: str) -> str:
        # Column names and defaults passed here are fixed by this function.
        return name if name in columns else default_sql

    try:
        connection.execute("BEGIN")

        connection.execute(
            """
            CREATE TABLE leads_new (
                lead_id TEXT PRIMARY KEY,
                workflow_thread_id TEXT,
                customer_name TEXT NOT NULL,
                email TEXT,
                company TEXT,
                enquiry_message TEXT NOT NULL DEFAULT '',
                enquiry_json TEXT,
                quote_reference TEXT UNIQUE,
                quotation_total TEXT,
                quotation_json TEXT,
                lead_score INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'New'
                    CHECK (
                        status IN (
                            'New',
                            'Approved',
                            'Rejected',
                            'Won',
                            'Lost'
                        )
                    ),
                approval_notes TEXT,
                followup_date TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )

        connection.execute(
            f"""
            INSERT INTO leads_new (
                lead_id,
                workflow_thread_id,
                customer_name,
                email,
                company,
                enquiry_message,
                enquiry_json,
                quote_reference,
                quotation_total,
                quotation_json,
                lead_score,
                status,
                approval_notes,
                followup_date,
                created_at,
                updated_at
            )
            SELECT
                lead_id,
                {source_column('workflow_thread_id', 'NULL')},
                customer_name,
                {source_column('email', 'NULL')},
                {source_column('company', 'NULL')},
                {source_column('enquiry_message', "''")},
                {source_column('enquiry_json', 'NULL')},
                {source_column('quote_reference', 'NULL')},
                {source_column('quotation_total', 'NULL')},
                {source_column('quotation_json', 'NULL')},
                {source_column('lead_score', '0')},
                CASE
                    WHEN {source_column('status', "'New'")} = 'Quoted'
                    THEN 'Approved'
                    ELSE {source_column('status', "'New'")}
                END,
                {source_column('approval_notes', 'NULL')},
                {source_column('followup_date', 'NULL')},
                {source_column('created_at', 'CURRENT_TIMESTAMP')},
                {source_column('updated_at', 'CURRENT_TIMESTAMP')}
            FROM leads
            """
        )

        connection.execute("DROP TABLE leads")
        connection.execute("ALTER TABLE leads_new RENAME TO leads")

        # Do not commit a migration that leaves follow-up rows orphaned.
        foreign_key_errors = connection.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()
        if foreign_key_errors:
            raise RuntimeError(
                "CRM migration would leave invalid foreign-key references."
            )

        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.execute(
            "PRAGMA foreign_keys = "
            + ("ON" if foreign_keys_enabled else "OFF")
        )


def initialize_database() -> None:
    """Create CRM tables and indexes, migrating an older leads table if needed."""
    with db_connection() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS leads (
                lead_id TEXT PRIMARY KEY,
                workflow_thread_id TEXT,
                customer_name TEXT NOT NULL,
                email TEXT,
                company TEXT,
                enquiry_message TEXT NOT NULL,
                enquiry_json TEXT,
                quote_reference TEXT UNIQUE,
                quotation_total TEXT,
                quotation_json TEXT,
                lead_score INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'New'
                    CHECK (
                        status IN (
                            'New',
                            'Approved',
                            'Rejected',
                            'Won',
                            'Lost'
                        )
                    ),
                approval_notes TEXT,
                followup_date TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )

        migrate_leads_table(connection)

        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS followup_drafts (
                draft_id TEXT PRIMARY KEY,
                lead_id TEXT NOT NULL,
                channel TEXT NOT NULL DEFAULT 'email',
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Draft',
                created_at TEXT NOT NULL,
                FOREIGN KEY (lead_id)
                    REFERENCES leads(lead_id)
                    ON DELETE CASCADE
            )
            """
        )

        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS
            idx_leads_workflow_thread_id
            ON leads(workflow_thread_id)
            """
        )


def _row_to_dict(row: sqlite3.Row | None) -> dict | None:
    """Convert a database row into the dictionary shape used by CRM callers."""
    if row is None:
        return None

    lead = dict(row)
    # Retain the legacy SQLite column without exposing it
    # as an active CRM field.
    lead.pop("followup_date", None)
    quotation_json = lead.pop("quotation_json", None)
    enquiry_json = lead.pop("enquiry_json", None)

    lead["quotation"] = (
        json.loads(quotation_json)
        if quotation_json
        else None
    )
    lead["enquiry"] = (
        json.loads(enquiry_json)
        if enquiry_json
        else None
    )

    return lead


def create_lead(
    customer_name,
    email,
    company,
    workflow_thread_id,
    enquiry_message,
) -> dict:
    """Create a lead once per workflow thread, or return the existing lead."""

    if not isinstance(customer_name, str) or not customer_name.strip():
        raise ValueError("Customer name is required.")

    if (
        not isinstance(workflow_thread_id, str)
        or not workflow_thread_id.strip()
    ):
        raise ValueError("Workflow thread ID is required.")

    if not isinstance(enquiry_message, str) or not enquiry_message.strip():
        raise ValueError("Enquiry message is required.")

    now = datetime.now(timezone.utc).isoformat()
    lead_id = uuid4().hex

    with db_connection() as connection:
        connection.execute(
            """
            INSERT INTO leads (
                lead_id,
                workflow_thread_id,
                customer_name,
                email,
                company,
                enquiry_message,
                status,
                lead_score,
                created_at,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, 'New', 0, ?, ?)
            ON CONFLICT(workflow_thread_id) DO NOTHING
            """,
            (
                lead_id,
                workflow_thread_id,
                customer_name,
                email,
                company,
                enquiry_message,
                now,
                now,
            ),
        )

        row = connection.execute(
            """
            SELECT lead_id
            FROM leads
            WHERE workflow_thread_id = ?
            """,
            (workflow_thread_id,),
        ).fetchone()

        if row is None:
            raise RuntimeError("CRM lead creation failed.")

        lead_id = row["lead_id"]

    return get_lead(lead_id)


def update_lead_enquiry(
    lead_id,
    enquiry_message,
    enquiry,
    lead_score,
) -> dict:
    """Persist the extracted enquiry details and initial lead score."""
    if not isinstance(enquiry_message, str) or not enquiry_message.strip():
        raise ValueError("Enquiry message is required.")

    if not isinstance(enquiry, dict):
        raise ValueError("Enquiry data must be a JSON object.")

    if (
        not isinstance(lead_score, int)
        or isinstance(lead_score, bool)
        or not 0 <= lead_score <= 100
    ):
        raise ValueError("Lead score must be an integer between 0 and 100.")

    now = datetime.now(timezone.utc).isoformat()

    with db_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE leads
            SET
                enquiry_message = ?,
                enquiry_json = ?,
                lead_score = ?,
                updated_at = ?
            WHERE lead_id = ?
            """,
            (
                enquiry_message,
                json.dumps(enquiry, ensure_ascii=False),
                lead_score,
                now,
                lead_id,
            ),
        )

        if cursor.rowcount == 0:
            raise ValueError("Lead not found.")

    return get_lead(lead_id)


def update_lead_quotation(
    lead_id,
    quote_reference,
    quotation_total,
    quotation,
) -> dict:
    """Attach a quotation once, allowing an identical retry safely."""
    quotation_json = json.dumps(
        quotation,
        ensure_ascii=False,
        sort_keys=True,
    )
    now = datetime.now(timezone.utc).isoformat()

    try:
        with db_connection() as connection:
            row = connection.execute(
                """
                SELECT quote_reference, quotation_json
                FROM leads
                WHERE lead_id = ?
                """,
                (lead_id,),
            ).fetchone()

            if row is None:
                raise ValueError("Lead not found.")

            if row["quote_reference"] is not None:
                if (
                    row["quote_reference"] != quote_reference
                    or row["quotation_json"] != quotation_json
                ):
                    raise ValueError(
                        "A different quotation is already attached to this lead."
                    )
            else:
                cursor = connection.execute(
                    """
                    UPDATE leads
                    SET
                        quote_reference = ?,
                        quotation_total = ?,
                        quotation_json = ?,
                        updated_at = ?
                    WHERE lead_id = ? AND quote_reference IS NULL
                    """,
                    (
                        quote_reference,
                        str(quotation_total),
                        quotation_json,
                        now,
                        lead_id,
                    ),
                )

                # If another operation attached the quotation first, only an
                # identical attachment is accepted as a successful retry.
                if cursor.rowcount == 0:
                    current = connection.execute(
                        """
                        SELECT quote_reference, quotation_json
                        FROM leads
                        WHERE lead_id = ?
                        """,
                        (lead_id,),
                    ).fetchone()

                    if (
                        current is None
                        or current["quote_reference"] != quote_reference
                        or current["quotation_json"] != quotation_json
                    ):
                        raise ValueError(
                            "A different quotation was attached to this lead."
                        )

    except sqlite3.IntegrityError as exc:
        raise ValueError(
            "This quotation reference is already linked to another lead."
        ) from exc

    return get_lead(lead_id)


def get_lead(lead_id) -> dict:
    """Retrieve one lead by its CRM lead ID."""
    with db_connection() as connection:
        row = connection.execute(
            "SELECT * FROM leads WHERE lead_id = ?",
            (lead_id,),
        ).fetchone()

    if row is None:
        raise ValueError("Lead not found.")

    return _row_to_dict(row)


def update_lead_status(
    lead_id,
    status,
    lead_score=None,
    approval_notes=None,
) -> dict:
    """Update a lead status and optional score or approval notes."""
    if status not in VALID_STATUSES:
        raise ValueError("Invalid lead status.")

    if lead_score is not None and (
        not isinstance(lead_score, int)
        or isinstance(lead_score, bool)
        or not 0 <= lead_score <= 100
    ):
        raise ValueError("Lead score must be an integer between 0 and 100.")

    now = datetime.now(timezone.utc).isoformat()

    with db_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE leads
            SET
                status = ?,
                lead_score = COALESCE(?, lead_score),
                approval_notes = COALESCE(?, approval_notes),
                updated_at = ?
            WHERE lead_id = ?
            """,
            (
                status,
                lead_score,
                approval_notes,
                now,
                lead_id,
            ),
        )

        if cursor.rowcount == 0:
            raise ValueError("Lead not found.")

    return get_lead(lead_id)


def list_leads(status=None) -> list[dict]:
    """List CRM leads, optionally filtered by a valid status."""
    with db_connection() as connection:
        if status is not None:
            if status not in VALID_STATUSES:
                raise ValueError("Invalid lead status.")

            rows = connection.execute(
                """
                SELECT * FROM leads
                WHERE status = ?
                ORDER BY created_at DESC
                """,
                (status,),
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT * FROM leads
                ORDER BY created_at DESC
                """
            ).fetchall()

    return [_row_to_dict(row) for row in rows]


def create_followup_draft(
    lead_id: str,
    subject: str,
    body: str,
    channel: str = "email",
) -> dict:
    """Save a follow-up draft only for a lead with an approved quotation."""
    draft_id = uuid4().hex
    created_at = datetime.now(timezone.utc).isoformat()

    with db_connection() as connection:
        lead = connection.execute(
            "SELECT lead_id, status FROM leads WHERE lead_id = ?",
            (lead_id,),
        ).fetchone()

        if lead is None:
            raise ValueError("CRM lead not found.")

        if lead["status"] != "Approved":
            raise ValueError(
                "A follow-up draft can only be saved for an approved quotation."
            )

        connection.execute(
            """
            INSERT INTO followup_drafts (
                draft_id,
                lead_id,
                channel,
                subject,
                body,
                status,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, 'Draft', ?)
            """,
            (
                draft_id,
                lead_id,
                channel,
                subject,
                body,
                created_at,
            ),
        )

    return {
        "draft_id": draft_id,
        "lead_id": lead_id,
        "channel": channel,
        "subject": subject,
        "body": body,
        "status": "Draft",
        "created_at": created_at,
    }


def list_followup_drafts(
    lead_id: str | None = None,
) -> list[dict]:
    """List saved follow-up drafts, optionally filtered by lead ID."""
    with db_connection() as connection:
        if lead_id:
            rows = connection.execute(
                """
                SELECT *
                FROM followup_drafts
                WHERE lead_id = ?
                ORDER BY created_at DESC
                """,
                (lead_id,),
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT *
                FROM followup_drafts
                ORDER BY created_at DESC
                """
            ).fetchall()

    return [dict(row) for row in rows]
