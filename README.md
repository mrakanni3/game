# Knockout Tournament Manager

A deployable, configurable-size knockout tournament website.

## Tournament format
- Admin chooses between 2 and 64 teams.
- Admin enters each team name; names must be unique.
- Secure random draw creates the opening round.
- When team count is not a power of two, the draw assigns the required number of first-round byes at random. This ensures a valid knockout bracket.
- Admin enters every score. Tied matches require selecting the penalty-shootout winner.
- Admin clicks **Generate Next Round** after every round is complete.
- At the semi-final stage, the button creates the grand final and third-place match together.
- Two-team tournaments go directly to a final; third-place rankings only exist if a third-place match was played.
- Public spectators can view fixtures, scores, byes and standings. The public page refreshes automatically every 3 seconds.
- Team badges follow registered team names through every round, the final, third-place match and standings.

## Team badge uploads
Badge uploads use the official Cloudinary Python SDK. Set `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY` and `CLOUDINARY_API_SECRET` in the server environment to enable uploads. Without these values the tournament runs normally, and the admin dashboard displays a configuration notice; teams can still be registered without badges.

PNG, JPG, JPEG and WEBP files are accepted up to 2 MB each. Uploads are sent from Flask to Cloudinary, and the database stores each secure URL and public ID. Replacing or removing a team badge attempts to delete the previous Cloudinary asset after the database update succeeds.

## Installable tournament app
The public website is a PWA. Android Chrome and supported desktop browsers can show the native **Install app** prompt. On iPhone/iPad Safari, open Share and choose **Add to Home Screen**. Installation and service-worker features require HTTPS in production; localhost is treated as secure for development.

The service worker caches the public shell, local optimized photos, icons, and only the public `/api/state` response. Admin and other `/admin` routes are never cached. Offline mode labels cached tournament information as potentially outdated. A waiting app update is applied only after the visitor selects **Update**.

The local `image/` originals are preserved. Optimized WebP copies and PWA icons are stored separately under `static/images/` and `static/icons/`.

## Run on Windows
1. Install Python 3.11+ from https://www.python.org/downloads/ and tick **Add Python to PATH**.
2. Extract this ZIP.
3. Double-click `INSTALL.bat`.
4. Double-click `RUN_SERVER.bat`. On a fresh database, the first startup generates an administrator username and password and prints them once in the server terminal.
5. Public page: http://127.0.0.1:5000
6. Admin page: http://127.0.0.1:5000/admin/login

The terminal window must remain open while the local server is running.

For local initial-credential recovery, the setup creates `instance/admin-recovery.key`. Keep this file private. Request the credentials with HTTP Basic authentication using username `bootstrap` and the key-file contents as the password at `/admin/initial-credentials`. The response is private, not cached, and is only available until the administrator changes the password.

## Deploy to Render
1. Create a GitHub repository and upload the extracted project files. Do not upload `.env`, `.venv`, `__pycache__` or `tournament.db`.
2. In Render, choose **New + → Blueprint** and connect that GitHub repository.
3. Render reads `render.yaml` and configures the web service, PostgreSQL database, and a persistent generated `ADMIN_CREDENTIALS_RECOVERY_KEY` environment value.
4. Deploy. If the database has no admin, startup generates one and logs the credentials once. The owner can recover them later from `/admin/initial-credentials` over HTTPS using HTTP Basic authentication with username `bootstrap` and the value of `ADMIN_CREDENTIALS_RECOVERY_KEY` as the password.
5. Public website is the root URL; admin login is `/admin/login`. Change the generated password after signing in using the **Password** item in the admin dashboard.
6. To enable badge uploads, set the three Cloudinary environment variables in the Render dashboard.

Manual Render settings, if not using Blueprint:
- Build: `pip install -r requirements.txt`
- Start: `waitress-serve --listen=0.0.0.0:$PORT app:app`
- Set `DATABASE_URL` to the PostgreSQL internal connection string.
- Set `SECRET_KEY`, `ADMIN_CREDENTIALS_RECOVERY_KEY`, and optionally `TOURNAMENT_NAME`.
- To use an owner-chosen initial login instead of generated credentials, set both `ADMIN_USERNAME` and `ADMIN_PASSWORD` before the first database startup.

## Notes
- The local database uses SQLite. Deployment uses PostgreSQL.
- This app upgrades the earlier four-team database schema by adding the bracket data column without intentionally deleting existing data.
- A fresh database creates one random admin only when no admin exists. Existing accounts and password hashes are never overwritten. Passwords are stored as Werkzeug hashes; the recoverable initial password is stored only as encrypted ciphertext and is removed after password change.
- `ADMIN_CREDENTIALS_RECOVERY_KEY` must remain stable while initial credentials are recoverable. Render generates it in the dashboard; local installs keep it in the ignored `instance/admin-recovery.key` file. Do not expose it or put it in source control.
- Render plan availability, sleeping and database retention can change. Check current plan details before relying on free hosting for an event.
- Public tournament data refreshes every 3 seconds, not WebSockets.
