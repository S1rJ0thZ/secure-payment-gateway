import pandas as pd

from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline

from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier

from sklearn.metrics import (
    classification_report,
    confusion_matrix,
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    roc_auc_score,
    average_precision_score
)

from xgboost import XGBClassifier


pd.set_option("display.max_columns", None)


print("\n# =========================================================")
print("# 1. LOAD DATASETS")
print("# =========================================================")

train_df = pd.read_csv("machine_learning/data/fraudTrain.csv")
test_df = pd.read_csv("machine_learning/data/fraudTest.csv")

print("Train shape:", train_df.shape)
print("Test shape:", test_df.shape)


print("\n# =========================================================")
print("# 2. VIEW ORIGINAL DATA")
print("# =========================================================")

print("\nFIRST 5 TRAINING ROWS")
print(train_df.head())

print("\nFIRST 5 TEST ROWS")
print(test_df.head())


print("\n# =========================================================")
print("# 3. CHECK COLUMNS")
print("# =========================================================")

print("\nTRAIN COLUMNS")
print(train_df.columns.tolist())

print("\nTEST COLUMNS")
print(test_df.columns.tolist())

# Check if both datasets contain exactly the same columns
print("\nSame columns:", train_df.columns.tolist() == test_df.columns.tolist())


print("\n# =========================================================")
print("# 4. DROP IRRELEVANT COLUMNS")
print("# =========================================================")

columns_to_drop = [
    "Unnamed: 0",   # CSV row index only; does not contain useful transaction information

    "first",        # Customer first name is not relevant for fraud prediction
    "last",         # Customer last name is not relevant for fraud prediction
    "gender",       # Not necessary for fraud prediction and may introduce demographic bias

    "street",       # US address data does not match VeloraGate's Singapore deployment
    "city",         # US city information is not relevant to our Singapore-based system
    "state",        # US state information does not apply to Singapore
    "zip",          # US ZIP codes are not applicable to Singapore users

    "lat",          # US customer latitude does not transfer well to VeloraGate's Singapore deployment
    "long",         # US customer longitude does not transfer well to VeloraGate's Singapore deployment
    "city_pop",     # Population of customer's US city is not meaningful for Singapore deployment

    "job",          # Occupation is an unreliable proxy for spending behaviour and may not be available during payment

    "merchant",     # Exact merchant name may cause memorisation; merchant category is more generalisable

    "trans_num",    # Unique transaction ID; identifies the transaction but does not describe fraud behaviour

    "unix_time",    # Duplicate time representation; trans_date_trans_time already contains the same information

    "merch_lat",    # US merchant latitude does not match our Singapore merchant environment
    "merch_long"    # US merchant longitude does not match our Singapore merchant environment
]

train_df = train_df.drop(columns=columns_to_drop)
test_df = test_df.drop(columns=columns_to_drop)

print("Dropped", len(columns_to_drop), "columns.")


print("\n# =========================================================")
print("# 5. CHECK DATA TYPES BEFORE CONVERSION")
print("# =========================================================")

print(train_df.dtypes)


print("\n# =========================================================")
print("# 6. CONVERT DATE COLUMNS TO DATETIME")
print("# =========================================================")

train_df["trans_date_trans_time"] = pd.to_datetime(
    train_df["trans_date_trans_time"]
)

test_df["trans_date_trans_time"] = pd.to_datetime(
    test_df["trans_date_trans_time"]
)

train_df["dob"] = pd.to_datetime(train_df["dob"])
test_df["dob"] = pd.to_datetime(test_df["dob"])

print("Date columns converted successfully.")


print("\n# =========================================================")
print("# 7. CHECK DATA TYPES AFTER CONVERSION")
print("# =========================================================")

print(train_df.dtypes)


print("\n# =========================================================")
print("# 8. VIEW CLEANED DATA")
print("# =========================================================")

print("\nFIRST 5 TRAINING ROWS AFTER DROPPING IRRELEVANT COLUMNS")
print(train_df.head())

print("\nFIRST 5 TEST ROWS AFTER DROPPING IRRELEVANT COLUMNS")
print(test_df.head())

print("\nREMAINING COLUMNS")
print(train_df.columns.tolist())


print("\n# =========================================================")
print("# 9. CHECK FRAUD IMBALANCE")
print("# =========================================================")

print("\nFRAUD DISTRIBUTION")
print(train_df["is_fraud"].value_counts())

print("\nFRAUD PERCENTAGE")
print(
    (train_df["is_fraud"].value_counts(normalize=True) * 100)
    .round(4)
)


print("\n# =========================================================")
print("# 10. ANALYSE MERCHANT CATEGORIES")
print("# =========================================================")

print(train_df["category"].value_counts())


print("\n# =========================================================")
print("# 11. CHECK FRAUD RATE BY CATEGORY")
print("# =========================================================")

category_fraud = (
    train_df
    .groupby("category")["is_fraud"]
    .agg(["count", "sum", "mean"])
)

category_fraud["fraud_rate_percent"] = (
    category_fraud["mean"] * 100
).round(4)

print(
    category_fraud.sort_values(
        "fraud_rate_percent",
        ascending=False
    )
)


print("\n# =========================================================")
print("# 12. ANALYSE TRANSACTION AMOUNTS")
print("# =========================================================")

print("\nTRANSACTION AMOUNT SUMMARY")
print(train_df["amt"].describe())

print("\nAMOUNT BY FRAUD STATUS")
print(
    train_df
    .groupby("is_fraud")["amt"]
    .agg([
        "count",
        "mean",
        "median",
        "std",
        "min",
        "max"
    ])
)


print("\n# =========================================================")
print("# 13. FEATURE ENGINEERING - TRANSACTION TIME")
print("# =========================================================")

print("\nBEFORE:")
print(train_df.head(1))

for df in [train_df, test_df]:
    df["hour"] = df["trans_date_trans_time"].dt.hour
    df["minute"] = df["trans_date_trans_time"].dt.minute
    df["second"] = df["trans_date_trans_time"].dt.second

    # Monday = 0, Tuesday = 1, ..., Sunday = 6
    df["day_of_week"] = df["trans_date_trans_time"].dt.dayofweek

    # January = 1, ..., December = 12
    df["month"] = df["trans_date_trans_time"].dt.month

print("\nAFTER:")
print(train_df.head(1))

print("\nCreated: hour, minute, second, day_of_week, month")


print("\n# =========================================================")
print("# 14. FEATURE ENGINEERING - CUSTOMER AGE")
print("# =========================================================")

print("\nBEFORE:")
print(train_df.head(1))

for df in [train_df, test_df]:
    df["age"] = (
        (
            df["trans_date_trans_time"] - df["dob"]
        ).dt.days / 365.25
    ).astype(int)

print("\nAFTER:")
print(train_df.head(1))

print("\nCreated: age")


print("\n# =========================================================")
print("# 15. FEATURE ENGINEERING - TRANSACTION VELOCITY")
print("# =========================================================")

# Save the card number from the original first row for demonstration
sample_card = train_df.iloc[0]["cc_num"]

print("\nBEFORE:")
print(train_df.head(1))

for df in [train_df, test_df]:

    # Remember the original row order
    df["_original_order"] = range(len(df))

    # Temporarily sort by card number and transaction time
    df.sort_values(
        ["cc_num", "trans_date_trans_time"],
        inplace=True
    )

    # Calculate seconds since the previous transaction
    # made by the same card
    df["seconds_since_previous_transaction"] = (
        df.groupby("cc_num")["trans_date_trans_time"]
        .diff()
        .dt.total_seconds()
        .fillna(-1)
    )

    # Restore the original dataset order
    df.sort_values(
        "_original_order",
        inplace=True
    )

    # Remove the temporary ordering column
    df.drop(
        columns=["_original_order"],
        inplace=True
    )

    # Restore clean index numbers
    df.reset_index(
        drop=True,
        inplace=True
    )

print("\nCreated: seconds_since_previous_transaction")

print("\nAFTER:")
print(train_df.head(1))


# Show transactions for the same card as the original first row
sample_transactions = train_df[
    train_df["cc_num"] == sample_card
][
    [
        "trans_date_trans_time",
        "cc_num",
        "category",
        "amt",
        "is_fraud",
        "seconds_since_previous_transaction"
    ]
].copy()

sample_transactions.index = range(
    1,
    len(sample_transactions) + 1
)

print("\nALL TRANSACTIONS FOR THE SAME CARD:")
print(sample_transactions)

print("\n# =========================================================")
print("# 16. REMOVE TEMPORARY RAW COLUMNS")
print("# =========================================================")

print("\nBEFORE:")
print(train_df.head(1))

train_df = train_df.drop(
    columns=["cc_num", "trans_date_trans_time", "dob"]
)

test_df = test_df.drop(
    columns=["cc_num", "trans_date_trans_time", "dob"]
)

print("\nAFTER:")
print(train_df.head(1))

print("\nRemoved: cc_num, trans_date_trans_time, dob")


print("\n# =========================================================")
print("# 17. VIEW DATA AFTER FEATURE ENGINEERING")
print("# =========================================================")

print("\nTRAINING DATA AFTER FEATURE ENGINEERING")
print(train_df.head())

print("\nTEST DATA AFTER FEATURE ENGINEERING")
print(test_df.head())

print("\nCOLUMNS AFTER FEATURE ENGINEERING")
print(train_df.columns.tolist())

print("\nDATA TYPES AFTER FEATURE ENGINEERING")
print(train_df.dtypes)

print("\n# =========================================================")
print("# 18. FINAL DATA QUALITY CHECK")
print("# =========================================================")

print("\nMISSING VALUES - TRAINING DATA")
print(train_df.isnull().sum())

print("\nMISSING VALUES - TEST DATA")
print(test_df.isnull().sum())

print("\nDUPLICATE ROWS - TRAINING DATA")
print(train_df.duplicated().sum())

print("\nDUPLICATE ROWS - TEST DATA")
print(test_df.duplicated().sum())

print("\nFINAL TRAINING SHAPE")
print(train_df.shape)

print("\nFINAL TEST SHAPE")
print(test_df.shape)

print("\nFINAL FRAUD DISTRIBUTION")
print(train_df["is_fraud"].value_counts())

print("\nFINAL FRAUD PERCENTAGE")
print(
    (train_df["is_fraud"].value_counts(normalize=True) * 100)
    .round(4)
)

print("\n# =========================================================")
print("# 19. PREPARE FEATURES AND TARGET")
print("# =========================================================")

X_train = train_df.drop(columns=["is_fraud"])
y_train = train_df["is_fraud"]

X_test = test_df.drop(columns=["is_fraud"])
y_test = test_df["is_fraud"]

print("\nX TRAIN SHAPE")
print(X_train.shape)

print("\nX TEST SHAPE")
print(X_test.shape)

print("\nY TRAIN DISTRIBUTION")
print(y_train.value_counts())

print("\nY TEST DISTRIBUTION")
print(y_test.value_counts())

print("\n# =========================================================")
print("# 20. PREPARE PREPROCESSING")
print("# =========================================================")

categorical_features = [
    "category"
]

numeric_features = [
    "amt",
    "hour",
    "minute",
    "second",
    "day_of_week",
    "month",
    "age",
    "seconds_since_previous_transaction"
]

preprocessor = ColumnTransformer(
    transformers=[
        (
            "category",
            OneHotEncoder(
                handle_unknown="ignore"
            ),
            categorical_features
        ),

        (
            "numeric",
            StandardScaler(),
            numeric_features
        )
    ]
)

print("\nCategorical features:")
print(categorical_features)

print("\nNumeric features:")
print(numeric_features)

print("\nPreprocessing pipeline created successfully.")
print("Category will be one-hot encoded.")
print("Numeric features will be standardised.")

print("\n# =========================================================")
print("# 21. LOGISTIC REGRESSION")
print("# =========================================================")

logistic_model = Pipeline(
    steps=[
        (
            "preprocessor",
            preprocessor
        ),
        (
            "classifier",
            LogisticRegression(
                class_weight="balanced",
                max_iter=1000,
                random_state=42
            )
        )
    ]
)

print("\nTraining Logistic Regression...")

logistic_model.fit(
    X_train,
    y_train
)

print("Training completed.")

logistic_predictions = logistic_model.predict(
    X_test
)

logistic_probabilities = logistic_model.predict_proba(
    X_test
)[:, 1]

logistic_cm = confusion_matrix(
    y_test,
    logistic_predictions
)

logistic_tn, logistic_fp, logistic_fn, logistic_tp = logistic_cm.ravel()

print("\nLOGISTIC REGRESSION CONFUSION MATRIX")
print("                         PREDICTED")
print("                    Legit (0)    Fraud (1)")
print(
    f"Actual Legit (0)    {logistic_tn:<12} {logistic_fp:<12}"
)
print(
    f"Actual Fraud (1)    {logistic_fn:<12} {logistic_tp:<12}"
)

print("\nCONFUSION MATRIX BREAKDOWN")
print("True Negative  (Correct Legit):", logistic_tn)
print("False Positive (False Alarm):", logistic_fp)
print("False Negative (Missed Fraud):", logistic_fn)
print("True Positive  (Caught Fraud):", logistic_tp)

print("\nLOGISTIC REGRESSION CLASSIFICATION REPORT")
print(
    classification_report(
        y_test,
        logistic_predictions,
        digits=4
    )
)

logistic_accuracy = accuracy_score(
    y_test,
    logistic_predictions
)

logistic_precision = precision_score(
    y_test,
    logistic_predictions
)

logistic_recall = recall_score(
    y_test,
    logistic_predictions
)

logistic_f1 = f1_score(
    y_test,
    logistic_predictions
)

logistic_roc_auc = roc_auc_score(
    y_test,
    logistic_probabilities
)

logistic_pr_auc = average_precision_score(
    y_test,
    logistic_probabilities
)

print("\nACCURACY:", round(logistic_accuracy, 4))
print("FRAUD PRECISION:", round(logistic_precision, 4))
print("FRAUD RECALL:", round(logistic_recall, 4))
print("FRAUD F1 SCORE:", round(logistic_f1, 4))
print("ROC-AUC:", round(logistic_roc_auc, 4))
print("PR-AUC:", round(logistic_pr_auc, 4))


print("\n# =========================================================")
print("# 22. RANDOM FOREST")
print("# =========================================================")

random_forest_model = Pipeline(
    steps=[
        (
            "preprocessor",
            preprocessor
        ),
        (
            "classifier",
            RandomForestClassifier(
                n_estimators=200,
                class_weight="balanced",
                random_state=42,
                n_jobs=-1
            )
        )
    ]
)

print("\nTraining Random Forest...")

random_forest_model.fit(
    X_train,
    y_train
)

print("Training completed.")

rf_predictions = random_forest_model.predict(
    X_test
)

rf_probabilities = random_forest_model.predict_proba(
    X_test
)[:, 1]

rf_cm = confusion_matrix(
    y_test,
    rf_predictions
)

rf_tn, rf_fp, rf_fn, rf_tp = rf_cm.ravel()

print("\nRANDOM FOREST CONFUSION MATRIX")
print("                         PREDICTED")
print("                    Legit (0)    Fraud (1)")
print(
    f"Actual Legit (0)    {rf_tn:<12} {rf_fp:<12}"
)
print(
    f"Actual Fraud (1)    {rf_fn:<12} {rf_tp:<12}"
)

print("\nCONFUSION MATRIX BREAKDOWN")
print("True Negative  (Correct Legit):", rf_tn)
print("False Positive (False Alarm):", rf_fp)
print("False Negative (Missed Fraud):", rf_fn)
print("True Positive  (Caught Fraud):", rf_tp)

print("\nRANDOM FOREST CLASSIFICATION REPORT")
print(
    classification_report(
        y_test,
        rf_predictions,
        digits=4
    )
)

rf_accuracy = accuracy_score(
    y_test,
    rf_predictions
)

rf_precision = precision_score(
    y_test,
    rf_predictions
)

rf_recall = recall_score(
    y_test,
    rf_predictions
)

rf_f1 = f1_score(
    y_test,
    rf_predictions
)

rf_roc_auc = roc_auc_score(
    y_test,
    rf_probabilities
)

rf_pr_auc = average_precision_score(
    y_test,
    rf_probabilities
)

print("\nACCURACY:", round(rf_accuracy, 4))
print("FRAUD PRECISION:", round(rf_precision, 4))
print("FRAUD RECALL:", round(rf_recall, 4))
print("FRAUD F1 SCORE:", round(rf_f1, 4))
print("ROC-AUC:", round(rf_roc_auc, 4))
print("PR-AUC:", round(rf_pr_auc, 4))


print("\n# =========================================================")
print("# 23. XGBOOST")
print("# =========================================================")

negative_count = (y_train == 0).sum()
positive_count = (y_train == 1).sum()

scale_pos_weight = (
    negative_count / positive_count
)

print("\nLEGITIMATE TRAINING TRANSACTIONS")
print(negative_count)

print("\nFRAUD TRAINING TRANSACTIONS")
print(positive_count)

print("\nSCALE POS WEIGHT")
print(round(scale_pos_weight, 2))

xgboost_model = Pipeline(
    steps=[
        (
            "preprocessor",
            preprocessor
        ),
        (
            "classifier",
            XGBClassifier(
                n_estimators=200,
                max_depth=6,
                learning_rate=0.1,
                scale_pos_weight=scale_pos_weight,
                eval_metric="logloss",
                random_state=42,
                n_jobs=-1
            )
        )
    ]
)

print("\nTraining XGBoost...")

xgboost_model.fit(
    X_train,
    y_train
)

print("Training completed.")

xgb_predictions = xgboost_model.predict(
    X_test
)

xgb_probabilities = xgboost_model.predict_proba(
    X_test
)[:, 1]

xgb_cm = confusion_matrix(
    y_test,
    xgb_predictions
)

xgb_tn, xgb_fp, xgb_fn, xgb_tp = xgb_cm.ravel()

print("\nXGBOOST CONFUSION MATRIX")
print("                         PREDICTED")
print("                    Legit (0)    Fraud (1)")
print(
    f"Actual Legit (0)    {xgb_tn:<12} {xgb_fp:<12}"
)
print(
    f"Actual Fraud (1)    {xgb_fn:<12} {xgb_tp:<12}"
)

print("\nCONFUSION MATRIX BREAKDOWN")
print("True Negative  (Correct Legit):", xgb_tn)
print("False Positive (False Alarm):", xgb_fp)
print("False Negative (Missed Fraud):", xgb_fn)
print("True Positive  (Caught Fraud):", xgb_tp)

print("\nXGBOOST CLASSIFICATION REPORT")
print(
    classification_report(
        y_test,
        xgb_predictions,
        digits=4
    )
)

xgb_accuracy = accuracy_score(
    y_test,
    xgb_predictions
)

xgb_precision = precision_score(
    y_test,
    xgb_predictions
)

xgb_recall = recall_score(
    y_test,
    xgb_predictions
)

xgb_f1 = f1_score(
    y_test,
    xgb_predictions
)

xgb_roc_auc = roc_auc_score(
    y_test,
    xgb_probabilities
)

xgb_pr_auc = average_precision_score(
    y_test,
    xgb_probabilities
)

print("\nACCURACY:", round(xgb_accuracy, 4))
print("FRAUD PRECISION:", round(xgb_precision, 4))
print("FRAUD RECALL:", round(xgb_recall, 4))
print("FRAUD F1 SCORE:", round(xgb_f1, 4))
print("ROC-AUC:", round(xgb_roc_auc, 4))
print("PR-AUC:", round(xgb_pr_auc, 4))


print("\n# =========================================================")
print("# 24. COMPARE MODEL PERFORMANCE")
print("# =========================================================")

model_results = pd.DataFrame(
    {
        "Model": [
            "Logistic Regression",
            "Random Forest",
            "XGBoost"
        ],

        "Accuracy": [
            logistic_accuracy,
            rf_accuracy,
            xgb_accuracy
        ],

        "Fraud Precision": [
            logistic_precision,
            rf_precision,
            xgb_precision
        ],

        "Fraud Recall": [
            logistic_recall,
            rf_recall,
            xgb_recall
        ],

        "Fraud F1": [
            logistic_f1,
            rf_f1,
            xgb_f1
        ],

        "ROC-AUC": [
            logistic_roc_auc,
            rf_roc_auc,
            xgb_roc_auc
        ],

        "PR-AUC": [
            logistic_pr_auc,
            rf_pr_auc,
            xgb_pr_auc
        ],

        "False Positives": [
            logistic_fp,
            rf_fp,
            xgb_fp
        ],

        "False Negatives": [
            logistic_fn,
            rf_fn,
            xgb_fn
        ]
    }
)

model_results = model_results.round(4)

print("\nMODEL PERFORMANCE COMPARISON")
print(model_results.to_string(index=False))

