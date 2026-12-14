import base64
import copy
import hashlib
import hmac
import logging
import mimetypes
import os
import random
import secrets
from datetime import datetime, timezone
from functools import wraps

from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, make_response, send_from_directory, session
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(PROJECT_ROOT, ".env"), override=False)
mimetypes.add_type("image/webp", ".webp")

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "local-only-change-before-deployment")
database_url = os.environ.get("DATABASE_URL", "sqlite:///tournament.db")
if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql://", 1)
app.config["SQLALCHEMY_DATABASE_URI"] = database_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"pool_pre_ping": True}
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024
db = SQLAlchemy(app)
logger = logging.getLogger(__name__)
MAX_BADGE_BYTES = 2 * 1024 * 1024

class Admin(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    initial_password_encrypted = db.Column(db.Text, nullable=True)

class Tournament(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    teams_json = db.Column(db.JSON, nullable=False, default=list)
    team_badges_json = db.Column(db.JSON, nullable=False, default=dict)
    draw_done = db.Column(db.Boolean, default=False, nullable=False)
    # rounds_json stores the complete knockout bracket, including byes.
    rounds_json = db.Column(db.JSON, nullable=True)
    next_matches_generated = db.Column(db.Boolean, default=False, nullable=False)
    third_json = db.Column(db.JSON, nullable=True)
    final_json = db.Column(db.JSON, nullable=True)
    draw_history_json = db.Column(db.JSON, nullable=False, default=list)
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

def current_tournament():
    t = Tournament.query.first()
    if not t:
        t = Tournament(teams_json=[], rounds_json=[])
        db.session.add(t)
        db.session.commit()
    return t

def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("admin_id"):
            return redirect(url_for("admin_login"))
        return fn(*args, **kwargs)
    return wrapper

def ensure_schema():
    db.create_all()
    # Upgrade databases created by the earlier four-team release without deleting data.
    columns = {col["name"] for col in inspect(db.engine).get_columns("tournament")}
    if "rounds_json" not in columns:
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE tournament ADD COLUMN rounds_json JSON"))
    if "next_matches_generated" not in columns:
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE tournament ADD COLUMN next_matches_generated BOOLEAN DEFAULT FALSE"))
    if "third_json" not in columns:
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE tournament ADD COLUMN third_json JSON"))
    if "final_json" not in columns:
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE tournament ADD COLUMN final_json JSON"))
    if "draw_history_json" not in columns:
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE tournament ADD COLUMN draw_history_json JSON"))
    if "updated_at" not in columns:
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE tournament ADD COLUMN updated_at TIMESTAMP"))
    if "team_badges_json" not in columns:
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE tournament ADD COLUMN team_badges_json JSON"))
    admin_columns = {col["name"] for col in inspect(db.engine).get_columns("admin")}
    if "initial_password_encrypted" not in admin_columns:
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE admin ADD COLUMN initial_password_encrypted TEXT"))


def admin_recovery_key(create=False):
    configured_key = os.environ.get("ADMIN_CREDENTIALS_RECOVERY_KEY")
    if configured_key:
        return configured_key

    key_path = os.path.join(app.instance_path, "admin-recovery.key")
    if not create and not os.path.exists(key_path):
        return None
    os.makedirs(app.instance_path, exist_ok=True)
    try:
        descriptor = os.open(key_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        with open(key_path, "r", encoding="ascii") as key_file:
            return key_file.read().strip()
    key = secrets.token_urlsafe(48)
    with os.fdopen(descriptor, "w", encoding="ascii") as key_file:
        key_file.write(key)
    return key


def credential_cipher():
    recovery_key = admin_recovery_key(create=True)
    derived_key = base64.urlsafe_b64encode(hashlib.sha256(recovery_key.encode("utf-8")).digest())
    return Fernet(derived_key)


def create_initial_admin():
    if Admin.query.first():
        return

    username = os.environ.get("ADMIN_USERNAME", "").strip()
    password = os.environ.get("ADMIN_PASSWORD", "")
    generated_credentials = not (username and password)
    encrypted_password = None
    if generated_credentials:
        username = f"admin-{secrets.token_hex(5)}"
        password = secrets.token_urlsafe(32)
        encrypted_password = credential_cipher().encrypt(password.encode("utf-8")).decode("ascii")

    admin = Admin(
        id=1,
        username=username,
        password_hash=generate_password_hash(password),
        initial_password_encrypted=encrypted_password,
    )
    db.session.add(admin)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return

    if generated_credentials:
        logger.warning(
            "Fresh administrator created. Initial credentials (shown once): username=%s password=%s",
            username,
            password,
        )


class BadgeUploadError(Exception):
    pass


def cloudinary_configured():
    return all(os.environ.get(key) for key in (
        "CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET"
    ))


def configure_cloudinary():
    if not cloudinary_configured():
        return False
    try:
        import cloudinary
        cloudinary.config(
            cloud_name=os.environ["CLOUDINARY_CLOUD_NAME"],
            api_key=os.environ["CLOUDINARY_API_KEY"],
            api_secret=os.environ["CLOUDINARY_API_SECRET"],
            secure=True,
        )
        return True
    except ImportError:
        return False


def cloudinary_uploader():
    if not cloudinary_configured():
        raise BadgeUploadError(
            "Cloudinary is not configured. Set CLOUDINARY_CLOUD_NAME, "
            "CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET before uploading badges."
        )
    try:
        import cloudinary
        import cloudinary.uploader
    except ImportError as exc:
        raise BadgeUploadError("Install the Cloudinary SDK from requirements.txt to upload badges.") from exc

    if not configure_cloudinary():
        raise BadgeUploadError("The Cloudinary SDK could not be configured.")
    return cloudinary.uploader


def validate_badge_upload(upload):
    extension = os.path.splitext(upload.filename or "")[1].lower()
    signatures = {
        ".png": lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": lambda data: data.startswith(b"\xff\xd8\xff"),
        ".jpeg": lambda data: data.startswith(b"\xff\xd8\xff"),
        ".webp": lambda data: len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP",
    }
    if extension not in signatures:
        raise BadgeUploadError("Choose a PNG, JPG, JPEG or WEBP image for each badge.")
    data = upload.stream.read(MAX_BADGE_BYTES + 1)
    upload.stream.seek(0)
    if len(data) > MAX_BADGE_BYTES:
        raise BadgeUploadError("Each team badge must be 2 MB or smaller.")
    if not signatures[extension](data):
        raise BadgeUploadError("The selected file does not match its image type.")


def upload_team_badge(upload):
    try:
        result = cloudinary_uploader().upload(
            upload,
            folder="knockout-tournament/team-badges",
            resource_type="image",
        )
    except BadgeUploadError:
        raise
    except Exception as exc:
        error_name = type(exc).__name__.lower()
        error_text = str(exc).lower()
        if "authorization" in error_name or "auth" in error_name or "signature" in error_text or "invalid key" in error_text:
            logger.warning("Cloudinary authentication rejected an upload")
            raise BadgeUploadError("Cloudinary authentication failed. Check the Cloudinary credentials without changing existing team data.") from None
        logger.warning("Cloudinary upload request failed")
        raise BadgeUploadError("Cloudinary could not upload that badge. Existing tournament data was not changed.") from None
    if not result.get("secure_url") or not result.get("public_id"):
        raise BadgeUploadError("Cloudinary returned incomplete badge details. Existing tournament data was not changed.")
    return {"url": result["secure_url"], "public_id": result["public_id"]}


def delete_cloudinary_badge(public_id):
    if not public_id or not cloudinary_configured():
        return
    try:
        cloudinary_uploader().destroy(public_id, invalidate=True, resource_type="image")
    except Exception:
        logger.warning("Cloudinary could not remove a replaced badge asset")

def current_round_index(rounds):
    for i, rnd in enumerate(rounds or []):
        if not rnd.get("completed"):
            return i
    return len(rounds or [])

def match_winner(match):
    if not match or not match.get("played"):
        return None
    hs, aws = match["home_score"], match["away_score"]
    if hs > aws:
        return match["home"]
    if aws > hs:
        return match["away"]
    return match.get("penalty_winner")

def match_loser(match):
    winner = match_winner(match)
    if not winner:
        return None
    return match["away"] if winner == match["home"] else match["home"]

def round_is_complete(rnd):
    matches = (rnd or {}).get("matches", [])
    return bool(matches) and all(m.get("played") and match_winner(m) for m in matches)


def draw_signature(matches, byes, final=None):
    """Stable signature used to prevent repeating a previously used draw."""
    if final:
        return "FINAL|" + "|".join([final["home"], final["away"]])
    pairs = [f"{m['home']}::{m['away']}" for m in matches]
    return "MATCHES=" + "||".join(pairs) + "|BYES=" + "||".join(byes)


def remember_current_draw(t):
    """Keep the current draw in history before teams/bracket are cleared."""
    history = list(t.draw_history_json or [])
    signature = None
    if t.final_json and not (t.rounds_json or []):
        signature = draw_signature([], [], t.final_json)
    elif t.rounds_json:
        first = t.rounds_json[0]
        signature = draw_signature(first.get("matches", []), first.get("byes", []))
    if signature and signature not in history:
        history.append(signature)
        t.draw_history_json = history


def calculate_rankings(t):
    rankings = []
    final = t.final_json or {}
    third = t.third_json or {}
    if final.get("played"):
        champion = match_winner(final)
        runner_up = match_loser(final)
        if champion and runner_up:
            rankings.extend([
                {"position": "1st", "team": champion, "label": "Champion"},
                {"position": "2nd", "team": runner_up, "label": "Runner-up"},
            ])
    if third.get("played"):
        third_team = match_winner(third)
        fourth_team = match_loser(third)
        if third_team and fourth_team:
            rankings.extend([
                {"position": "3rd", "team": third_team, "label": "Third place"},
                {"position": "4th", "team": fourth_team, "label": "Fourth place"},
            ])
    return rankings

def public_state():
    t = current_tournament()
    rounds = t.rounds_json or []
    # Derive completion from saved results rather than trusting a possibly stale JSON flag.
    rounds = [dict(rnd, completed=round_is_complete(rnd)) for rnd in rounds]
    return {
        "teams": t.teams_json or [],
        "team_badges": {
            name: badge.get("url")
            for name, badge in (t.team_badges_json or {}).items()
            if isinstance(badge, dict) and badge.get("url")
        },
        "draw_done": bool(t.draw_done),
        "rounds": rounds,
        "current_round": current_round_index(rounds),
        "next_matches_generated": bool(t.next_matches_generated),
        "third": t.third_json,
        "final": t.final_json,
        "rankings": calculate_rankings(t),
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
    }

@app.context_processor
def inject_brand():
    return {"tournament_name": os.environ.get("TOURNAMENT_NAME", "Knockout Tournament Manager")}

@app.route("/")
def index():
    state = public_state()
    return render_template("index.html", state=state)

@app.route("/api/state")
def api_state():
    return jsonify(public_state())


@app.route("/manifest.webmanifest")
def pwa_manifest():
    response = make_response(render_template(
        "manifest.webmanifest",
        tournament_name=os.environ.get("TOURNAMENT_NAME", "Knockout Tournament Manager"),
    ))
    response.mimetype = "application/manifest+json"
    response.headers["Cache-Control"] = "public, max-age=3600"
    return response


@app.route("/service-worker.js")
def pwa_service_worker():
    response = send_from_directory(
        app.static_folder,
        "service-worker.js",
        mimetype="application/javascript",
    )
    response.headers["Service-Worker-Allowed"] = "/"
    response.headers["Cache-Control"] = "no-cache"
    return response

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if session.get("admin_id"):
        return redirect(url_for("admin_dashboard"))
    if request.method == "POST":
        admin = Admin.query.filter_by(username=request.form.get("username", "").strip()).first()
        if admin and check_password_hash(admin.password_hash, request.form.get("password", "")):
            session.clear()
            session["admin_id"] = admin.id
            return redirect(url_for("admin_dashboard"))
        flash("Incorrect username or password.", "error")
    return render_template("login.html")


@app.route("/admin/initial-credentials")
def recover_initial_admin_credentials():
    auth = request.authorization
    recovery_key = admin_recovery_key()
    valid_auth = (
        auth
        and auth.type.lower() == "basic"
        and auth.username == "bootstrap"
        and recovery_key
        and hmac.compare_digest(auth.password or "", recovery_key)
    )
    if not valid_auth:
        response = jsonify({"error": "Owner recovery credentials required."})
        response.status_code = 401
        response.headers["WWW-Authenticate"] = 'Basic realm="Initial administrator credentials"'
        response.headers["Cache-Control"] = "no-store, private"
        return response
    if not request.is_secure and request.remote_addr not in ("127.0.0.1", "::1"):
        return jsonify({"error": "Use HTTPS to recover initial credentials."}), 400

    admin = Admin.query.first()
    if not admin or not admin.initial_password_encrypted:
        return jsonify({"error": "Initial credentials are no longer available. Change the password after signing in."}), 410
    try:
        password = credential_cipher().decrypt(admin.initial_password_encrypted.encode("ascii")).decode("utf-8")
    except InvalidToken:
        return jsonify({"error": "The owner recovery key does not match this database."}), 503

    response = jsonify({"username": admin.username, "password": password})
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Vary"] = "Authorization"
    return response

@app.route("/admin/recover-username", methods=["GET", "POST"])
def recover_admin_username():
    """Reveal the existing administrator username only to someone with the owner reset key."""
    reset_key = os.environ.get("ADMIN_PASSWORD_RESET_KEY", "")
    if not reset_key:
        return "Username recovery is not configured. Set ADMIN_PASSWORD_RESET_KEY in the hosting environment.", 503

    if not request.is_secure and request.remote_addr not in ("127.0.0.1", "::1"):
        return "Use HTTPS to recover the administrator username.", 400

    if request.method == "GET":
        page = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Administrator username recovery</title></head>
<body style="font-family:Arial,sans-serif;max-width:440px;margin:48px auto;padding:0 18px">
<h2>Administrator username recovery</h2>
<p>Enter the owner reset key to reveal the existing administrator username.</p>
<form method="post" autocomplete="off">
<label>Owner reset key<br><input type="password" name="reset_key" required autocomplete="off" style="width:100%;padding:10px;margin:6px 0 14px"></label>
<button type="submit" style="padding:10px 18px">Show username</button>
</form></body></html>"""
        response = make_response(page)
        response.headers["Cache-Control"] = "no-store, private"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    supplied_key = request.form.get("reset_key", "")
    if not hmac.compare_digest(supplied_key, reset_key):
        return "Invalid owner reset key.", 401

    admin = Admin.query.first()
    if not admin:
        return "No administrator account exists.", 404

    response = make_response(
        "<!doctype html><html><head><meta charset='utf-8'><title>Admin username</title></head>"
        "<body style='font-family:Arial,sans-serif;max-width:440px;margin:48px auto;padding:0 18px'>"
        "<h2>Your administrator username</h2><p><strong>" +
        __import__("html").escape(admin.username) +
        "</strong></p><p><a href='/admin/login'>Go to admin login</a></p></body></html>"
    )
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.route("/admin/emergency-reset", methods=["GET", "POST"])
def emergency_admin_password_reset():
    """Reset the existing administrator password using a separately configured owner key."""
    reset_key = os.environ.get("ADMIN_PASSWORD_RESET_KEY", "")
    if not reset_key:
        return (
            "Emergency password reset is not configured. Set ADMIN_PASSWORD_RESET_KEY "
            "in the hosting environment, then try again.",
            503,
        )

    if not request.is_secure and request.remote_addr not in ("127.0.0.1", "::1"):
        return "Use HTTPS to reset the administrator password.", 400

    if request.method == "GET":
        page = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Administrator password reset</title></head>
<body style="font-family:Arial,sans-serif;max-width:440px;margin:48px auto;padding:0 18px">
<h2>Administrator password reset</h2>
<p>Enter the reset key configured by the application owner and choose a new password.</p>
<form method="post" autocomplete="off">
<label>Reset key<br><input type="password" name="reset_key" required autocomplete="off" style="width:100%;padding:10px;margin:6px 0 14px"></label>
<label>New password (at least 14 characters)<br><input type="password" name="new_password" required minlength="14" autocomplete="new-password" style="width:100%;padding:10px;margin:6px 0 14px"></label>
<label>Confirm new password<br><input type="password" name="confirm_password" required minlength="14" autocomplete="new-password" style="width:100%;padding:10px;margin:6px 0 14px"></label>
<button type="submit" style="padding:10px 18px">Reset administrator password</button>
</form></body></html>"""
        response = make_response(page)
        response.headers["Cache-Control"] = "no-store, private"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    supplied_key = request.form.get("reset_key", "")
    if not hmac.compare_digest(supplied_key, reset_key):
        return "Invalid reset key.", 401
    new_password = request.form.get("new_password", "")
    confirmation = request.form.get("confirm_password", "")
    if len(new_password) < 14:
        return "Choose a password with at least 14 characters.", 400
    if new_password != confirmation:
        return "The new password entries do not match.", 400

    admin = Admin.query.first()
    if not admin:
        return "No administrator account exists to reset.", 404
    admin.password_hash = generate_password_hash(new_password)
    admin.initial_password_encrypted = None
    db.session.commit()
    response = make_response(
        "Administrator password reset successfully. <a href='/admin/login'>Go to admin login</a>."
    )
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.route("/admin/logout", methods=["POST"])
@admin_required
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))

@app.route("/admin")
@admin_required
def admin_dashboard():
    return render_template(
        "admin.html",
        state=public_state(),
        cloudinary_ready=cloudinary_configured(),
    )


@app.route("/admin/password", methods=["GET", "POST"])
@admin_required
def change_admin_password():
    admin = db.session.get(Admin, session["admin_id"])
    if not admin:
        session.clear()
        return redirect(url_for("admin_login"))
    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirmation = request.form.get("confirm_password", "")
        if not check_password_hash(admin.password_hash, current_password):
            flash("Current password is incorrect.", "error")
        elif len(new_password) < 14:
            flash("Choose a password with at least 14 characters.", "error")
        elif new_password != confirmation:
            flash("The new password entries do not match.", "error")
        else:
            admin.password_hash = generate_password_hash(new_password)
            admin.initial_password_encrypted = None
            db.session.commit()
            flash("Administrator password updated.", "success")
            return redirect(url_for("admin_dashboard"))
    return render_template("change_password.html")


@app.errorhandler(RequestEntityTooLarge)
def request_entity_too_large(_error):
    flash("The combined upload is too large. Keep each badge under 2 MB and try again.", "error")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/teams", methods=["POST"])
@admin_required
def save_teams():
    try:
        count = int(request.form.get("team_count", ""))
        if not 2 <= count <= 64:
            raise ValueError()
    except ValueError:
        flash("Choose a team count from 2 to 64.", "error")
        return redirect(url_for("admin_dashboard"))
    names = [request.form.get(f"team{i}", "").strip() for i in range(1, count + 1)]
    if any(not name for name in names):
        flash("Enter a name for every team slot.", "error")
    elif len({name.casefold() for name in names}) != count:
        flash("Every team must have a unique name.", "error")
    else:
        t = current_tournament()
        previous_badges = dict(t.team_badges_json or {})
        uploaded_badges = {}
        try:
            pending_uploads = []
            for index, name in enumerate(names, start=1):
                upload = request.files.get(f"badge{index}")
                if upload and upload.filename:
                    validate_badge_upload(upload)
                    pending_uploads.append((name, upload))
            if pending_uploads and not cloudinary_configured():
                raise BadgeUploadError(
                    "Cloudinary is not configured. Set CLOUDINARY_CLOUD_NAME, "
                    "CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET to upload badges."
                )

            for name, upload in pending_uploads:
                uploaded_badges[name] = upload_team_badge(upload)

            next_badges = {
                name: uploaded_badges.get(name) or previous_badges.get(name)
                for name in names
                if uploaded_badges.get(name) or previous_badges.get(name)
            }
            remember_current_draw(t)
            t.teams_json = names
            t.team_badges_json = next_badges
            t.draw_done = False
            t.rounds_json = []
            t.next_matches_generated = False
            t.third_json = None
            t.final_json = None
            db.session.commit()

            retained_ids = {badge.get("public_id") for badge in next_badges.values()}
            for badge in previous_badges.values():
                if badge.get("public_id") and badge.get("public_id") not in retained_ids:
                    delete_cloudinary_badge(badge["public_id"])
            flash(f"{count} teams saved. You can now conduct the random draw.", "success")
        except BadgeUploadError as exc:
            db.session.rollback()
            for badge in uploaded_badges.values():
                delete_cloudinary_badge(badge.get("public_id"))
            flash(str(exc), "error")
        except Exception:
            db.session.rollback()
            for badge in uploaded_badges.values():
                delete_cloudinary_badge(badge.get("public_id"))
            logger.exception("Could not save tournament teams")
            flash("Teams could not be saved. Existing tournament data was not changed.", "error")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/draw", methods=["POST"])
@admin_required
def conduct_draw():
    t = current_tournament()
    teams = list(t.teams_json or [])
    if len(teams) < 2:
        flash("Register at least two teams before the draw.", "error")
        return redirect(url_for("admin_dashboard"))
    if t.draw_done:
        flash("The draw is already complete. Save a new team list to start a new draw.", "error")
        return redirect(url_for("admin_dashboard"))

    rng = random.SystemRandom()
    history = list(t.draw_history_json or [])

    # A draw is a new arrangement of the same registered teams. Keep a history
    # across resets and reject any exact draw that has already been used.
    bracket_size = 1
    while bracket_size < len(teams):
        bracket_size *= 2
    bye_count = bracket_size - len(teams)
    signature = None
    first_matches = []
    byes = []
    if len(teams) == 2:
        # With two teams there are only two possible home/away arrangements.
        candidates = [teams[:], list(reversed(teams))]
        unused = [candidate for candidate in candidates
                  if draw_signature([], [], {"home": candidate[0], "away": candidate[1]}) not in history]
        chosen = unused[0] if unused else candidates[0]
        final_fixture = {"home": chosen[0], "away": chosen[1], "played": False,
                         "home_score": None, "away_score": None, "penalty_winner": None}
        signature = draw_signature([], [], final_fixture)
        t.rounds_json = []
        t.final_json = final_fixture
        t.next_matches_generated = True
    else:
        # Retry until this exact set/order of fixtures and byes has not appeared before.
        for _ in range(10000):
            shuffled = teams[:]
            rng.shuffle(shuffled)
            candidate_byes = shuffled[:bye_count]
            playing = shuffled[bye_count:]
            candidate_matches = []
            for i in range(0, len(playing), 2):
                candidate_matches.append({
                    "id": f"R1M{i//2+1}", "home": playing[i], "away": playing[i+1],
                    "played": False, "home_score": None, "away_score": None,
                    "penalty_winner": None
                })
            candidate_signature = draw_signature(candidate_matches, candidate_byes)
            if candidate_signature not in history:
                first_matches, byes, signature = candidate_matches, candidate_byes, candidate_signature
                break
        if signature is None:
            # Extremely unlikely fallback: rotate the shuffled input to seek another arrangement.
            shuffled = teams[1:] + teams[:1]
            candidate_byes = shuffled[:bye_count]
            playing = shuffled[bye_count:]
            first_matches = [{"id": f"R1M{i//2+1}", "home": playing[i], "away": playing[i+1],
                              "played": False, "home_score": None, "away_score": None,
                              "penalty_winner": None} for i in range(0, len(playing), 2)]
            byes = candidate_byes
            signature = draw_signature(first_matches, byes)

        t.rounds_json = [{
            "name": "Opening round" if len(teams) > 4 else "Semi-finals",
            "matches": first_matches,
            "byes": byes,
            "completed": len(first_matches) == 0
        }]
        t.final_json = None
        t.next_matches_generated = False

    history.append(signature)
    t.draw_history_json = history
    t.draw_done = True
    t.third_json = None
    db.session.commit()
    if bye_count:
        flash(f"Random draw completed. {bye_count} team(s) received a first-round bye to make a fair knockout bracket.", "success")
    else:
        flash("Random draw completed!", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/round/<int:round_index>/match/<int:match_index>", methods=["POST"])
@admin_required
def save_round_match(round_index, match_index):
    t = current_tournament()
    rounds = copy.deepcopy(t.rounds_json or [])
    if round_index >= len(rounds) or match_index >= len(rounds[round_index].get("matches", [])):
        flash("That fixture could not be found.", "error")
        return redirect(url_for("admin_dashboard"))
    match = rounds[round_index]["matches"][match_index]
    try:
        hs = int(request.form.get("home_score", ""))
        aws = int(request.form.get("away_score", ""))
        if min(hs, aws) < 0:
            raise ValueError()
        penalty = request.form.get("penalty_winner") or None
        if hs == aws and penalty not in (match["home"], match["away"]):
            flash("For a tied score, select the team that won the penalty shootout.", "error")
            return redirect(url_for("admin_dashboard"))
        if hs != aws:
            penalty = None
        match.update({"home_score": hs, "away_score": aws, "penalty_winner": penalty, "played": True})
        rounds[round_index]["completed"] = all(m.get("played") and match_winner(m) for m in rounds[round_index]["matches"])
        t.rounds_json = rounds
        # If a previous round is edited, remove all later rounds and placement fixtures.
        t.rounds_json = rounds[:round_index + 1]
        t.next_matches_generated = False
        t.third_json = None
        t.final_json = None
        db.session.commit()
        flash("Match result saved.", "success")
    except (ValueError, TypeError):
        flash("Enter valid non-negative whole-number scores.", "error")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/generate-next", methods=["POST"])
@admin_required
def generate_next():
    t = current_tournament()
    rounds = t.rounds_json or []
    if not rounds:
        flash("Conduct the random draw first.", "error")
        return redirect(url_for("admin_dashboard"))
    idx = len(rounds) - 1
    current = rounds[idx]
    if not current.get("matches") or not all(m.get("played") and match_winner(m) for m in current["matches"]):
        flash("Enter and save every match result in the current round first.", "error")
        return redirect(url_for("admin_dashboard"))

    advancing = list(current.get("byes", [])) + [match_winner(m) for m in current["matches"]]
    if len(advancing) == 2:
        # At the semi-final stage, preserve the requested explicit button that
        # creates the grand final and the third-place match together.
        if len(current["matches"]) == 2:
            losers = [match_loser(m) for m in current["matches"]]
            t.final_json = {
                "home": advancing[0], "away": advancing[1], "played": False,
                "home_score": None, "away_score": None, "penalty_winner": None
            }
            t.third_json = {
                "home": losers[0], "away": losers[1], "played": False,
                "home_score": None, "away_score": None, "penalty_winner": None
            }
            t.next_matches_generated = True
            db.session.commit()
            flash("Grand final and third-place match generated.", "success")
            return redirect(url_for("admin_dashboard"))
        # Two teams remaining without a third-place contest.
        t.final_json = {
            "home": advancing[0], "away": advancing[1], "played": False,
            "home_score": None, "away_score": None, "penalty_winner": None
        }
        t.next_matches_generated = True
        db.session.commit()
        flash("Grand final generated.", "success")
        return redirect(url_for("admin_dashboard"))

    if len(advancing) < 2 or len(advancing) % 2:
        flash("The bracket could not be advanced. Please contact the administrator.", "error")
        return redirect(url_for("admin_dashboard"))

    rng = random.SystemRandom()
    rng.shuffle(advancing)
    next_round_number = len(rounds) + 1
    next_matches = []
    for i in range(0, len(advancing), 2):
        next_matches.append({
            "id": f"R{next_round_number}M{i//2+1}",
            "home": advancing[i],
            "away": advancing[i+1],
            "played": False,
            "home_score": None,
            "away_score": None,
            "penalty_winner": None
        })
    rounds.append({
        "name": "Round of 16" if len(advancing) == 16 else "Quarter-finals" if len(advancing) == 8 else "Semi-finals" if len(advancing) == 4 else f"Round {next_round_number}",
        "matches": next_matches,
        "byes": [],
        "completed": False
    })
    t.rounds_json = rounds
    db.session.commit()
    flash(f"Next round generated with {len(next_matches)} match(es).", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/placement/<kind>", methods=["POST"])
@admin_required
def save_placement(kind):
    t = current_tournament()
    match = copy.deepcopy(t.final_json if kind == "final" else t.third_json if kind == "third" else None)
    if not match:
        flash("That match has not been generated yet.", "error")
        return redirect(url_for("admin_dashboard"))
    try:
        hs = int(request.form.get("home_score", ""))
        aws = int(request.form.get("away_score", ""))
        if min(hs, aws) < 0:
            raise ValueError()
        penalty = request.form.get("penalty_winner") or None
        if hs == aws and penalty not in (match["home"], match["away"]):
            flash("For a tied score, select the penalty winner.", "error")
            return redirect(url_for("admin_dashboard"))
        if hs != aws:
            penalty = None
        match.update({"home_score": hs, "away_score": aws, "penalty_winner": penalty, "played": True})
        if kind == "final":
            t.final_json = match
        else:
            t.third_json = match
        db.session.commit()
        flash("Match result saved.", "success")
    except (ValueError, TypeError):
        flash("Enter valid non-negative whole-number scores.", "error")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/reset", methods=["POST"])
@admin_required
def reset_tournament():
    t = current_tournament()
    old_badges = list((t.team_badges_json or {}).values())
    remember_current_draw(t)
    t.teams_json = []
    t.team_badges_json = {}
    t.draw_done = False
    t.rounds_json = []
    t.next_matches_generated = False
    t.third_json = None
    t.final_json = None
    db.session.commit()
    for badge in old_badges:
        delete_cloudinary_badge(badge.get("public_id"))
    flash("Tournament reset.", "success")
    return redirect(url_for("admin_dashboard"))

def initialize():
    configure_cloudinary()
    with app.app_context():
        ensure_schema()
        create_initial_admin()
        current_tournament()

initialize()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)), debug=False)
