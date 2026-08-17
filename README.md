# VeloraGate Flask Frontend

This version is rebuilt from the approved `veloragate-homepage-v2-fixed-security-gap` visual source.
The homepage motion geometry is preserved, including the pinned payment-flow sequence where all four nodes move into place and then converge around the authorization result.

## Run

```bash
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000

The Flask app loads its Aiven MySQL settings from `.env`. This local file is
ignored by Git. Use `.env.example` as the template when setting up another
machine, and provide the same settings as deployment environment variables in
production.

## Structure
- `app.py` — application factory and Blueprint registration
- `boundary/` — Flask routes, sessions, redirects and rendered responses
- `control/` — application business rules, including authentication decisions
- `entity/` — SQLAlchemy entities mapped to database tables
- `database.py` — Flask-SQLAlchemy and Aiven MySQL connection setup
- `templates/` — Flask/Jinja HTML
- `static/css/` — homepage and portal styles
- `static/js/` — homepage motion and portal preview interactions
- `static/assets/` — VeloraGate logo

Requirement review labels have been removed from the production-facing interface. Sample database records are not fabricated; counters/charts start at zero and tables show an empty state until backend data is connected.
