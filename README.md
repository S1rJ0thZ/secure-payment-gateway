# VeloraGate Flask Frontend

VeloraGate is a Flask application with separate customer, merchant and administrator portals. Account registration, login, profile updates and password changes use the Flask/SQLAlchemy backend. Payment, OTP, reporting, API credential and fraud-management screens that do not yet have backend services remain clearly marked preview interactions.

## Run

1. Create and activate a virtual environment.
2. Install the dependencies:

```bash
pip install -r requirements.txt
```

3. Copy `.env.example` to `.env` and configure either `DATABASE_URL` or the Aiven MySQL variables.
4. Start the application:

```bash
python app.py
```

Open http://127.0.0.1:5000

`FLASK_DEBUG` is disabled by default. Enable it only for local development. When the app is served over HTTPS, set `SESSION_COOKIE_SECURE=true`. For Aiven MySQL deployments, set `AIVEN_DB_SSL_CA` to the downloaded Aiven CA certificate path so the database certificate and hostname are verified.

For a local smoke-test configuration you can set:

```env
DATABASE_URL=sqlite:///veloragate.db
```

The application will no longer apply MySQL-specific TLS connection arguments to non-MySQL `DATABASE_URL` values.

## Structure

- `app.py` — application factory, session settings and Blueprint registration
- `boundary/` — Flask routes, sessions, redirects and rendered responses
- `control/` — application business rules, including authentication decisions
- `entity/` — SQLAlchemy entities mapped to database tables
- `database.py` — Flask-SQLAlchemy and database connection setup
- `templates/` — Flask/Jinja HTML
- `static/css/` — homepage and portal styles
- `static/js/` — homepage motion and portal preview interactions
- `static/assets/` — VeloraGate logo
- `test_create_account.py` — interactive helper for creating a test account in the configured database

## Security notes

All state-changing Flask forms use CSRF tokens. Passwords are hashed with Werkzeug before storage. Do not commit `.env`, database passwords, CA private material or production secret keys. The included `.gitignore` already excludes `.env`.
