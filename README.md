# VeloraGate Flask Frontend

This folder is a Flask-ready cleanup of the VeloraGate frontend.

## Structure

```text
VeloraGate-Flask-Frontend/
├── app.py
├── requirements.txt
├── templates/
│   ├── index.html
│   ├── register-customer.html
│   ├── register-merchant.html
│   ├── customer.html
│   ├── merchant.html
│   └── admin.html
└── static/
    ├── assets/
    │   └── veloragate-logo.svg
    ├── css/
    │   ├── homepage.css
    │   └── styles.css
    └── js/
        ├── homepage.js
        └── preview.js
```

## Run

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000/`.

## Current state

- User-story debug chips and traceability UI have been removed.
- Fake dashboard metrics and table records have been removed; empty numeric values start at `0`.
- Charts start with zero data.
- Registration and login forms are ready for Flask routes but are not connected to MySQL yet.
- Customer, Merchant, and Admin pages are exposed as temporary development routes for UI testing only.
- Protect `/customer`, `/merchant`, and `/admin` with authenticated sessions and role checks before deployment.
