"""
Loan Risk Studio — Multi-Page Admin Management System
Flask application with authentication, RBAC (Main Admin / Admin), SQLite storage,
Light/Dark theme UI, saved Tuned XGBoost pipeline (threshold = 0.60), and analytics.
"""

from __future__ import annotations

import csv
import io
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from flask import (
    Flask,
    Response,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

import db
import security
from ml_service import NUMERICAL_RULES, RISK_CATEGORIES_ORDER, LoanModelService

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)


def _parse_bool_env(name: str) -> bool | None:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return None
    val = raw.strip().lower()
    if val in ("1", "true", "yes", "on"):
        return True
    if val in ("0", "false", "no", "off"):
        return False
    return None


def _resolve_demo_mode() -> bool:
    """
    Determine whether to run in local Demo Mode (no login, isolated local DB).
    - If DEMO_MODE is explicitly set in environment/.env, honor it.
    - Otherwise, default to Demo Mode when production secrets are absent so
      friends can run the app locally without creating a .env file.
    """
    explicit = _parse_bool_env("DEMO_MODE")
    if explicit is not None:
        return explicit
    if os.getenv("FLASK_ENV", "").strip().lower() == "production":
        return False
    has_prod_keys = bool(
        os.getenv("MAIN_ADMIN_KEY", "").strip()
        or os.getenv("PASSWORD_RESET_SECRET", "").strip()
    )
    return not has_prod_keys


def _require_env(name: str) -> str:
    val = os.getenv(name, "").strip()
    if not val:
        raise RuntimeError(
            f"Missing required environment variable '{name}'. Please configure web_app/.env."
        )
    return val


DEMO_MODE = _resolve_demo_mode()
DEMO_USER: dict[str, Any] = {
    "id": 0,
    "full_name": "Demo User",
    "username": "demo_user",
    "email": "",
    "role": "demo",
    "status": "active",
    "created_at": "",
    "last_login": None,
    "session_version": 0,
}

# ------------------------------------------------------------------------------
# Flask App & Secure Session Configuration
# ------------------------------------------------------------------------------
app = Flask(__name__)
app.config["DEMO_MODE"] = DEMO_MODE

if DEMO_MODE:
    # Local demo mode works out-of-the-box without a .env file; generate a
    # fresh random SECRET_KEY when none is supplied (never hardcode secrets).
    app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "").strip() or secrets.token_urlsafe(32)
    app.config["MAIN_ADMIN_KEY"] = ""
    app.config["PASSWORD_RESET_SECRET"] = ""
    # Use a separate local demo SQLite DB so the owner's real DB is never touched.
    if db.DB_PATH == (BASE_DIR / "loan_predictions.db"):
        db.DB_PATH = db.DEMO_DB_PATH
else:
    app.config["SECRET_KEY"] = _require_env("SECRET_KEY")
    app.config["MAIN_ADMIN_KEY"] = _require_env("MAIN_ADMIN_KEY")
    app.config["PASSWORD_RESET_SECRET"] = _require_env("PASSWORD_RESET_SECRET")

session_minutes = int(os.getenv("SESSION_LIFETIME_MINUTES", "60"))
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(minutes=session_minutes)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = (
    False if DEMO_MODE else os.getenv("SESSION_COOKIE_SECURE", "0") == "1"
)
app.config["SESSION_COOKIE_NAME"] = "lr_admin_session"
app.config["JSON_SORT_KEYS"] = False
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024  # 64 KB max payload

# Initialize SQLite database & load ML model ONCE at startup
db.init_db()
if DEMO_MODE:
    logger.info("Running in LOCAL DEMO MODE (login disabled, DB: %s).", db.DB_PATH.name)
MODEL_SERVICE = LoanModelService()
RATE_LIMITER = security.SlidingWindowRateLimiter()

AUTH_MAX_ATTEMPTS = 10
AUTH_WINDOW_SECONDS = 15 * 60


# ------------------------------------------------------------------------------
# Request Lifecycle: User Loading, Session Validation, CSRF & Security Headers
# ------------------------------------------------------------------------------
def _client_ip() -> str:
    return request.remote_addr or "unknown"


def _clear_auth_session() -> None:
    session.pop("admin_id", None)
    session.pop("session_version", None)
    session.pop("login_at", None)


def _is_session_expired() -> bool:
    login_at = session.get("login_at")
    if not login_at:
        return True
    try:
        started = datetime.fromisoformat(login_at)
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) > started + app.config["PERMANENT_SESSION_LIFETIME"]
    except ValueError:
        return True


@app.before_request
def load_current_admin():
    if app.config.get("DEMO_MODE"):
        g.current_admin = dict(DEMO_USER)
        return

    g.current_admin = None
    admin_id = session.get("admin_id")
    if admin_id is None:
        return

    if _is_session_expired():
        _clear_auth_session()
        return

    admin = db.get_admin_by_id(int(admin_id))
    # Invalidates deleted, deactivated, pending, or password-reset sessions immediately
    if (
        not admin
        or admin["status"] != "active"
        or int(session.get("session_version", -1)) != int(admin["session_version"])
    ):
        _clear_auth_session()
        return

    g.current_admin = {
        "id": admin["id"],
        "full_name": admin["full_name"],
        "username": admin["username"],
        "email": admin["email"],
        "role": admin["role"],
        "status": admin["status"],
        "created_at": admin["created_at"],
        "last_login": admin["last_login"],
        "session_version": admin["session_version"],
    }


@app.before_request
def enforce_csrf():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        token = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token")
        if not security.verify_csrf_token(token):
            if request.is_json or request.path.startswith("/api/") or request.path == "/predict":
                return (
                    jsonify(
                        {
                            "ok": False,
                            "message": "Invalid or expired security token. Please refresh the page and try again.",
                        }
                    ),
                    400,
                )
            flash("Invalid or expired security token. Please refresh the page and try again.", "error")
            return redirect(request.referrer or url_for("login"))


@app.after_request
def add_security_headers(response: Response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if not request.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


def _static_version() -> str:
    """Short cache-busting token derived from JS mtimes so browsers never run stale scripts."""
    latest = 0
    for rel in ("js/history.js", "js/analytics.js", "js/predict.js", "js/theme.js"):
        p = BASE_DIR / "static" / rel
        if p.is_file():
            latest = max(latest, int(p.stat().st_mtime))
    return str(latest)


@app.context_processor
def inject_globals():
    demo_mode = bool(app.config.get("DEMO_MODE"))
    return {
        "csrf_token": security.get_csrf_token,
        "current_admin": g.get("current_admin"),
        "demo_mode": demo_mode,
        "has_main_admin": False if demo_mode else db.has_main_admin(),
        "model_metrics": MODEL_SERVICE.metrics_view,
        "threshold_pct": int(round(MODEL_SERVICE.threshold * 100)),
        "risk_categories": RISK_CATEGORIES_ORDER,
        "static_version": _static_version(),
    }


def _demo_disabled_response(message: str = "This feature is disabled in local demo mode."):
    if _wants_json():
        return jsonify({"ok": False, "message": message}), 403
    summary = db.get_home_summary("demo", 0)
    flash(message, "info")
    return (
        render_template("home.html", active_page="home", summary=summary, admin_stats=None),
        403,
    )


# ------------------------------------------------------------------------------
# Auth & RBAC Decorators
# ------------------------------------------------------------------------------
def _wants_json() -> bool:
    return (
        request.is_json
        or request.path.startswith("/api/")
        or (request.method == "POST" and request.path == "/predict")
    )


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if app.config.get("DEMO_MODE"):
            if g.current_admin is None:
                g.current_admin = dict(DEMO_USER)
            return view(*args, **kwargs)
        if g.current_admin is None:
            if _wants_json():
                return jsonify({"ok": False, "message": "Authentication required. Please log in again."}), 401
            flash("Please log in to access this page.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def main_admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if app.config.get("DEMO_MODE"):
            return _demo_disabled_response("Admin management is disabled in local demo mode.")
        if g.current_admin is None:
            if _wants_json():
                return jsonify({"ok": False, "message": "Authentication required."}), 401
            return redirect(url_for("login"))
        if g.current_admin["role"] != "main_admin":
            if _wants_json():
                return jsonify({"ok": False, "message": "Access denied. Main Admin permission required."}), 403
            flash("Access denied. This page is restricted to the Main Admin.", "error")
            return redirect(url_for("home")), 403
        return view(*args, **kwargs)

    return wrapped


def _start_admin_session(admin: dict[str, Any]) -> None:
    csrf_old = session.get("csrf_token")
    session.clear()
    session.permanent = True
    session["admin_id"] = admin["id"]
    session["session_version"] = admin["session_version"]
    session["login_at"] = datetime.now(timezone.utc).isoformat()
    session["csrf_token"] = csrf_old or secrets.token_urlsafe(32)


# ------------------------------------------------------------------------------
# Authentication Routes (Public)
# ------------------------------------------------------------------------------
@app.route("/setup", methods=["GET", "POST"])
def setup_main_admin():
    """One-time secure initial setup for the single Main Admin account."""
    if app.config.get("DEMO_MODE"):
        return _demo_disabled_response("Account setup is disabled in local demo mode.")
    if db.has_main_admin():
        flash("Main Admin account already exists. Initial setup is disabled.", "info")
        return redirect(url_for("login"))

    if request.method == "POST":
        bucket = f"setup:{_client_ip()}"
        limited, retry_after = RATE_LIMITER.is_limited(bucket, AUTH_MAX_ATTEMPTS, AUTH_WINDOW_SECONDS)
        if limited:
            flash(f"Too many attempts. Please try again in {retry_after} seconds.", "error")
            return render_template("setup_main_admin.html"), 429

        full_name = request.form.get("full_name", "").strip()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        main_admin_key = request.form.get("main_admin_key", "")

        error = None
        if not security.verify_secret_key(main_admin_key, app.config["MAIN_ADMIN_KEY"]):
            RATE_LIMITER.record_attempt(bucket, AUTH_WINDOW_SECONDS)
            error = "Invalid Main Admin Key."
        elif len(full_name) < 2 or len(full_name) > 80:
            error = "Full name must be between 2 and 80 characters."
        elif security.validate_username(username):
            error = security.validate_username(username)
        elif security.validate_email(email):
            error = security.validate_email(email)
        elif security.validate_password_strength(password):
            error = security.validate_password_strength(password)
        elif password != confirm_password:
            error = "Password and confirmation password do not match."

        if error:
            flash(error, "error")
            return render_template("setup_main_admin.html", form_data=request.form), 400

        try:
            db.create_admin(
                full_name=full_name,
                username=username,
                email=email,
                password_hash=security.hash_password(password),
                role="main_admin",
                status="active",
            )
            RATE_LIMITER.reset(bucket)
            flash("Main Admin account created successfully. You can now log in.", "success")
            return redirect(url_for("login"))
        except Exception:
            logger.exception("Main Admin setup failed.")
            flash("Unable to create the Main Admin account. Please check for duplicate details.", "error")
            return render_template("setup_main_admin.html"), 400

    return render_template("setup_main_admin.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if app.config.get("DEMO_MODE"):
        return redirect(url_for("home"))
    if g.current_admin is not None:
        return redirect(url_for("home"))

    if request.method == "POST":
        identifier = request.form.get("identifier", "").strip()
        password = request.form.get("password", "")
        bucket_ip = f"login-ip:{_client_ip()}"
        bucket_user = f"login-user:{identifier.lower()}"

        lim_ip, wait_ip = RATE_LIMITER.is_limited(bucket_ip, AUTH_MAX_ATTEMPTS * 2, AUTH_WINDOW_SECONDS)
        lim_u, wait_u = RATE_LIMITER.is_limited(bucket_user, AUTH_MAX_ATTEMPTS, AUTH_WINDOW_SECONDS)
        if lim_ip or lim_u:
            wait = max(wait_ip, wait_u)
            flash(f"Too many failed login attempts. Please try again in {wait} seconds.", "error")
            return render_template("login.html", identifier=identifier), 429

        admin = db.get_admin_by_identifier(identifier) if identifier else None
        if not admin or not security.verify_password(admin["password_hash"], password):
            RATE_LIMITER.record_attempt(bucket_ip, AUTH_WINDOW_SECONDS)
            RATE_LIMITER.record_attempt(bucket_user, AUTH_WINDOW_SECONDS)
            flash("Invalid username, email, or password.", "error")
            return render_template("login.html", identifier=identifier), 401

        if admin["status"] == "pending":
            flash("Your account is pending Main Admin approval. Please wait for activation.", "warning")
            return render_template("login.html", identifier=identifier), 403
        if admin["status"] != "active":
            flash("This administrator account is deactivated. Please contact the Main Admin.", "error")
            return render_template("login.html", identifier=identifier), 403

        RATE_LIMITER.reset(bucket_user)
        db.record_admin_login(admin["id"])
        admin["last_login"] = db.utc_now_iso()
        _start_admin_session(admin)
        flash(f"Welcome back, {admin['full_name']}.", "success")
        return redirect(url_for("home"))

    return render_template("login.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    """Authorized admin registration requiring valid Main Admin Key (never creates Main Admin)."""
    if app.config.get("DEMO_MODE"):
        return _demo_disabled_response("Account registration is disabled in local demo mode.")
    if g.current_admin is not None:
        return redirect(url_for("home"))

    if not db.has_main_admin():
        flash("Please complete initial Main Admin setup first.", "info")
        return redirect(url_for("setup_main_admin"))

    require_approval = db.get_setting("require_admin_approval", "0") == "1"

    if request.method == "POST":
        bucket = f"register:{_client_ip()}"
        limited, retry_after = RATE_LIMITER.is_limited(bucket, AUTH_MAX_ATTEMPTS, AUTH_WINDOW_SECONDS)
        if limited:
            flash(f"Too many registration attempts. Please try again in {retry_after} seconds.", "error")
            return render_template("register.html", require_approval=require_approval), 429

        full_name = request.form.get("full_name", "").strip()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        main_admin_key = request.form.get("main_admin_key", "")

        error = None
        if not security.verify_secret_key(main_admin_key, app.config["MAIN_ADMIN_KEY"]):
            RATE_LIMITER.record_attempt(bucket, AUTH_WINDOW_SECONDS)
            error = "Invalid Main Admin Key. A valid key is required to create an admin account."
        elif len(full_name) < 2 or len(full_name) > 80:
            error = "Full name must be between 2 and 80 characters."
        elif security.validate_username(username):
            error = security.validate_username(username)
        elif security.validate_email(email):
            error = security.validate_email(email)
        elif security.validate_password_strength(password):
            error = security.validate_password_strength(password)
        elif password != confirm_password:
            error = "Password and confirmation password do not match."
        else:
            u_exists, e_exists = db.username_or_email_exists(username, email)
            if u_exists:
                error = "This username is already taken."
            elif e_exists:
                error = "This email address is already registered."

        if error:
            flash(error, "error")
            return render_template("register.html", require_approval=require_approval, form_data=request.form), 400

        initial_status = "pending" if require_approval else "active"
        db.create_admin(
            full_name=full_name,
            username=username,
            email=email,
            password_hash=security.hash_password(password),
            role="admin",
            status=initial_status,
        )
        RATE_LIMITER.reset(bucket)
        if initial_status == "pending":
            flash("Admin account created and awaiting Main Admin approval before login.", "info")
        else:
            flash("Admin account created successfully. You can now log in.", "success")
        return redirect(url_for("login"))

    return render_template("register.html", require_approval=require_approval)


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    """Verify username/email + Password Reset Secret Key server-side before allowing reset."""
    if app.config.get("DEMO_MODE"):
        return _demo_disabled_response("Password recovery is disabled in local demo mode.")
    if request.method == "POST":
        identifier = request.form.get("identifier", "").strip()
        recovery_key = request.form.get("recovery_key", "")
        bucket = f"recovery:{_client_ip()}"

        limited, retry_after = RATE_LIMITER.is_limited(bucket, AUTH_MAX_ATTEMPTS, AUTH_WINDOW_SECONDS)
        if limited:
            flash(f"Too many recovery attempts. Please try again in {retry_after} seconds.", "error")
            return render_template("forgot_password.html"), 429

        RATE_LIMITER.record_attempt(bucket, AUTH_WINDOW_SECONDS)
        key_valid = security.verify_secret_key(recovery_key, app.config["PASSWORD_RESET_SECRET"])
        admin = db.get_admin_by_identifier(identifier) if (identifier and key_valid) else None

        if not key_valid or not admin or admin["status"] == "pending":
            flash("Password recovery verification failed. Please check your credentials and recovery key.", "error")
            return render_template("forgot_password.html", identifier=identifier), 400

        session["pwd_reset_admin_id"] = admin["id"]
        session["pwd_reset_expires"] = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
        flash("Recovery key verified. Please set a new strong password.", "success")
        return redirect(url_for("reset_password"))

    return render_template("forgot_password.html")


@app.route("/reset-password", methods=["GET", "POST"])
def reset_password():
    """Set a new strong password after valid recovery verification (invalidates old sessions)."""
    if app.config.get("DEMO_MODE"):
        return _demo_disabled_response("Password reset is disabled in local demo mode.")
    reset_admin_id = session.get("pwd_reset_admin_id")
    reset_expires = session.get("pwd_reset_expires")

    authorized = False
    if reset_admin_id and reset_expires:
        try:
            exp_dt = datetime.fromisoformat(reset_expires)
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            authorized = datetime.now(timezone.utc) <= exp_dt
        except ValueError:
            authorized = False

    if not authorized:
        session.pop("pwd_reset_admin_id", None)
        session.pop("pwd_reset_expires", None)
        flash("Password reset session is invalid or expired. Please start again from Forgot Password.", "warning")
        return redirect(url_for("forgot_password"))

    if request.method == "POST":
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        strength_err = security.validate_password_strength(new_password)
        if strength_err:
            flash(strength_err, "error")
            return render_template("reset_password.html"), 400
        if new_password != confirm_password:
            flash("New password and confirmation password do not match.", "error")
            return render_template("reset_password.html"), 400

        db.update_admin_password(int(reset_admin_id), security.hash_password(new_password))
        session.pop("pwd_reset_admin_id", None)
        session.pop("pwd_reset_expires", None)
        _clear_auth_session()
        flash("Password updated successfully. Previous sessions have been invalidated. Please log in again.", "success")
        return redirect(url_for("login"))

    return render_template("reset_password.html")


@app.route("/logout", methods=["POST"])
def logout():
    if app.config.get("DEMO_MODE"):
        return redirect(url_for("home"))
    session.clear()
    flash("You have been logged out successfully.", "info")
    return redirect(url_for("login"))


# ------------------------------------------------------------------------------
# Protected Core Pages
# ------------------------------------------------------------------------------
@app.route("/", methods=["GET"])
@login_required
def home():
    summary = db.get_home_summary(g.current_admin["role"], g.current_admin["id"])
    admin_stats = db.get_admin_stats() if g.current_admin["role"] == "main_admin" else None
    return render_template(
        "home.html",
        active_page="home",
        summary=summary,
        admin_stats=admin_stats,
    )


@app.route("/predict", methods=["GET"])
@login_required
def predict_page():
    return render_template(
        "predict.html",
        active_page="predict",
        numerical_rules=MODEL_SERVICE.numerical_rules,
        categorical_values=MODEL_SERVICE.categorical_values,
    )


@app.route("/predict", methods=["POST"])
@login_required
def predict_api():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return (
            jsonify(
                {
                    "ok": False,
                    "message": "Invalid request. Please submit valid JSON form data.",
                    "errors": {"_form": "Malformed or empty request payload."},
                }
            ),
            400,
        )

    cleaned, errors = MODEL_SERVICE.validate_and_parse(payload)
    if errors or cleaned is None:
        return (
            jsonify(
                {
                    "ok": False,
                    "message": "Please review the highlighted input fields and try again.",
                    "errors": errors,
                }
            ),
            400,
        )

    try:
        prediction = MODEL_SERVICE.predict(cleaned)
        pred_id = db.save_prediction(g.current_admin, cleaned, prediction)

        spw = MODEL_SERVICE.metrics_view.get("scale_pos_weight")
        spw_text = f"{float(spw):.2f}" if isinstance(spw, (int, float)) else "class weighting"
        return jsonify(
            {
                "ok": True,
                "prediction_id": pred_id,
                "created_by": g.current_admin["full_name"],
                "prediction": {
                    "class_value": prediction["class_value"],
                    "label": prediction["label"],
                    "score": prediction["score"],
                    "score_percent": prediction["score_percent"],
                    "threshold": prediction["threshold"],
                    "threshold_percent": prediction["threshold_percent"],
                },
                "risk": prediction["risk"],
                "calibration_note": (
                    "This percentage is an uncalibrated model risk score rather than a calibrated probability "
                    f"(training used scale_pos_weight = {spw_text}, which shifts raw scores upward)."
                ),
                "disclaimer": (
                    "Academic NPR-oriented decision-support prototype only; not real Nepalese banking data "
                    "or an automated lending decision. Human underwriting review is required."
                ),
            }
        )
    except Exception:
        logger.exception("Prediction execution or save failed.")
        return (
            jsonify(
                {
                    "ok": False,
                    "message": "An unexpected error occurred while processing the prediction. Please try again.",
                }
            ),
            500,
        )


@app.route("/history", methods=["GET"])
@login_required
def history():
    search = request.args.get("q", "").strip()
    label_filter = request.args.get("label", "").strip()
    risk_filter = request.args.get("risk", "").strip()
    date_from = request.args.get("from", "").strip()
    date_to = request.args.get("to", "").strip()
    if date_from and date_to and date_from > date_to:
        flash("From Date cannot be later than To Date. Showing unfiltered dates.", "warning")
        date_from = ""
        date_to = ""
    admin_filter = request.args.get("admin_id", "").strip() if g.current_admin["role"] == "main_admin" else ""
    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        page = 1
    per_page = 15

    records, total = db.query_predictions(
        viewer_role=g.current_admin["role"],
        viewer_id=g.current_admin["id"],
        search=search,
        label_filter=label_filter,
        risk_filter=risk_filter,
        date_from=date_from,
        date_to=date_to,
        admin_filter=admin_filter,
        page=page,
        per_page=per_page,
    )
    total_pages = max(1, (total + per_page - 1) // per_page)
    admins_list = db.list_admins() if g.current_admin["role"] == "main_admin" else []

    return render_template(
        "history.html",
        active_page="history",
        records=records,
        total=total,
        page=page,
        total_pages=total_pages,
        admins_list=admins_list,
        filters={
            "q": search,
            "label": label_filter,
            "risk": risk_filter,
            "from": date_from,
            "to": date_to,
            "admin_id": admin_filter,
        },
    )


@app.route("/api/predictions/<int:pred_id>", methods=["GET"])
@login_required
def prediction_detail_api(pred_id: int):
    record = db.get_prediction_by_id(pred_id)
    if not record:
        return jsonify({"ok": False, "message": "Prediction record not found."}), 404
    if g.current_admin["role"] not in ("main_admin", "demo") and record["admin_id"] != g.current_admin["id"]:
        return jsonify({"ok": False, "message": "Access denied."}), 403
    return jsonify({"ok": True, "record": record})


@app.route("/api/predictions/<int:pred_id>", methods=["DELETE"])
@login_required
def delete_prediction_api(pred_id: int):
    if pred_id <= 0:
        return jsonify({"ok": False, "message": "Invalid prediction ID."}), 400
    record = db.get_prediction_by_id(pred_id)
    if not record:
        return jsonify({"ok": False, "message": "Prediction record not found."}), 404
    if g.current_admin["role"] not in ("main_admin", "demo") and record["admin_id"] != g.current_admin["id"]:
        return jsonify({"ok": False, "message": "Access denied."}), 403

    deleted = db.delete_prediction_by_id(
        pred_id=pred_id,
        viewer_role=g.current_admin["role"],
        viewer_id=g.current_admin["id"],
    )
    if not deleted:
        return jsonify({"ok": False, "message": "Prediction record could not be deleted."}), 404
    return jsonify(
        {
            "ok": True,
            "deleted_id": pred_id,
            "message": f"Prediction #{pred_id} was permanently deleted.",
        }
    )


@app.route("/api/predictions/clear", methods=["DELETE"])
@login_required
def clear_predictions_api():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or payload.get("confirm") is not True:
        return (
            jsonify(
                {
                    "ok": False,
                    "message": "Confirmation is required to clear prediction history.",
                }
            ),
            400,
        )

    deleted_count = db.clear_predictions(
        viewer_role=g.current_admin["role"],
        viewer_id=g.current_admin["id"],
    )
    return jsonify(
        {
            "ok": True,
            "deleted_count": deleted_count,
            "message": f"Cleared {deleted_count} prediction record(s).",
        }
    )


@app.route("/history/export", methods=["GET"])
@login_required
def export_history_csv():
    search = request.args.get("q", "").strip()
    label_filter = request.args.get("label", "").strip()
    risk_filter = request.args.get("risk", "").strip()
    date_from = request.args.get("from", "").strip()
    date_to = request.args.get("to", "").strip()
    if date_from and date_to and date_from > date_to:
        flash("From Date cannot be later than To Date. Showing unfiltered dates.", "warning")
        date_from = ""
        date_to = ""
    admin_filter = request.args.get("admin_id", "").strip() if g.current_admin["role"] == "main_admin" else ""

    records, _ = db.query_predictions(
        viewer_role=g.current_admin["role"],
        viewer_id=g.current_admin["id"],
        search=search,
        label_filter=label_filter,
        risk_filter=risk_filter,
        date_from=date_from,
        date_to=date_to,
        admin_filter=admin_filter,
        export_all=True,
    )

    headers = [
        "PredictionID", "CreatedAt", "AdminName", "AdminUsername",
        *db.FEATURE_COLUMNS,
        "PredictedClass", "PredictedLabel", "ModelScore", "Threshold", "RiskCategory",
    ]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    for r in records:
        row_vals = [
            r["id"], r["created_at"], r["created_by_name"], r["created_by_username"],
            *[r[c] for c in db.FEATURE_COLUMNS],
            r["predicted_class"], r["predicted_label"], r["model_score"], r["threshold"], r["risk_category"],
        ]
        writer.writerow([security.sanitize_csv_cell(v) for v in row_vals])

    filename = f"loan_predictions_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        buf.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.route("/analytics", methods=["GET"])
@login_required
def analytics():
    admins_list = db.list_admins() if g.current_admin["role"] == "main_admin" else []
    return render_template("analytics.html", active_page="analytics", admins_list=admins_list)


@app.route("/api/analytics", methods=["GET"])
@login_required
def analytics_api():
    preset = request.args.get("range", "all").strip()
    if preset not in ("today", "7d", "30d", "all"):
        preset = "all"
    admin_filter = request.args.get("admin_id", "").strip() if g.current_admin["role"] == "main_admin" else ""
    data = db.get_analytics_data(
        viewer_role=g.current_admin["role"],
        viewer_id=g.current_admin["id"],
        preset=preset,
        admin_filter=admin_filter,
    )
    return jsonify({"ok": True, "range": preset, **data})


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if app.config.get("DEMO_MODE"):
        return _demo_disabled_response("Account profile settings are disabled in local demo mode.")
    if request.method == "POST":
        action = request.form.get("action", "")
        admin_id = g.current_admin["id"]

        if action == "update_profile":
            full_name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip().lower()
            if len(full_name) < 2 or len(full_name) > 80:
                flash("Full name must be between 2 and 80 characters.", "error")
            elif security.validate_email(email):
                flash(security.validate_email(email), "error")
            else:
                _, e_exists = db.username_or_email_exists("", email, exclude_admin_id=admin_id)
                if e_exists:
                    flash("This email address is already registered to another administrator.", "error")
                else:
                    db.update_admin_profile(admin_id, full_name, email)
                    flash("Profile updated successfully.", "success")
            return redirect(url_for("profile"))

        if action == "change_password":
            current_pwd = request.form.get("current_password", "")
            new_pwd = request.form.get("new_password", "")
            confirm_pwd = request.form.get("confirm_password", "")
            db_admin = db.get_admin_by_id(admin_id)

            if not db_admin or not security.verify_password(db_admin["password_hash"], current_pwd):
                flash("Current password is incorrect.", "error")
            elif security.validate_password_strength(new_pwd):
                flash(security.validate_password_strength(new_pwd), "error")
            elif new_pwd != confirm_pwd:
                flash("New password and confirmation password do not match.", "error")
            else:
                new_ver = db.update_admin_password(admin_id, security.hash_password(new_pwd))
                session["session_version"] = new_ver
                flash("Password changed successfully. Previous sessions on other devices have been invalidated.", "success")
            return redirect(url_for("profile"))

    fresh_admin = db.get_admin_by_id(g.current_admin["id"])
    my_summary = db.get_home_summary("admin", g.current_admin["id"])
    return render_template("profile.html", active_page="profile", admin_info=fresh_admin, my_summary=my_summary)


@app.route("/profile/delete", methods=["POST"])
@login_required
def delete_own_account():
    """Allow a normal Admin to permanently delete ONLY their own account after password check."""
    if app.config.get("DEMO_MODE"):
        return _demo_disabled_response("Account deletion is disabled in local demo mode.")
    admin_id = g.current_admin["id"]
    if g.current_admin["role"] == "main_admin":
        flash(
            "The Main Admin account cannot be deleted because the system requires one active Main Admin identity.",
            "error",
        )
        return redirect(url_for("profile")), 403

    confirm_password = request.form.get("confirm_password", "")
    db_admin = db.get_admin_by_id(admin_id)
    if not db_admin or not security.verify_password(db_admin["password_hash"], confirm_password):
        flash("Account deletion cancelled: current password is incorrect.", "error")
        return redirect(url_for("profile")), 400

    # Delete account safely; ON DELETE SET NULL preserves predictions & creator snapshot
    db.delete_admin_account(admin_id)
    session.clear()
    flash("Your account has been permanently deleted. Historical prediction records have been preserved.", "info")
    return redirect(url_for("login"))


# ------------------------------------------------------------------------------
# Main Admin ONLY Management Routes
# ------------------------------------------------------------------------------
@app.route("/admin-management", methods=["GET"])
@main_admin_required
def admin_management():
    admins = db.list_admins()
    stats = db.get_admin_stats()
    require_approval = db.get_setting("require_admin_approval", "0") == "1"
    return render_template(
        "admin_management.html",
        active_page="admin_management",
        admins=admins,
        stats=stats,
        require_approval=require_approval,
    )


@app.route("/admin-management/create", methods=["POST"])
@main_admin_required
def admin_create():
    full_name = request.form.get("full_name", "").strip()
    username = request.form.get("username", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    confirm_password = request.form.get("confirm_password", "")

    error = None
    if len(full_name) < 2 or len(full_name) > 80:
        error = "Full name must be between 2 and 80 characters."
    elif security.validate_username(username):
        error = security.validate_username(username)
    elif security.validate_email(email):
        error = security.validate_email(email)
    elif security.validate_password_strength(password):
        error = security.validate_password_strength(password)
    elif password != confirm_password:
        error = "Password and confirmation password do not match."
    else:
        u_exists, e_exists = db.username_or_email_exists(username, email)
        if u_exists:
            error = "This username is already taken."
        elif e_exists:
            error = "This email address is already registered."

    if error:
        flash(error, "error")
        return redirect(url_for("admin_management"))

    db.create_admin(
        full_name=full_name,
        username=username,
        email=email,
        password_hash=security.hash_password(password),
        role="admin",
        status="active",
    )
    flash(f"Administrator account '{username}' created successfully.", "success")
    return redirect(url_for("admin_management"))


@app.route("/admin-management/<int:admin_id>/status", methods=["POST"])
@main_admin_required
def admin_update_status(admin_id: int):
    new_status = request.form.get("status", "").strip()
    if new_status not in ("active", "inactive"):
        flash("Invalid status value.", "error")
        return redirect(url_for("admin_management"))

    target = db.get_admin_by_id(admin_id)
    if not target:
        flash("Administrator account not found.", "error")
        return redirect(url_for("admin_management"))
    if target["id"] == g.current_admin["id"] or target["role"] == "main_admin":
        flash("The Main Admin account cannot be deactivated.", "error")
        return redirect(url_for("admin_management"))

    db.update_admin_status(admin_id, new_status)
    verb = "approved and activated" if new_status == "active" else "deactivated and active sessions invalidated"
    flash(f"Administrator '{target['username']}' has been {verb}.", "success")
    return redirect(url_for("admin_management"))


@app.route("/admin-management/<int:admin_id>/delete", methods=["POST"])
@main_admin_required
def admin_delete(admin_id: int):
    target = db.get_admin_by_id(admin_id)
    if not target:
        flash("Administrator account not found.", "error")
        return redirect(url_for("admin_management"))
    if target["id"] == g.current_admin["id"] or target["role"] == "main_admin":
        flash("The Main Admin account cannot be deleted.", "error")
        return redirect(url_for("admin_management"))

    db.delete_admin_account(admin_id)
    flash(f"Administrator '{target['username']}' has been deleted. Historical prediction records were preserved.", "success")
    return redirect(url_for("admin_management"))


@app.route("/admin-management/<int:admin_id>/reset-password", methods=["POST"])
@main_admin_required
def admin_reset_password(admin_id: int):
    target = db.get_admin_by_id(admin_id)
    if not target:
        flash("Administrator account not found.", "error")
        return redirect(url_for("admin_management"))

    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")
    strength_err = security.validate_password_strength(new_password)
    if strength_err:
        flash(strength_err, "error")
        return redirect(url_for("admin_management"))
    if new_password != confirm_password:
        flash("New password and confirmation password do not match.", "error")
        return redirect(url_for("admin_management"))

    new_ver = db.update_admin_password(admin_id, security.hash_password(new_password))
    if target["id"] == g.current_admin["id"]:
        session["session_version"] = new_ver
    flash(f"Password for '{target['username']}' has been reset and previous sessions invalidated.", "success")
    return redirect(url_for("admin_management"))


@app.route("/admin-management/settings", methods=["POST"])
@main_admin_required
def admin_settings():
    require_approval = "1" if request.form.get("require_admin_approval") == "1" else "0"
    db.set_setting("require_admin_approval", require_approval)
    state_label = "enabled" if require_approval == "1" else "disabled"
    flash(f"Approval requirement for newly registered administrators has been {state_label}.", "success")
    return redirect(url_for("admin_management"))


# ------------------------------------------------------------------------------
# Health Check & Safe Error Handlers
# ------------------------------------------------------------------------------
@app.route("/health", methods=["GET"])
def health():
    return jsonify(
        {
            "status": "ok",
            "demo_mode": bool(app.config.get("DEMO_MODE")),
            "model_loaded": MODEL_SERVICE.pipeline is not None,
            "feature_count": len(MODEL_SERVICE.raw_features),
            "threshold": MODEL_SERVICE.threshold,
        }
    )


@app.errorhandler(404)
def not_found(_err):
    if _wants_json():
        return jsonify({"ok": False, "message": "Endpoint not found."}), 404
    if g.current_admin:
        return redirect(url_for("home"))
    return redirect(url_for("login"))


@app.errorhandler(405)
def method_not_allowed(_err):
    return jsonify({"ok": False, "message": "HTTP method not allowed."}), 405


@app.errorhandler(413)
def payload_too_large(_err):
    return jsonify({"ok": False, "message": "Request payload is too large."}), 413


@app.errorhandler(500)
def internal_error(_err):
    if _wants_json():
        return jsonify({"ok": False, "message": "Internal server error. Please try again later."}), 500
    flash("Internal server error. Please try again later.", "error")
    return redirect(url_for("home" if g.current_admin else "login")), 500


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
