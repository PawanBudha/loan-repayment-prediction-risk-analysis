"""
SQLite Database Layer — `web_app/loan_predictions.db`
Separate tables: `admins`, `predictions`, `app_settings`.
Uses parameterized queries, foreign keys (ON DELETE SET NULL), transactions,
and historical creator snapshots so deleting an admin never deletes predictions.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

DB_PATH = Path(__file__).resolve().parent / "loan_predictions.db"
DEMO_DB_PATH = Path(__file__).resolve().parent / "demo_loan_predictions.db"

FEATURE_COLUMNS = [
    "Age", "Income", "LoanAmount", "CreditScore",
    "MonthsEmployed", "NumCreditLines", "InterestRate", "LoanTerm", "DTIRatio",
    "Education", "EmploymentType", "MaritalStatus",
    "HasMortgage", "HasDependents", "LoanPurpose", "HasCoSigner",
]

RISK_ORDER = ["Lower Risk", "Moderate Risk", "Elevated Risk", "High Risk"]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    target = db_path or DB_PATH
    conn = sqlite3.connect(str(target), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


@contextmanager
def db_session(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> None:
    """Create tables, constraints, and indexes safely if they do not exist."""
    with db_session(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS admins (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name       TEXT NOT NULL,
                username        TEXT NOT NULL UNIQUE COLLATE NOCASE,
                email           TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash   TEXT NOT NULL,
                role            TEXT NOT NULL CHECK (role IN ('main_admin', 'admin')),
                status          TEXT NOT NULL CHECK (status IN ('active', 'inactive', 'pending')),
                session_version INTEGER NOT NULL DEFAULT 1,
                created_at      TEXT NOT NULL,
                last_login      TEXT
            );

            -- Enforce only ONE Main Admin identity at the database level
            CREATE UNIQUE INDEX IF NOT EXISTS idx_single_main_admin
                ON admins(role) WHERE role = 'main_admin';

            CREATE INDEX IF NOT EXISTS idx_admins_status
                ON admins(status);

            CREATE TABLE IF NOT EXISTS app_settings (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS predictions (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                admin_id            INTEGER REFERENCES admins(id) ON DELETE SET NULL,
                created_by_name     TEXT NOT NULL,
                created_by_username TEXT NOT NULL,
                created_at          TEXT NOT NULL,
                Age                 INTEGER NOT NULL,
                Income              INTEGER NOT NULL,
                LoanAmount          REAL NOT NULL,
                CreditScore         INTEGER NOT NULL,
                MonthsEmployed      INTEGER NOT NULL,
                NumCreditLines      INTEGER NOT NULL,
                InterestRate        REAL NOT NULL,
                LoanTerm            INTEGER NOT NULL,
                DTIRatio            REAL NOT NULL,
                Education           TEXT NOT NULL,
                EmploymentType      TEXT NOT NULL,
                MaritalStatus       TEXT NOT NULL,
                HasMortgage         TEXT NOT NULL,
                HasDependents       TEXT NOT NULL,
                LoanPurpose         TEXT NOT NULL,
                HasCoSigner         TEXT NOT NULL,
                predicted_class     INTEGER NOT NULL CHECK (predicted_class IN (0, 1)),
                predicted_label     TEXT NOT NULL CHECK (predicted_label IN ('No Default', 'Default')),
                model_score         REAL NOT NULL,
                threshold           REAL NOT NULL,
                risk_category       TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_predictions_admin_id
                ON predictions(admin_id);
            CREATE INDEX IF NOT EXISTS idx_predictions_created_at
                ON predictions(created_at);
            CREATE INDEX IF NOT EXISTS idx_predictions_class
                ON predictions(predicted_class);
            CREATE INDEX IF NOT EXISTS idx_predictions_risk
                ON predictions(risk_category);
            """
        )
        # Default setting: newly registered admins with valid Main Admin Key are active
        # unless Main Admin turns on approval requirement in Admin Management.
        conn.execute(
            "INSERT OR IGNORE INTO app_settings (key, value) VALUES ('require_admin_approval', '0')"
        )


# ------------------------------------------------------------------------------
# Settings helpers
# ------------------------------------------------------------------------------
def get_setting(key: str, default: str = "0") -> str:
    with db_session() as conn:
        row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with db_session() as conn:
        conn.execute(
            "INSERT INTO app_settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


# ------------------------------------------------------------------------------
# Admin CRUD
# ------------------------------------------------------------------------------
def has_main_admin() -> bool:
    with db_session() as conn:
        row = conn.execute(
            "SELECT 1 FROM admins WHERE role = 'main_admin' LIMIT 1"
        ).fetchone()
        return row is not None


def create_admin(
    full_name: str,
    username: str,
    email: str,
    password_hash: str,
    role: str = "admin",
    status: str = "active",
) -> int:
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO admins (full_name, username, email, password_hash, role, status, session_version, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (full_name.strip(), username.strip(), email.strip().lower(), password_hash, role, status, utc_now_iso()),
        )
        return int(cur.lastrowid)


def get_admin_by_id(admin_id: int) -> dict[str, Any] | None:
    with db_session() as conn:
        row = conn.execute(
            "SELECT id, full_name, username, email, password_hash, role, status, session_version, created_at, last_login "
            "FROM admins WHERE id = ?",
            (admin_id,),
        ).fetchone()
        return dict(row) if row else None


def get_admin_by_identifier(identifier: str) -> dict[str, Any] | None:
    ident = (identifier or "").strip()
    with db_session() as conn:
        row = conn.execute(
            "SELECT id, full_name, username, email, password_hash, role, status, session_version, created_at, last_login "
            "FROM admins WHERE username = ? OR email = ? LIMIT 1",
            (ident, ident.lower()),
        ).fetchone()
        return dict(row) if row else None


def username_or_email_exists(username: str, email: str, exclude_admin_id: int | None = None) -> tuple[bool, bool]:
    with db_session() as conn:
        if exclude_admin_id is not None:
            u_row = conn.execute(
                "SELECT 1 FROM admins WHERE username = ? AND id != ?",
                (username.strip(), exclude_admin_id),
            ).fetchone()
            e_row = conn.execute(
                "SELECT 1 FROM admins WHERE email = ? AND id != ?",
                (email.strip().lower(), exclude_admin_id),
            ).fetchone()
        else:
            u_row = conn.execute(
                "SELECT 1 FROM admins WHERE username = ?", (username.strip(),)
            ).fetchone()
            e_row = conn.execute(
                "SELECT 1 FROM admins WHERE email = ?", (email.strip().lower(),)
            ).fetchone()
        return (u_row is not None, e_row is not None)


def record_admin_login(admin_id: int) -> None:
    with db_session() as conn:
        conn.execute(
            "UPDATE admins SET last_login = ? WHERE id = ?",
            (utc_now_iso(), admin_id),
        )


def list_admins() -> list[dict[str, Any]]:
    """Never select password_hash when listing admins for UI display."""
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT id, full_name, username, email, role, status, created_at, last_login,
                   (SELECT COUNT(*) FROM predictions p WHERE p.admin_id = admins.id) AS prediction_count
            FROM admins
            ORDER BY CASE WHEN role = 'main_admin' THEN 0 ELSE 1 END, id ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def get_admin_stats() -> dict[str, int]:
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END) AS active,
                SUM(CASE WHEN status = 'inactive' THEN 1 ELSE 0 END) AS inactive,
                SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending
            FROM admins
            """
        ).fetchone()
        return {
            "total": int(row["total"] or 0),
            "active": int(row["active"] or 0),
            "inactive": int(row["inactive"] or 0),
            "pending": int(row["pending"] or 0),
        }


def update_admin_profile(admin_id: int, full_name: str, email: str) -> None:
    with db_session() as conn:
        conn.execute(
            "UPDATE admins SET full_name = ?, email = ? WHERE id = ?",
            (full_name.strip(), email.strip().lower(), admin_id),
        )


def update_admin_password(admin_id: int, new_password_hash: str) -> int:
    """Update password hash AND bump session_version to invalidate old sessions."""
    with db_session() as conn:
        conn.execute(
            "UPDATE admins SET password_hash = ?, session_version = session_version + 1 WHERE id = ?",
            (new_password_hash, admin_id),
        )
        row = conn.execute(
            "SELECT session_version FROM admins WHERE id = ?", (admin_id,)
        ).fetchone()
        return int(row["session_version"]) if row else 1


def update_admin_status(admin_id: int, new_status: str) -> None:
    """Update status; bump session_version whenever not active to invalidate sessions."""
    with db_session() as conn:
        if new_status != "active":
            conn.execute(
                "UPDATE admins SET status = ?, session_version = session_version + 1 WHERE id = ?",
                (new_status, admin_id),
            )
        else:
            conn.execute(
                "UPDATE admins SET status = ? WHERE id = ?",
                (new_status, admin_id),
            )


def delete_admin_account(admin_id: int) -> None:
    """
    Delete admin safely. ON DELETE SET NULL preserves all historical predictions
    along with their `created_by_name` and `created_by_username` snapshots.
    """
    with db_session() as conn:
        conn.execute("DELETE FROM admins WHERE id = ? AND role != 'main_admin'", (admin_id,))


# ------------------------------------------------------------------------------
# Predictions CRUD, History Filtering, and Analytics Aggregations
# ------------------------------------------------------------------------------
def save_prediction(
    admin: dict[str, Any],
    features: dict[str, Any],
    prediction: dict[str, Any],
) -> int:
    cols = [
        "admin_id", "created_by_name", "created_by_username", "created_at",
        *FEATURE_COLUMNS,
        "predicted_class", "predicted_label", "model_score", "threshold", "risk_category",
    ]
    placeholders = ", ".join(["?"] * len(cols))
    col_sql = ", ".join(cols)
    values = [
        None if admin.get("role") == "demo" else admin["id"],
        admin["full_name"],
        admin["username"],
        utc_now_iso(),
        *[features[c] for c in FEATURE_COLUMNS],
        int(prediction["class_value"]),
        prediction["label"],
        float(prediction["score"]),
        float(prediction["threshold"]),
        prediction["risk"]["level"],
    ]
    with db_session() as conn:
        cur = conn.execute(
            f"INSERT INTO predictions ({col_sql}) VALUES ({placeholders})",
            values,
        )
        return int(cur.lastrowid)


def get_prediction_by_id(pred_id: int) -> dict[str, Any] | None:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM predictions WHERE id = ?", (pred_id,)
        ).fetchone()
        return dict(row) if row else None


def delete_prediction_by_id(pred_id: int, viewer_role: str, viewer_id: int) -> bool:
    """
    Permanently delete a single prediction record.
    In production mode, normal admins can only delete their own records.
    """
    with db_session() as conn:
        if viewer_role in ("main_admin", "demo"):
            cur = conn.execute("DELETE FROM predictions WHERE id = ?", (pred_id,))
        else:
            cur = conn.execute(
                "DELETE FROM predictions WHERE id = ? AND admin_id = ?",
                (pred_id, viewer_id),
            )
        return cur.rowcount > 0


def clear_predictions(viewer_role: str, viewer_id: int) -> int:
    """
    Permanently delete all predictions allowed for the current viewer scope.
    In production mode, normal admins can only clear their own records.
    """
    with db_session() as conn:
        if viewer_role in ("main_admin", "demo"):
            cur = conn.execute("DELETE FROM predictions")
        else:
            cur = conn.execute(
                "DELETE FROM predictions WHERE admin_id = ?",
                (viewer_id,),
            )
        return int(cur.rowcount or 0)


def _build_prediction_filters(
    viewer_role: str,
    viewer_id: int,
    search: str = "",
    label_filter: str = "",
    risk_filter: str = "",
    date_from: str = "",
    date_to: str = "",
    admin_filter: str = "",
    preset: str = "",
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    # RBAC: Demo mode uses its own isolated local DB with no login;
    # Production normal admins strictly see ONLY their own predictions.
    if viewer_role == "demo":
        pass
    elif viewer_role != "main_admin":
        clauses.append("admin_id = ?")
        params.append(viewer_id)
    elif admin_filter and admin_filter.isdigit():
        clauses.append("admin_id = ?")
        params.append(int(admin_filter))
    elif admin_filter == "deleted":
        clauses.append("admin_id IS NULL")

    if label_filter in ("Default", "No Default"):
        clauses.append("predicted_label = ?")
        params.append(label_filter)

    if risk_filter in RISK_ORDER:
        clauses.append("risk_category = ?")
        params.append(risk_filter)

    # Date preset (analytics)
    now_utc = datetime.now(timezone.utc)
    if preset == "today":
        clauses.append("substr(created_at, 1, 10) = ?")
        params.append(now_utc.strftime("%Y-%m-%d"))
    elif preset == "7d":
        cutoff = (now_utc - timedelta(days=6)).strftime("%Y-%m-%dT00:00:00Z")
        clauses.append("created_at >= ?")
        params.append(cutoff)
    elif preset == "30d":
        cutoff = (now_utc - timedelta(days=29)).strftime("%Y-%m-%dT00:00:00Z")
        clauses.append("created_at >= ?")
        params.append(cutoff)

    if date_from:
        clauses.append("substr(created_at, 1, 10) >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("substr(created_at, 1, 10) <= ?")
        params.append(date_to)

    if search:
        like_term = f"%{search.strip()}%"
        clauses.append(
            "(CAST(id AS TEXT) LIKE ? OR created_by_name LIKE ? OR created_by_username LIKE ? "
            "OR LoanPurpose LIKE ? OR EmploymentType LIKE ? OR Education LIKE ?)"
        )
        params.extend([like_term] * 6)

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return where_sql, params


def query_predictions(
    viewer_role: str,
    viewer_id: int,
    search: str = "",
    label_filter: str = "",
    risk_filter: str = "",
    date_from: str = "",
    date_to: str = "",
    admin_filter: str = "",
    page: int = 1,
    per_page: int = 15,
    export_all: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    where_sql, params = _build_prediction_filters(
        viewer_role=viewer_role,
        viewer_id=viewer_id,
        search=search,
        label_filter=label_filter,
        risk_filter=risk_filter,
        date_from=date_from,
        date_to=date_to,
        admin_filter=admin_filter,
    )
    with db_session() as conn:
        total = int(
            conn.execute(f"SELECT COUNT(*) FROM predictions {where_sql}", params).fetchone()[0]
        )
        if export_all:
            rows = conn.execute(
                f"SELECT * FROM predictions {where_sql} ORDER BY id DESC",
                params,
            ).fetchall()
        else:
            offset = max(0, (page - 1) * per_page)
            rows = conn.execute(
                f"SELECT * FROM predictions {where_sql} ORDER BY id DESC LIMIT ? OFFSET ?",
                [*params, per_page, offset],
            ).fetchall()
        return [dict(r) for r in rows], total


def get_home_summary(viewer_role: str, viewer_id: int) -> dict[str, Any]:
    where_sql, params = _build_prediction_filters(viewer_role=viewer_role, viewer_id=viewer_id)
    with db_session() as conn:
        row = conn.execute(
            f"""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN predicted_class = 1 THEN 1 ELSE 0 END) AS defaults,
                SUM(CASE WHEN predicted_class = 0 THEN 1 ELSE 0 END) AS no_defaults,
                SUM(CASE WHEN risk_category = 'High Risk' THEN 1 ELSE 0 END) AS high_risk,
                AVG(model_score) AS avg_score
            FROM predictions {where_sql}
            """,
            params,
        ).fetchone()
        recent = conn.execute(
            f"""
            SELECT id, created_by_name, created_by_username, created_at,
                   predicted_label, predicted_class, model_score, risk_category, admin_id
            FROM predictions {where_sql}
            ORDER BY id DESC LIMIT 5
            """,
            params,
        ).fetchall()
        total = int(row["total"] or 0)
        defaults = int(row["defaults"] or 0)
        return {
            "total": total,
            "defaults": defaults,
            "no_defaults": int(row["no_defaults"] or 0),
            "high_risk": int(row["high_risk"] or 0),
            "default_pct": round((defaults / total * 100), 2) if total else 0.0,
            "avg_score_pct": round(float(row["avg_score"] or 0.0) * 100, 2) if total else 0.0,
            "recent": [dict(r) for r in recent],
        }


def get_analytics_data(
    viewer_role: str,
    viewer_id: int,
    preset: str = "all",
    admin_filter: str = "",
) -> dict[str, Any]:
    where_sql, params = _build_prediction_filters(
        viewer_role=viewer_role,
        viewer_id=viewer_id,
        preset=preset,
        admin_filter=admin_filter,
    )
    with db_session() as conn:
        # 6 Summary Cards
        s = conn.execute(
            f"""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN predicted_class = 1 THEN 1 ELSE 0 END) AS defaults,
                SUM(CASE WHEN predicted_class = 0 THEN 1 ELSE 0 END) AS no_defaults,
                SUM(CASE WHEN risk_category = 'High Risk' THEN 1 ELSE 0 END) AS high_risk,
                AVG(model_score) AS avg_score
            FROM predictions {where_sql}
            """,
            params,
        ).fetchone()

        total = int(s["total"] or 0)
        defaults = int(s["defaults"] or 0)
        no_defaults = int(s["no_defaults"] or 0)
        high_risk = int(s["high_risk"] or 0)
        default_pct = round(defaults / total * 100, 2) if total else 0.0
        avg_score_pct = round(float(s["avg_score"] or 0.0) * 100, 2) if total else 0.0

        # Risk Category counts & percentages
        risk_rows = conn.execute(
            f"SELECT risk_category, COUNT(*) AS cnt FROM predictions {where_sql} GROUP BY risk_category",
            params,
        ).fetchall()
        risk_map = {r["risk_category"]: int(r["cnt"]) for r in risk_rows}
        risk_counts = [risk_map.get(k, 0) for k in RISK_ORDER]
        risk_pcts = [round(c / total * 100, 2) if total else 0.0 for c in risk_counts]

        # Daily prediction trend (and stacked Default vs No Default)
        daily_rows = conn.execute(
            f"""
            SELECT substr(created_at, 1, 10) AS day,
                   COUNT(*) AS total,
                   SUM(CASE WHEN predicted_class = 1 THEN 1 ELSE 0 END) AS defaults,
                   SUM(CASE WHEN predicted_class = 0 THEN 1 ELSE 0 END) AS no_defaults
            FROM predictions {where_sql}
            GROUP BY day
            ORDER BY day ASC
            """,
            params,
        ).fetchall()

        # Monthly activity
        monthly_rows = conn.execute(
            f"""
            SELECT substr(created_at, 1, 7) AS month,
                   COUNT(*) AS total
            FROM predictions {where_sql}
            GROUP BY month
            ORDER BY month ASC
            """,
            params,
        ).fetchall()

        # Score histogram (10 bins: 0-10%, ..., 90-100%)
        score_rows = conn.execute(
            f"SELECT model_score FROM predictions {where_sql}", params
        ).fetchall()
        hist_bins = [0] * 10
        for r in score_rows:
            sc = float(r["model_score"])
            idx = min(9, max(0, int(sc * 10)))
            hist_bins[idx] += 1

    return {
        "summary": {
            "total": total,
            "defaults": defaults,
            "no_defaults": no_defaults,
            "default_pct": default_pct,
            "avg_score_pct": avg_score_pct,
            "high_risk": high_risk,
        },
        "charts": {
            "class_distribution": {
                "labels": ["No Default", "Default"],
                "values": [no_defaults, defaults],
            },
            "daily_trend": {
                "labels": [r["day"] for r in daily_rows],
                "totals": [int(r["total"]) for r in daily_rows],
                "defaults": [int(r["defaults"]) for r in daily_rows],
                "no_defaults": [int(r["no_defaults"]) for r in daily_rows],
            },
            "risk_distribution": {
                "labels": RISK_ORDER,
                "counts": risk_counts,
                "percentages": risk_pcts,
            },
            "score_histogram": {
                "labels": [f"{i*10}–{(i+1)*10}%" for i in range(10)],
                "values": hist_bins,
            },
            "monthly_activity": {
                "labels": [r["month"] for r in monthly_rows],
                "values": [int(r["total"]) for r in monthly_rows],
            },
        },
    }
