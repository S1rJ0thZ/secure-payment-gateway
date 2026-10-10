"""Retrain the fraud model on real gateway traffic, and promote only if better.

This is the loop that makes the model evolve. It runs on a schedule, never
during a payment, and it reads the de-identified corpus only, so no personal
data reaches it.

    fraud_training_rows   (de-identified)  ──┐
                                             ├─▶ train challenger ─▶ compare
    bootstrap public dataset (optional)   ──┘                          │
                                                                       ▼
                                            promote if better, else keep champion

Four rules this script exists to enforce.

  1. A new model is never trusted because it is new. It has to beat the
     model currently in production, on data neither of them trained on.

  2. The comparison is made on real gateway traffic. The public dataset
     bootstrapped us; it cannot tell us how we do on our own payments.

  3. Labels are not equally reliable. A chargeback is a bank confirming
     fraud; a passed OTP only means somebody could read the customer's
     email. They are weighted, not treated as equivalent truth.

  4. A better score on unusable thresholds is not a better model. A
     threshold that challenges every customer catches all the fraud by
     catching all the traffic, which is an outage with extra steps.

The promoted bundle must satisfy fraud_model_control._validate_bundle, which
compares feature_order against EXPECTED_FEATURE_ORDER for exact equality.
The champion's feature contract is therefore carried forward untouched, and
the challenger is wrapped in the same preprocessing the champion uses so it
is a drop-in replacement: score_payment hands the model a DataFrame with a
plain string category column, and the pipeline is what makes that work.

Usage:
    python machine_learning/src/retrain.py --database-url "$DATABASE_URL"
    python machine_learning/src/retrain.py --database-url "..." --dry-run
"""

from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

MODEL_DIR = Path("machine_learning/models")
ARCHIVE_DIR = MODEL_DIR / "archive"
CHAMPION_PATH = MODEL_DIR / "fraud_model.joblib"
METADATA_PATH = MODEL_DIR / "fraud_model_metadata.json"

# Must stay identical to fraud_learning_control.LABEL_CONFIDENCE. A source
# missing from here would silently fall through to the default and be
# trusted differently than the gateway intends.
LABEL_CONFIDENCE = {
    "chargeback": 1.0,
    "admin_review": 1.0,
    "presumed_clean": 0.7,
    "merchant_report": 0.6,
    "otp_passed": 0.5,
    "otp_abandoned": 0.3,
}

# The corpus stores age as a band, because an exact age next to an amount
# and a month is close to an identifier. The champion was trained on age in
# years, so a band fed straight into the "age" feature would be a different
# variable wearing the same name. Since compare() scores BOTH models on the
# same holdout, the champion would be judged on values it has never seen
# and lose every time, and the challenger would be promoted
# unconditionally. That turns champion-versus-challenger into a rubber
# stamp, so each band is mapped back to its midpoint. This gives nothing
# away: a midpoint carries exactly the information the band already did.
AGE_BAND_MIDPOINTS = {0: 21, 1: 30, 2: 40, 3: 50, 4: 60, 5: 70}

# Public bootstrap rows are downweighted once there is real traffic: they
# are simulated US retail data, and only ever stood in for the real thing.
BOOTSTRAP_WEIGHT = 0.4

# A challenger must beat the champion by this margin. Anything smaller is
# noise, and swapping models for noise costs more than it gains.
PROMOTION_MARGIN = 0.005

# Below this many labelled gateway rows, retraining is not worth doing.
MIN_GATEWAY_ROWS = 500

# The most friction the gateway will accept. These are business policy, not
# statistics: they say how much customer inconvenience the product is willing
# to trade for fraud caught, and they are the numbers to argue about first.
#
# Each cap has a floor, a term that scales with how much fraud is actually
# present (no threshold can act on less traffic than there is fraud), and a
# hard ceiling that nothing overrides. At the 0.58% base rate of the public
# dataset both reduce to their floors.
#
# The ceilings exist because the scaling term alone is not a limit. On a
# corpus that was 17% fraud, a 3x headroom justified stepping up 49% of
# payments and the viability check waved it through. No gateway challenges
# half its traffic, whatever the base rate says.
MAX_STEP_UP_RATE = 0.10
STEP_UP_HEADROOM = 3.0
ABSOLUTE_STEP_UP_CEILING = 0.25

# The review band is costed far more tightly, because a review is a person
# looking at a payment while a customer waits. An OTP challenge scales;
# manual review does not.
MAX_REVIEW_RATE = 0.02
REVIEW_HEADROOM = 1.5
ABSOLUTE_REVIEW_CEILING = 0.10

# A threshold at or below this is not a threshold.
MIN_VIABLE_THRESHOLD = 0.01


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

def load_from_corpus(database_url: str) -> pd.DataFrame:
    """Read the de-identified training corpus straight from the database.

    This is the automatic path: no manual export, nothing for an operator
    to remember. Every row here was stripped of its identifiers by
    promote_to_training_corpus(), so nothing personal reaches this script.
    """
    from sqlalchemy import create_engine

    engine = create_engine(database_url)
    try:
        frame = pd.read_sql(
            """
            SELECT category,
                   amt,
                   hour,
                   minute,
                   second,
                   day_of_week,
                   month,
                   age_band,
                   seconds_since_previous_transaction,
                   amount_vs_merchant_median,
                   is_fraud,
                   label_confidence AS sample_weight,
                   source_period
            FROM   fraud_training_rows
            ORDER  BY source_period, row_id
            """,
            engine,
        )
    finally:
        engine.dispose()

    # Band back to the scale the champion knows. See AGE_BAND_MIDPOINTS:
    # getting this wrong does not raise, it just promotes every challenger.
    frame["age"] = frame["age_band"].map(AGE_BAND_MIDPOINTS)
    frame = frame.drop(columns=["age_band"])

    frame["source"] = "gateway"
    frame["is_fraud"] = frame["is_fraud"].astype(int)
    # source_period is month-level, which is all the ordering a
    # chronological holdout needs.
    frame["evaluated_at"] = pd.to_datetime(
        frame["source_period"].fillna("1970-01") + "-01", errors="coerce"
    )
    return frame.sort_values("evaluated_at").reset_index(drop=True)


def load_bootstrap(path: Path, feature_order: list[str]) -> pd.DataFrame:
    """Load the public training data the first model was built from."""
    frame = pd.read_csv(path)
    keep = [column for column in feature_order if column in frame.columns]
    frame = frame[keep + ["is_fraud"]].copy()
    frame["is_fraud"] = frame["is_fraud"].astype(int)
    frame["sample_weight"] = BOOTSTRAP_WEIGHT
    frame["source"] = "bootstrap"
    return frame


# ---------------------------------------------------------------------------
# Training
# ---------------------------------------------------------------------------

def prepare(frame: pd.DataFrame, feature_order: list[str]) -> pd.DataFrame:
    """Build the model input frame, aligned to the champion's contract.

    Column order and dtypes match what score_payment builds at request
    time, so a model fitted on this frame can be dropped straight into the
    gateway.
    """
    features = pd.DataFrame(index=frame.index)
    for name in feature_order:
        features[name] = frame[name] if name in frame.columns else np.nan

    features["category"] = features["category"].astype("string").fillna("unknown")
    for name in feature_order:
        if name != "category":
            features[name] = pd.to_numeric(features[name], errors="coerce")

    return features[feature_order]


def build_challenger(categorical_features: list[str],
                     numeric_features: list[str]) -> Pipeline:
    """A challenger that is a drop-in replacement for the champion.

    The preprocessing matters as much as the estimator. score_payment hands
    the model a DataFrame whose category column holds a plain Python
    string, so the model must do its own encoding. A bare
    HistGradientBoostingClassifier with categorical_features set expects a
    pandas Categorical and would misread that column at serving time
    without ever raising, so the estimator is wrapped in the same
    ColumnTransformer shape fraud_detection.py uses.
    """
    preprocessor = ColumnTransformer(
        transformers=[
            ("category", OneHotEncoder(handle_unknown="ignore"), categorical_features),
            ("numeric", StandardScaler(), numeric_features),
        ]
    )
    return Pipeline([
        ("preprocessing", preprocessor),
        ("model", HistGradientBoostingClassifier(
            max_iter=300,
            learning_rate=0.1,
            max_leaf_nodes=31,
            class_weight="balanced",
            random_state=42,
        )),
    ])


def _threshold_for_rate(probabilities: np.ndarray, max_rate: float) -> float:
    """The lowest threshold whose action rate does not exceed max_rate.

    Computed by walking the distinct observed scores rather than calling
    np.quantile. Interpolating a quantile can land in the middle of a
    cluster of tied scores, and every tied payment is then on the acting
    side of the line, so the achieved rate comes out above the cap. The
    viability check downstream would reject the model for what is really a
    rounding artifact: a run capped at 25% produced 25.02% and was thrown
    away.

    Ascending order means the first value that satisfies the cap is the
    most permissive one that does, which is the threshold that catches the
    most fraud within the friction the business has agreed to.
    """
    total = len(probabilities)
    if total == 0:
        return MIN_VIABLE_THRESHOLD

    for value in np.unique(probabilities):
        if float((probabilities >= value).sum()) / total <= max_rate:
            return float(value)

    # Even the single highest score exceeds the cap, which means the cap is
    # smaller than one payment in the validation set. Nudge above the top.
    return float(np.nextafter(probabilities.max(), 1.0))


def choose_thresholds(model, X_validation, y_validation,
                      target_recall: float = 0.95):
    """Re-derive both decision thresholds for the new model.

    Thresholds are a property of a model, not constants. A retrained model
    that inherited the old thresholds would route payments wrongly even if
    it scored better.

    Returns (otp_threshold, review_threshold, diagnostics).
    """
    from sklearn.metrics import precision_recall_curve

    probabilities = model.predict_proba(X_validation)[:, 1]
    precision, recall, thresholds = precision_recall_curve(
        y_validation, probabilities
    )

    f1 = 2 * precision * recall / np.clip(precision + recall, 1e-9, None)
    review_threshold = float(thresholds[int(np.argmax(f1[:-1]))])

    base_rate = float(np.mean(y_validation))
    step_up_cap = float(min(
        max(MAX_STEP_UP_RATE, STEP_UP_HEADROOM * base_rate),
        ABSOLUTE_STEP_UP_CEILING,
    ))
    review_cap = float(min(
        max(MAX_REVIEW_RATE, REVIEW_HEADROOM * base_rate),
        ABSOLUTE_REVIEW_CEILING,
    ))

    # 1. Cap the review band first. It is the expensive one, and the OTP
    #    band has to be positioned underneath wherever it settles.
    review_capped = False
    if float((probabilities >= review_threshold).mean()) > review_cap:
        review_threshold = _threshold_for_rate(probabilities, review_cap)
        review_capped = True

    # 2. Place the OTP band: low enough to reach the recall target, then
    #    capped for friction.
    eligible = np.where(recall[:-1] >= target_recall)[0]
    otp_threshold = (
        float(thresholds[eligible[-1]]) if len(eligible) else review_threshold / 2
    )

    step_up_capped = False
    if float((probabilities >= otp_threshold).mean()) > step_up_cap:
        otp_threshold = _threshold_for_rate(probabilities, step_up_cap)
        step_up_capped = True

    # 3. OTP is the LOWER band: allow below it, step up between the two,
    #    hold above review. A recall-driven or capped value can overshoot
    #    review, so it is pulled back underneath.
    if otp_threshold >= review_threshold:
        otp_threshold = review_threshold / 2

    otp_threshold = float(min(max(otp_threshold, MIN_VIABLE_THRESHOLD), 1.0))
    if review_threshold <= otp_threshold:
        review_threshold = float(min(otp_threshold * 2.0, 1.0))

    step_up_rate = float((probabilities >= otp_threshold).mean())
    review_rate = float((probabilities >= review_threshold).mean())

    # A cap only "bound" if it is what decided the final threshold. The
    # recall-driven value is often capped and then moved again by the
    # ordering rules above, and reporting that as "raised to respect the
    # cap" when the final rate sits far below it is just confusing.
    step_up_capped = step_up_capped and step_up_rate >= step_up_cap * 0.9
    review_capped = review_capped and review_rate >= review_cap * 0.9

    diagnostics = {
        "fraud_base_rate": round(base_rate, 4),
        "step_up_cap": round(step_up_cap, 4),
        "review_cap": round(review_cap, 4),
        "step_up_rate": round(step_up_rate, 4),
        "review_rate": round(review_rate, 4),
        "capped_at_friction_limit": step_up_capped,
        "capped_at_review_limit": review_capped,
        "recall_target": target_recall,
        # Both bands must exist, neither may collapse, and neither may
        # exceed what the business can absorb. The last two conditions are
        # also what fraud_model_control._validate_bundle requires.
        "viable": (
            MIN_VIABLE_THRESHOLD <= otp_threshold < review_threshold <= 1.0
            and review_rate < step_up_rate
            and review_rate <= review_cap + 1e-6
            and step_up_rate <= step_up_cap + 1e-6
        ),
    }
    return otp_threshold, review_threshold, diagnostics


# ---------------------------------------------------------------------------
# Champion versus challenger
# ---------------------------------------------------------------------------

def compare(champion, challenger, X_holdout, y_holdout) -> dict:
    """Score both models on gateway data neither was trained on."""
    scores = {}
    for name, model in (("champion", champion), ("challenger", challenger)):
        if model is None:
            scores[name] = {"pr_auc": 0.0, "roc_auc": 0.0}
            continue
        probabilities = model.predict_proba(X_holdout)[:, 1]
        scores[name] = {
            "pr_auc": float(average_precision_score(y_holdout, probabilities)),
            "roc_auc": float(roc_auc_score(y_holdout, probabilities)),
        }

    improvement = scores["challenger"]["pr_auc"] - scores["champion"]["pr_auc"]
    scores["improvement"] = improvement
    scores["promote"] = improvement >= PROMOTION_MARGIN
    return scores


def promote(bundle: dict, comparison: dict,
            *, previous_version: str | None = None) -> Path:
    """Archive the current champion and install the challenger in its place."""
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)

    if CHAMPION_PATH.exists():
        # Name the archive from the champion bundle that was actually
        # loaded, not from the metadata JSON beside it. The two can drift
        # apart — a model restored by hand leaves last run's metadata in
        # place — and then the archive is filed under the wrong version,
        # which is the one situation where you need it to be right.
        version = previous_version
        if not version and METADATA_PATH.exists():
            try:
                version = json.loads(METADATA_PATH.read_text()).get("model_version")
            except (json.JSONDecodeError, OSError):
                print("  Existing metadata unreadable; archiving by timestamp")
        version = version or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

        archived = ARCHIVE_DIR / f"fraud_model_{version}.joblib"
        shutil.copy2(CHAMPION_PATH, archived)
        print(f"  Previous champion archived to {archived}")

    import joblib

    joblib.dump(bundle, CHAMPION_PATH)
    metadata = {key: value for key, value in bundle.items() if key != "model"}
    metadata["comparison"] = comparison
    METADATA_PATH.write_text(json.dumps(metadata, indent=2, default=str))
    return CHAMPION_PATH


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=None,
                        help="Read fraud_training_rows directly. The usual path.")
    parser.add_argument("--bootstrap-data", type=Path, default=None,
                        help="Optional public dataset to keep mixing in")
    parser.add_argument("--holdout-fraction", type=float, default=0.25,
                        help="Share of the most recent gateway rows held back")
    parser.add_argument("--dry-run", action="store_true",
                        help="Evaluate but never promote")
    arguments = parser.parse_args()

    import joblib

    if not CHAMPION_PATH.exists():
        print(f"No champion model at {CHAMPION_PATH}.")
        print("Run machine_learning/src/fraud_detection.py first.")
        return 1

    champion_bundle = joblib.load(CHAMPION_PATH)
    feature_order = list(champion_bundle["feature_order"])
    categories = list(champion_bundle["known_categories"])
    categorical_features = list(
        champion_bundle.get("categorical_features") or ["category"]
    )
    numeric_features = list(
        champion_bundle.get("numeric_features")
        or [name for name in feature_order if name not in categorical_features]
    )

    print(f"Champion: {champion_bundle.get('model_name')} "
          f"{champion_bundle['model_version']}")
    print(f"  features  {len(feature_order)}: {', '.join(feature_order)}")
    print(f"  thresholds otp {float(champion_bundle['otp_threshold']):.4f}, "
          f"review {float(champion_bundle['review_threshold']):.4f}")

    if not arguments.database_url:
        print("\nSupply --database-url pointing at the gateway database.")
        return 1

    gateway = load_from_corpus(arguments.database_url)
    print(f"\nDe-identified training rows: {len(gateway)}")
    if len(gateway):
        print(f"  fraud {int(gateway.is_fraud.sum())}, "
              f"legitimate {int((1 - gateway.is_fraud).sum())}, "
              f"mean label confidence {gateway.sample_weight.mean():.2f}")

    if len(gateway) < MIN_GATEWAY_ROWS:
        print(f"\nFewer than {MIN_GATEWAY_ROWS} rows. Keeping the champion.")
        print("The nightly job grows this corpus; nothing to do yet.")
        return 0

    # The holdout is the most RECENT traffic, split by time. Both models
    # are judged on it and neither is trained on it.
    split_at = int(len(gateway) * (1 - arguments.holdout_fraction))
    recent, holdout = gateway.iloc[:split_at], gateway.iloc[split_at:]

    if holdout.is_fraud.sum() < 10:
        print("\nToo few fraud cases in the holdout to compare models reliably.")
        return 0

    training_frames = [recent]
    if arguments.bootstrap_data and arguments.bootstrap_data.exists():
        bootstrap = load_bootstrap(arguments.bootstrap_data, feature_order)
        training_frames.append(bootstrap)
        print(f"Bootstrap rows mixed in at weight {BOOTSTRAP_WEIGHT}: "
              f"{len(bootstrap)}")

    combined = pd.concat(training_frames, ignore_index=True)

    X_train = prepare(combined, feature_order)
    y_train = combined["is_fraud"].to_numpy()
    weights = combined["sample_weight"].to_numpy()

    X_holdout = prepare(holdout, feature_order)
    y_holdout = holdout["is_fraud"].to_numpy()

    print(f"\nTraining challenger on {len(X_train)} rows, "
          f"holding back {len(X_holdout)}...")
    challenger = build_challenger(categorical_features, numeric_features)
    challenger.fit(X_train, y_train, model__sample_weight=weights)

    print("Comparing on held-out gateway traffic...")
    comparison = compare(
        champion_bundle["model"], challenger, X_holdout, y_holdout
    )
    print(f"  champion   PR-AUC {comparison['champion']['pr_auc']:.4f}")
    print(f"  challenger PR-AUC {comparison['challenger']['pr_auc']:.4f}")
    print(f"  improvement {comparison['improvement']:+.4f} "
          f"(promotion needs {PROMOTION_MARGIN:+.4f})")

    if not comparison["promote"]:
        print("\nChallenger did not beat the champion. Keeping the current model.")
        return 0

    otp_threshold, review_threshold, diagnostics = choose_thresholds(
        challenger, X_holdout, y_holdout
    )

    print("\nThresholds re-derived for the challenger:")
    print(f"  otp    {otp_threshold:.4f}  -> would step up "
          f"{diagnostics['step_up_rate']:.2%} of payments")
    print(f"  review {review_threshold:.4f}  -> would hold "
          f"{diagnostics['review_rate']:.2%} of payments")
    if diagnostics["capped_at_review_limit"]:
        print(f"  review threshold raised to respect the "
              f"{diagnostics['review_cap']:.1%} manual-review cap")
    if diagnostics["capped_at_friction_limit"]:
        print(f"  otp threshold raised to respect the "
              f"{diagnostics['step_up_cap']:.1%} step-up cap")

    if not diagnostics["viable"]:
        print("\nChallenger scored better but its thresholds are not usable.")
        print("Keeping the champion. Check the label quality in "
              "fraud_training_rows before retrying.")
        return 0

    if arguments.dry_run:
        print("\nDry run: challenger would have been promoted.")
        return 0

    # "fraud-v3" -> 4. A champion whose version is not ...vN must not take
    # the whole run down.
    previous_version = str(champion_bundle.get("model_version", ""))
    try:
        new_version = f"fraud-v{int(previous_version.rsplit('v', 1)[-1]) + 1}"
    except (ValueError, IndexError):
        new_version = "fraud-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        print(f"  Champion version {previous_version!r} is not numbered; "
              f"naming the challenger {new_version}")

    new_bundle = {
        "model": challenger,
        # fraud_model_control.REQUIRED_BUNDLE_KEYS needs every one of
        # these, and feature_order must stay exactly equal to
        # EXPECTED_FEATURE_ORDER, so it is carried forward untouched.
        "model_name": "HistGradientBoosting",
        "model_version": new_version,
        "feature_order": feature_order,
        "categorical_features": categorical_features,
        "numeric_features": numeric_features,
        "known_categories": categories,
        "otp_threshold": otp_threshold,
        "review_threshold": review_threshold,
        "threshold_diagnostics": diagnostics,
        "trained_rows": int(len(X_train)),
        "gateway_rows": int(len(recent)),
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "test_pr_auc": comparison["challenger"]["pr_auc"],
        "test_roc_auc": comparison["challenger"]["roc_auc"],
        # Carried forward rather than recomputed. Only meaningful once
        # amount_vs_merchant_median joins the feature list, but losing it
        # on promotion would silently shift that feature for every
        # merchant without a baseline of their own.
        "global_amount_median": champion_bundle.get("global_amount_median"),
    }

    path = promote(new_bundle, comparison, previous_version=previous_version)
    print(f"\nPromoted {new_version} -> {path}")
    print("  Restart the gateway, or call "
          "fraud_model_control.load_fraud_model(force_reload=True).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
