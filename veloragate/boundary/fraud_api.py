"""Merchant-facing fraud API, and the widget merchants embed in their site.

Three groups of endpoints, with deliberately different authentication:

    SERVER TO SERVER   X-Client-ID + X-Client-Secret
        POST /api/v1/fraud/outcomes        contribute a confirmed outcome
        GET  /api/v1/fraud/metrics         full statistics for this merchant

    EMBEDDED IN A WEB PAGE   ?token=vg_embed_...
        GET  /api/v1/fraud/embed.js        the widget script
        GET  /api/v1/fraud/public-metrics  aggregate counts only

    MERCHANT PORTAL   normal session
        POST /merchant/fraud/embed-token   issue or rotate the embed token

Why the embed needs a token of its own: anything placed in a public web
page is readable by anyone who views source, so a client secret must never
go there. The embed token is read-only, restricted to a single origin, and
exposes counts with no customer or transaction detail attached.

Authentication reuses payment_boundary._merchant_from_credentials, so API
keys, expiry, hashing and account status behave identically here and on
the payment endpoints. There is one way to authenticate a merchant.
"""

from __future__ import annotations

from flask import Blueprint, Response, jsonify, request, session
from sqlalchemy import select

from boundary.security import refresh_authenticated_session
from control import fraud_learning_control as learning
from database import db
from entity.fraud_learning import MerchantFraudProfile

fraud_blueprint = Blueprint("merchant_fraud", __name__)


def _api_error(code: str, message: str, status: int):
    return jsonify({"error": code, "message": message}), status


# ---------------------------------------------------------------------------
# Server to server
# ---------------------------------------------------------------------------

@fraud_blueprint.post("/api/v1/fraud/outcomes")
def report_outcome():
    """Let a merchant tell the gateway how a payment actually turned out.

        POST /api/v1/fraud/outcomes
        { "transaction_ref": "...", "outcome": "fraud" }

    This is the contribution path, and the only route by which a merchant
    tells the gateway it got a decision wrong. An accepted label is stored
    against the assessment it describes, which is what makes that decision
    reviewable afterwards.

    This endpoint needs an entry in security.py's CSRF exemption: it is
    authenticated by client ID and secret, has no browser session, and so
    cannot carry a session CSRF token.
    """
    from boundary.payment_boundary import _merchant_from_credentials

    merchant = _merchant_from_credentials()
    if merchant is None:
        return _api_error("unauthorized", "Invalid API credentials.", 401)

    payload = request.get_json(silent=True) or {}
    transaction_ref = str(payload.get("transaction_ref", "")).strip()
    outcome = str(payload.get("outcome", "")).strip().lower()

    if not transaction_ref:
        return _api_error("invalid_request", "transaction_ref is required.", 400)
    if outcome not in ("fraud", "legitimate"):
        return _api_error(
            "invalid_request", "outcome must be 'fraud' or 'legitimate'.", 400
        )

    try:
        result = learning.submit_outcome(merchant.user_id, transaction_ref, outcome)
    except ValueError as error:
        return _api_error("invalid_request", str(error), 400)

    # A rejected label is not a server error. The merchant sent a
    # well-formed request that the gateway declined to believe, and they
    # are entitled to know why. 202 says "received, not acted on".
    return jsonify(result), 200 if result["accepted"] else 202


@fraud_blueprint.get("/api/v1/fraud/metrics")
def fraud_metrics():
    """Full fraud statistics for the authenticated merchant."""
    from boundary.payment_boundary import _merchant_from_credentials

    merchant = _merchant_from_credentials()
    if merchant is None:
        return _api_error("unauthorized", "Invalid API credentials.", 401)

    try:
        days = min(max(int(request.args.get("days", 30)), 1), 365)
    except (TypeError, ValueError):
        days = 30

    return jsonify(learning.merchant_metrics(merchant.user_id, days=days))


# ---------------------------------------------------------------------------
# Public embed
# ---------------------------------------------------------------------------

def _profile_from_embed_token() -> MerchantFraudProfile | None:
    """Resolve an embed token, enforcing the origin it was issued for."""
    token = request.args.get("token", "").strip()
    if not token.startswith("vg_embed_"):
        return None

    profile = db.session.scalar(
        select(MerchantFraudProfile)
        .where(MerchantFraudProfile.embed_token == token)
    )
    if profile is None or not profile.embed_enabled:
        return None

    # The Origin header is set by the browser and cannot be forged by page
    # script, so this is a meaningful check here even though it would be
    # worthless against a determined server-side caller. The token grants
    # aggregate counts only, so that residual risk is acceptable.
    if profile.embed_allowed_origin:
        origin = request.headers.get("Origin") or request.headers.get("Referer", "")
        if origin and not origin.startswith(profile.embed_allowed_origin):
            return None

    return profile


def _with_cors(response, profile: MerchantFraudProfile):
    if profile.embed_allowed_origin:
        response.headers["Access-Control-Allow-Origin"] = profile.embed_allowed_origin
    response.headers["Cache-Control"] = "public, max-age=300"
    return response


@fraud_blueprint.get("/api/v1/fraud/public-metrics")
def public_metrics():
    """Aggregate counts only. Safe to fetch from a public web page."""
    profile = _profile_from_embed_token()
    if profile is None:
        return _api_error("unauthorized", "Invalid or disabled embed token.", 401)

    try:
        days = min(max(int(request.args.get("days", 30)), 1), 90)
    except (TypeError, ValueError):
        days = 30

    metrics = learning.merchant_metrics(
        profile.merchant_id, days=days, aggregate_only=True
    )
    return _with_cors(jsonify(metrics), profile)


@fraud_blueprint.get("/api/v1/fraud/embed.js")
def embed_script():
    """The widget a merchant drops into their own page.

        <div id="veloragate-fraud"></div>
        <script src="https://gateway/api/v1/fraud/embed.js?token=vg_embed_..."></script>

    The script renders into a shadow root, so the merchant's own stylesheet
    cannot distort the figures and the widget's styles cannot leak into
    their page.
    """
    profile = _profile_from_embed_token()
    if profile is None:
        return Response(
            "console.error('VeloraGate: invalid or disabled embed token');",
            mimetype="application/javascript",
            status=401,
        )

    token = request.args.get("token", "")
    endpoint = request.url_root.rstrip("/") + "/api/v1/fraud/public-metrics"

    script = """
(function () {
  var MOUNT = document.getElementById('veloragate-fraud');
  if (!MOUNT) {
    console.error('VeloraGate: add <div id="veloragate-fraud"></div> to your page');
    return;
  }

  var ENDPOINT = '%(endpoint)s';
  var TOKEN = '%(token)s';
  var DAYS = MOUNT.getAttribute('data-days') || '30';

  var root = MOUNT.attachShadow ? MOUNT.attachShadow({ mode: 'open' }) : MOUNT;

  root.innerHTML =
    '<style>' +
    ':host{color-scheme:light dark}' +
    '.vg{font:14px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;color:#0f172a;' +
    'background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:20px;max-width:520px}' +
    '.vg h3{margin:0 0 4px;font-size:15px;font-weight:600}' +
    '.vg p{margin:0 0 16px;color:#64748b;font-size:12px}' +
    '.vg-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}' +
    '.vg-cell{background:#f8fafc;border-radius:8px;padding:12px}' +
    '.vg-num{font-size:22px;font-weight:600;letter-spacing:-0.02em}' +
    '.vg-lbl{font-size:11px;color:#64748b;margin-top:2px}' +
    '.vg-ok{color:#16a34a}.vg-warn{color:#ca8a04}.vg-bad{color:#dc2626}' +
    '.vg-foot{margin-top:14px;font-size:11px;color:#94a3b8}' +
    '@media (prefers-color-scheme:dark){' +
    '.vg{color:#e8eef8;background:#0d1117;border-color:#273041}' +
    '.vg-cell{background:#161c26}}' +
    '</style>' +
    '<div class="vg"><h3>Payment protection</h3>' +
    '<p>Fraud screening over the last ' + DAYS + ' days</p>' +
    '<div class="vg-grid" id="vg-grid">Loading...</div>' +
    '<div class="vg-foot">Secured by VeloraGate</div></div>';

  fetch(ENDPOINT + '?token=' + encodeURIComponent(TOKEN) + '&days=' + DAYS)
    .then(function (r) { return r.ok ? r.json() : Promise.reject(r.status); })
    .then(function (d) {
      var grid = root.querySelector('#vg-grid');

      if (d.suppressed) {
        grid.innerHTML = '<div class="vg-lbl" style="grid-column:1/-1">' +
          'Not enough activity yet to publish figures.</div>';
        return;
      }

      var friction = d.friction_rate_percent;
      var frictionClass = friction < 2 ? 'vg-ok' : friction < 6 ? 'vg-warn' : 'vg-bad';
      grid.innerHTML =
        cell(num(d.transactions_assessed), 'Screened', '') +
        cell(num(d.confirmed_fraud), 'Fraud stopped', 'vg-bad') +
        cell(friction + '%%', 'Extra checks', frictionClass);
    })
    .catch(function () {
      var grid = root.querySelector('#vg-grid');
      if (grid) { grid.textContent = 'Statistics unavailable right now.'; }
    });

  function num(value) {
    return (value === null || value === undefined) ? '--' : value.toLocaleString();
  }

  function cell(value, label, cls) {
    return '<div class="vg-cell"><div class="vg-num ' + cls + '">' + value +
           '</div><div class="vg-lbl">' + label + '</div></div>';
  }
})();
""" % {"endpoint": endpoint, "token": token}

    return _with_cors(
        Response(script, mimetype="application/javascript"), profile
    )


# ---------------------------------------------------------------------------
# Merchant portal
# ---------------------------------------------------------------------------

@fraud_blueprint.post("/merchant/fraud/embed-token")
def issue_embed_token():
    """Create or rotate this merchant's embed token.

    Rotation invalidates the old token immediately, which is what a
    merchant needs if theirs ends up somewhere it should not be.

    This one is a browser form on a session, so it stays CSRF protected.
    It must NOT be added to the exemption list in security.py.
    """
    timeout_reason = refresh_authenticated_session()
    if timeout_reason is not None:
        return _api_error("session_expired", "Merchant session expired.", 401)

    merchant_id = session.get("user_id")
    if not merchant_id or session.get("role") != "merchant":
        return _api_error("unauthorized", "Merchant sign-in required.", 401)

    origin = (request.form.get("allowed_origin") or "").strip().rstrip("/")
    if not origin.startswith("https://"):
        return _api_error(
            "invalid_request",
            "An https origin is required, for example https://shop.example.com",
            400,
        )

    profile = learning.get_or_create_profile(merchant_id)
    profile.embed_token = MerchantFraudProfile.new_embed_token()
    profile.embed_allowed_origin = origin
    profile.embed_enabled = True
    db.session.commit()

    return jsonify({
        "embed_token": profile.embed_token,
        "allowed_origin": origin,
        "snippet": (
            '<div id="veloragate-fraud"></div>\n'
            f'<script src="{request.url_root.rstrip("/")}'
            f'/api/v1/fraud/embed.js?token={profile.embed_token}"></script>'
        ),
    })
