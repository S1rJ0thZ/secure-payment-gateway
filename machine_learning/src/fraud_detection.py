import time

script_start_time = time.perf_counter()

import pandas as pd
import numpy as np

from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline
from sklearn.base import clone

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
    average_precision_score,
    precision_recall_curve
)

from xgboost import XGBClassifier


pd.set_option("display.max_columns", None)


print("\n# =========================================================")
print("# 1. LOAD DATASETS")
print("# =========================================================")

train_df = pd.read_csv(
    "machine_learning/data/fraudTrain.csv"
)

test_df = pd.read_csv(
    "machine_learning/data/fraudTest.csv"
)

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

print("\nFRAUD TRAIN DATA - FRAUD DISTRIBUTION")
print(train_df["is_fraud"].value_counts())

print("\nFRAUD TRAIN DATA - FRAUD PERCENTAGE")
print(
    (train_df["is_fraud"].value_counts(normalize=True) * 100)
    .round(4)
)


print("\n# =========================================================")
print("# 10. ANALYSE MERCHANT CATEGORIES AND FRAUD RATES")
print("# =========================================================")

category_analysis = (
    train_df
    .groupby("category")["is_fraud"]
    .agg(
        transaction_count="count",
        fraud_count="sum",
        fraud_rate="mean"
    )
)

category_analysis["fraud_rate_percent"] = (
    category_analysis["fraud_rate"] * 100
).round(4)

category_analysis = category_analysis.drop(
    columns=["fraud_rate"]
)

category_analysis = category_analysis.sort_values(
    "fraud_rate_percent",
    ascending=False
)

print(category_analysis)


print("\n# =========================================================")
print("# 11. ANALYSE TRANSACTION AMOUNTS")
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
print("# 12. FEATURE ENGINEERING - TRANSACTION TIME")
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
print("# 13. FEATURE ENGINEERING - CUSTOMER AGE")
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
print("# 14. FEATURE ENGINEERING - TRANSACTION VELOCITY")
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
print("# 15. REMOVE TEMPORARY RAW COLUMNS")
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
print("# 16. VIEW DATA AFTER FEATURE ENGINEERING")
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
print("# 17. FINAL DATA QUALITY CHECK")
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


print("\n# =========================================================")
print("# 18. SPLIT TRAIN DATA INTO 70% TRAIN / 30% VALIDATION")
print("# =========================================================")

split_index = int(len(train_df) * 0.70)

training_df = train_df.iloc[:split_index].copy()
validation_df = train_df.iloc[split_index:].copy()


X_train = training_df.drop(
    columns=["is_fraud"]
)

y_train = training_df["is_fraud"]


X_validation = validation_df.drop(
    columns=["is_fraud"]
)

y_validation = validation_df["is_fraud"]


print("\nFULL FRAUD TRAIN DATA")
print("Rows:", len(train_df))


print("\n70% TRAINING SPLIT")
print("X shape:", X_train.shape)
print("Y shape:", y_train.shape)

print("\n70% TRAINING SPLIT - FRAUD DISTRIBUTION")
print(y_train.value_counts())

print("\n70% TRAINING SPLIT - FRAUD PERCENTAGE")
print(
    (y_train.value_counts(normalize=True) * 100)
    .round(4)
)


print("\n30% VALIDATION SPLIT")
print("X shape:", X_validation.shape)
print("Y shape:", y_validation.shape)

print("\n30% VALIDATION SPLIT - FRAUD DISTRIBUTION")
print(y_validation.value_counts())

print("\n30% VALIDATION SPLIT - FRAUD PERCENTAGE")
print(
    (y_validation.value_counts(normalize=True) * 100)
    .round(4)
)


print("\n# =========================================================")
print("# 19. PREPARE PREPROCESSING")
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


# =========================================================
# 20. TUNE LOGISTIC REGRESSION
# =========================================================

print("\n# =========================================================")
print("# 20. TUNE LOGISTIC REGRESSION")
print("# =========================================================")


logistic_c_values = [
    0.01,
    0.1,
    1.0,
    10.0,
    100.0
]


logistic_tuning_results = []

best_logistic_settings = None
best_logistic_pr_auc = -1


for c_value in logistic_c_values:

    model = Pipeline(
        steps=[
            (
                "preprocessor",
                clone(preprocessor)
            ),
            (
                "classifier",
                LogisticRegression(
                    C=c_value,
                    class_weight="balanced",
                    max_iter=1000,
                    random_state=42
                )
            )
        ]
    )


    model.fit(
        X_train,
        y_train
    )


    predictions = model.predict(
        X_validation
    )


    probabilities = model.predict_proba(
        X_validation
    )[:, 1]


    cm = confusion_matrix(
        y_validation,
        predictions
    )

    tn, fp, fn, tp = cm.ravel()


    accuracy = accuracy_score(
        y_validation,
        predictions
    )


    precision = precision_score(
        y_validation,
        predictions,
        zero_division=0
    )


    recall = recall_score(
        y_validation,
        predictions,
        zero_division=0
    )


    f1 = f1_score(
        y_validation,
        predictions,
        zero_division=0
    )


    roc_auc = roc_auc_score(
        y_validation,
        probabilities
    )


    pr_auc = average_precision_score(
        y_validation,
        probabilities
    )


    logistic_tuning_results.append(
        {
            "C": c_value,
            "Accuracy": accuracy,
            "Fraud Precision": precision,
            "Fraud Recall": recall,
            "Fraud F1": f1,
            "ROC-AUC": roc_auc,
            "PR-AUC": pr_auc,
            "False Positives": fp,
            "False Negatives": fn
        }
    )


    # Select best configuration using PR-AUC
    if pr_auc > best_logistic_pr_auc:

        best_logistic_pr_auc = pr_auc

        best_logistic_settings = {
            "C": c_value
        }


logistic_tuning_results = pd.DataFrame(
    logistic_tuning_results
)


print("\nLOGISTIC REGRESSION TUNING RESULTS")


print(
    logistic_tuning_results
    .sort_values(
        "PR-AUC",
        ascending=False
    )
    .round(4)
    .to_string(index=False)
)


print("\nBEST LOGISTIC REGRESSION SETTINGS")

print(best_logistic_settings)


print(
    "Best Validation PR-AUC:",
    round(
        best_logistic_pr_auc,
        4
    )
)



# =========================================================
# 21. TUNE RANDOM FOREST
# =========================================================

print("\n# =========================================================")
print("# 21. TUNE RANDOM FOREST")
print("# =========================================================")


# Keep the search relatively small because Random Forest
# training is computationally expensive on this dataset.

rf_n_estimators = [
    900,
    1100,
    1300
]


rf_max_depths = [
    None,
    20,
    30
]


rf_tuning_results = []

best_rf_settings = None
best_rf_pr_auc = -1


total_combinations = (
    len(rf_n_estimators)
    * len(rf_max_depths)
)


current_combination = 0


for n_estimators in rf_n_estimators:

    for max_depth in rf_max_depths:

        current_combination += 1


        print(
            f"Testing {current_combination}/{total_combinations} | "
            f"n_estimators={n_estimators} | "
            f"max_depth={max_depth}"
        )


        model = Pipeline(
            steps=[
                (
                    "preprocessor",
                    clone(preprocessor)
                ),
                (
                    "classifier",
                    RandomForestClassifier(
                        n_estimators=n_estimators,
                        max_depth=max_depth,
                        class_weight="balanced",
                        random_state=42,
                        n_jobs=-1
                    )
                )
            ]
        )


        model.fit(
            X_train,
            y_train
        )


        predictions = model.predict(
            X_validation
        )


        probabilities = model.predict_proba(
            X_validation
        )[:, 1]


        cm = confusion_matrix(
            y_validation,
            predictions
        )

        tn, fp, fn, tp = cm.ravel()


        accuracy = accuracy_score(
            y_validation,
            predictions
        )


        precision = precision_score(
            y_validation,
            predictions,
            zero_division=0
        )


        recall = recall_score(
            y_validation,
            predictions,
            zero_division=0
        )


        f1 = f1_score(
            y_validation,
            predictions,
            zero_division=0
        )


        roc_auc = roc_auc_score(
            y_validation,
            probabilities
        )


        pr_auc = average_precision_score(
            y_validation,
            probabilities
        )


        rf_tuning_results.append(
            {
                "n_estimators": n_estimators,
                "max_depth": str(max_depth),
                "Accuracy": accuracy,
                "Fraud Precision": precision,
                "Fraud Recall": recall,
                "Fraud F1": f1,
                "ROC-AUC": roc_auc,
                "PR-AUC": pr_auc,
                "False Positives": fp,
                "False Negatives": fn
            }
        )


        # Select best configuration using PR-AUC
        if pr_auc > best_rf_pr_auc:

            best_rf_pr_auc = pr_auc

            best_rf_settings = {
                "n_estimators": n_estimators,
                "max_depth": max_depth
            }


rf_tuning_results = pd.DataFrame(
    rf_tuning_results
)


print("\nRANDOM FOREST TUNING RESULTS")


print(
    rf_tuning_results
    .sort_values(
        "PR-AUC",
        ascending=False
    )
    .round(4)
    .to_string(index=False)
)


print("\nBEST RANDOM FOREST SETTINGS")

print(best_rf_settings)


print(
    "Best Validation PR-AUC:",
    round(
        best_rf_pr_auc,
        4
    )
)



# =========================================================
# 22. TUNE XGBOOST
# =========================================================

print("\n# =========================================================")
print("# 22. TUNE XGBOOST")
print("# =========================================================")


negative_count = (
    y_train == 0
).sum()


positive_count = (
    y_train == 1
).sum()


balanced_weight = (
    negative_count
    / positive_count
)


print(
    "\nTraining scale_pos_weight:",
    round(
        balanced_weight,
        2
    )
)


xgb_n_estimators = [
    100,
    300,
    500
]


xgb_max_depths = [
    4,
    6,
    8
]


xgb_learning_rates = [
    0.05,
    0.1
]


xgb_tuning_results = []

best_xgb_settings = None
best_xgb_pr_auc = -1


total_combinations = (
    len(xgb_n_estimators)
    * len(xgb_max_depths)
    * len(xgb_learning_rates)
)


current_combination = 0


for n_estimators in xgb_n_estimators:

    for max_depth in xgb_max_depths:

        for learning_rate in xgb_learning_rates:

            current_combination += 1


            print(
                f"Testing {current_combination}/{total_combinations} | "
                f"n_estimators={n_estimators} | "
                f"max_depth={max_depth} | "
                f"learning_rate={learning_rate}"
            )


            model = Pipeline(
                steps=[
                    (
                        "preprocessor",
                        clone(preprocessor)
                    ),
                    (
                        "classifier",
                        XGBClassifier(
                            n_estimators=n_estimators,
                            max_depth=max_depth,
                            learning_rate=learning_rate,
                            scale_pos_weight=balanced_weight,
                            eval_metric="aucpr",
                            random_state=42,
                            n_jobs=-1
                        )
                    )
                ]
            )


            model.fit(
                X_train,
                y_train
            )


            predictions = model.predict(
                X_validation
            )


            probabilities = model.predict_proba(
                X_validation
            )[:, 1]


            cm = confusion_matrix(
                y_validation,
                predictions
            )

            tn, fp, fn, tp = cm.ravel()


            accuracy = accuracy_score(
                y_validation,
                predictions
            )


            precision = precision_score(
                y_validation,
                predictions,
                zero_division=0
            )


            recall = recall_score(
                y_validation,
                predictions,
                zero_division=0
            )


            f1 = f1_score(
                y_validation,
                predictions,
                zero_division=0
            )


            roc_auc = roc_auc_score(
                y_validation,
                probabilities
            )


            pr_auc = average_precision_score(
                y_validation,
                probabilities
            )


            xgb_tuning_results.append(
                {
                    "n_estimators": n_estimators,
                    "max_depth": max_depth,
                    "learning_rate": learning_rate,
                    "Accuracy": accuracy,
                    "Fraud Precision": precision,
                    "Fraud Recall": recall,
                    "Fraud F1": f1,
                    "ROC-AUC": roc_auc,
                    "PR-AUC": pr_auc,
                    "False Positives": fp,
                    "False Negatives": fn
                }
            )


            # Select best configuration using PR-AUC
            if pr_auc > best_xgb_pr_auc:

                best_xgb_pr_auc = pr_auc

                best_xgb_settings = {
                    "n_estimators": n_estimators,
                    "max_depth": max_depth,
                    "learning_rate": learning_rate
                }


xgb_tuning_results = pd.DataFrame(
    xgb_tuning_results
)


print("\nXGBOOST TUNING RESULTS")


print(
    xgb_tuning_results
    .sort_values(
        "PR-AUC",
        ascending=False
    )
    .round(4)
    .to_string(index=False)
)


print("\nBEST XGBOOST SETTINGS")

print(best_xgb_settings)


print(
    "Best Validation PR-AUC:",
    round(
        best_xgb_pr_auc,
        4
    )
)



# =========================================================
# 23. BEST VALIDATION SETTINGS
# =========================================================

print("\n# =========================================================")
print("# 23. BEST VALIDATION SETTINGS")
print("# =========================================================")


best_validation_results = pd.DataFrame(
    [
        {
            "Model": "Logistic Regression",

            "Best Settings": (
                "C="
                + str(
                    best_logistic_settings["C"]
                )
            ),

            "Validation PR-AUC":
                best_logistic_pr_auc
        },

        {
            "Model": "Random Forest",

            "Best Settings": (
                "n_estimators="
                + str(
                    best_rf_settings[
                        "n_estimators"
                    ]
                )
                + ", max_depth="
                + str(
                    best_rf_settings[
                        "max_depth"
                    ]
                )
            ),

            "Validation PR-AUC":
                best_rf_pr_auc
        },

        {
            "Model": "XGBoost",

            "Best Settings": (
                "n_estimators="
                + str(
                    best_xgb_settings[
                        "n_estimators"
                    ]
                )
                + ", max_depth="
                + str(
                    best_xgb_settings[
                        "max_depth"
                    ]
                )
                + ", learning_rate="
                + str(
                    best_xgb_settings[
                        "learning_rate"
                    ]
                )
            ),

            "Validation PR-AUC":
                best_xgb_pr_auc
        }
    ]
)


print(
    "\nBEST SETTINGS FOUND USING VALIDATION PR-AUC"
)


print(
    best_validation_results
    .sort_values(
        "Validation PR-AUC",
        ascending=False
    )
    .round(4)
    .to_string(index=False)
)

print("\n# =========================================================")
print("# 23B. SELECT FINAL MODEL USING VALIDATION PR-AUC")
print("# =========================================================")

# IMPORTANT:
# The final model must be selected using validation data,
# NOT the final fraudTest.csv dataset.
#
# The hyperparameters for each model have already been tuned
# in Sections 20 to 22.
#
# We now compare the three tuned models using PR-AUC on the
# untouched 30% validation split.


validation_candidates = []


# =========================================================
# LOGISTIC REGRESSION
# =========================================================

validation_logistic_model = Pipeline(
    steps=[
        (
            "preprocessor",
            clone(preprocessor)
        ),
        (
            "classifier",
            LogisticRegression(
                C=best_logistic_settings["C"],
                class_weight="balanced",
                max_iter=1000,
                random_state=42
            )
        )
    ]
)


validation_logistic_model.fit(
    X_train,
    y_train
)


logistic_validation_probabilities = (
    validation_logistic_model.predict_proba(
        X_validation
    )[:, 1]
)


logistic_validation_pr_auc = (
    average_precision_score(
        y_validation,
        logistic_validation_probabilities
    )
)


validation_candidates.append(
    {
        "Model": "Logistic Regression",
        "Validation PR-AUC":
            logistic_validation_pr_auc
    }
)


# =========================================================
# RANDOM FOREST
# =========================================================

validation_rf_model = Pipeline(
    steps=[
        (
            "preprocessor",
            clone(preprocessor)
        ),
        (
            "classifier",
            RandomForestClassifier(
                n_estimators=best_rf_settings[
                    "n_estimators"
                ],
                max_depth=best_rf_settings[
                    "max_depth"
                ],
                class_weight="balanced",
                random_state=42,
                n_jobs=-1
            )
        )
    ]
)


validation_rf_model.fit(
    X_train,
    y_train
)


rf_validation_probabilities = (
    validation_rf_model.predict_proba(
        X_validation
    )[:, 1]
)


rf_validation_pr_auc = (
    average_precision_score(
        y_validation,
        rf_validation_probabilities
    )
)


validation_candidates.append(
    {
        "Model": "Random Forest",
        "Validation PR-AUC":
            rf_validation_pr_auc
    }
)


# =========================================================
# XGBOOST
# =========================================================

validation_xgb_scale_pos_weight = (
    (y_train == 0).sum()
    / (y_train == 1).sum()
)


validation_xgb_model = Pipeline(
    steps=[
        (
            "preprocessor",
            clone(preprocessor)
        ),
        (
            "classifier",
            XGBClassifier(
                n_estimators=best_xgb_settings[
                    "n_estimators"
                ],
                max_depth=best_xgb_settings[
                    "max_depth"
                ],
                learning_rate=best_xgb_settings[
                    "learning_rate"
                ],
                scale_pos_weight=
                    validation_xgb_scale_pos_weight,
                eval_metric="aucpr",
                random_state=42,
                n_jobs=-1
            )
        )
    ]
)


validation_xgb_model.fit(
    X_train,
    y_train
)


xgb_validation_probabilities = (
    validation_xgb_model.predict_proba(
        X_validation
    )[:, 1]
)


xgb_validation_pr_auc = (
    average_precision_score(
        y_validation,
        xgb_validation_probabilities
    )
)


validation_candidates.append(
    {
        "Model": "XGBoost",
        "Validation PR-AUC":
            xgb_validation_pr_auc
    }
)


# =========================================================
# COMPARE MODELS
# =========================================================

validation_model_results = pd.DataFrame(
    validation_candidates
)


validation_model_results = (
    validation_model_results
    .sort_values(
        "Validation PR-AUC",
        ascending=False
    )
    .reset_index(drop=True)
)


print("\nVALIDATION MODEL COMPARISON")

print(
    validation_model_results
    .round(4)
    .to_string(index=False)
)


selected_model_name = (
    validation_model_results
    .iloc[0]["Model"]
)


print("\nSELECTED FINAL MODEL:")
print(selected_model_name)

print("\n# =========================================================")
print("# 23C. TUNE FRAUD DECISION THRESHOLDS")
print("# =========================================================")

# VeloraGate has three possible actions:
#
# ALLOW
#     Low-risk transaction.
#
# OTP
#     Suspicious enough to require additional verification.
#
# REVIEW
#     High-risk transaction requiring manual review.
#
# These thresholds MUST be created using validation data,
# not fraudTest.csv.


if selected_model_name == "Logistic Regression":

    threshold_model = validation_logistic_model

elif selected_model_name == "Random Forest":

    threshold_model = validation_rf_model

else:

    threshold_model = validation_xgb_model


validation_probabilities = (
    threshold_model.predict_proba(
        X_validation
    )[:, 1]
)


precision_curve, recall_curve, threshold_values = (
    precision_recall_curve(
        y_validation,
        validation_probabilities
    )
)


# =========================================================
# REVIEW THRESHOLD
# =========================================================

# Review is a stronger intervention.
# Therefore we use the threshold producing the best F1
# balance between precision and recall.


f1_curve = (
    2
    * precision_curve
    * recall_curve
    / np.clip(
        precision_curve + recall_curve,
        1e-9,
        None
    )
)


best_threshold_index = int(
    np.argmax(
        f1_curve[:-1]
    )
)


REVIEW_THRESHOLD = float(
    threshold_values[
        best_threshold_index
    ]
)


# =========================================================
# OTP THRESHOLD
# =========================================================

# OTP is less disruptive than manually holding a payment,
# so we favour high fraud recall.

TARGET_OTP_RECALL = 0.95


eligible_indexes = np.where(
    recall_curve[:-1]
    >= TARGET_OTP_RECALL
)[0]


if len(eligible_indexes) > 0:

    otp_index = eligible_indexes[-1]

    OTP_THRESHOLD = float(
        threshold_values[
            otp_index
        ]
    )

else:

    # Fallback if 95% recall cannot be reached.
    OTP_THRESHOLD = (
        REVIEW_THRESHOLD / 2
    )

    otp_index = None


# Make sure OTP threshold never exceeds review threshold.

OTP_THRESHOLD = min(
    OTP_THRESHOLD,
    REVIEW_THRESHOLD
)


print("\nVALIDATION THRESHOLDS")

print(
    "OTP threshold:",
    round(
        OTP_THRESHOLD,
        4
    )
)

print(
    "Review threshold:",
    round(
        REVIEW_THRESHOLD,
        4
    )
)


if otp_index is not None:

    print(
        "\nOTP validation recall:",
        round(
            recall_curve[
                otp_index
            ],
            4
        )
    )

    print(
        "OTP validation precision:",
        round(
            precision_curve[
                otp_index
            ],
            4
        )
    )


print(
    "\nReview validation recall:",
    round(
        recall_curve[
            best_threshold_index
        ],
        4
    )
)

print(
    "Review validation precision:",
    round(
        precision_curve[
            best_threshold_index
        ],
        4
    )
)

print(
    "Review validation F1:",
    round(
        f1_curve[
            best_threshold_index
        ],
        4
    )
)


print("\n# =========================================================")
print("# 24. RETRAIN SELECTED MODEL USING FULL TRAIN DATA")
print("# =========================================================")


X_full_train = train_df.drop(
    columns=["is_fraud"]
)


y_full_train = train_df[
    "is_fraud"
]


print("\nFULL TRAINING DATA")

print(
    "X shape:",
    X_full_train.shape
)

print(
    "Y shape:",
    y_full_train.shape
)


# =========================================================
# BUILD THE SELECTED FINAL MODEL
# =========================================================

if selected_model_name == "Logistic Regression":

    final_model = Pipeline(
        steps=[
            (
                "preprocessor",
                clone(preprocessor)
            ),
            (
                "classifier",
                LogisticRegression(
                    C=best_logistic_settings[
                        "C"
                    ],
                    class_weight="balanced",
                    max_iter=1000,
                    random_state=42
                )
            )
        ]
    )


elif selected_model_name == "Random Forest":

    final_model = Pipeline(
        steps=[
            (
                "preprocessor",
                clone(preprocessor)
            ),
            (
                "classifier",
                RandomForestClassifier(
                    n_estimators=
                        best_rf_settings[
                            "n_estimators"
                        ],

                    max_depth=
                        best_rf_settings[
                            "max_depth"
                        ],

                    class_weight="balanced",

                    random_state=42,

                    n_jobs=-1
                )
            )
        ]
    )


else:

    full_negative_count = (
        y_full_train == 0
    ).sum()

    full_positive_count = (
        y_full_train == 1
    ).sum()


    full_scale_pos_weight = (
        full_negative_count
        / full_positive_count
    )


    final_model = Pipeline(
        steps=[
            (
                "preprocessor",
                clone(preprocessor)
            ),
            (
                "classifier",
                XGBClassifier(
                    n_estimators=
                        best_xgb_settings[
                            "n_estimators"
                        ],

                    max_depth=
                        best_xgb_settings[
                            "max_depth"
                        ],

                    learning_rate=
                        best_xgb_settings[
                            "learning_rate"
                        ],

                    scale_pos_weight=
                        full_scale_pos_weight,

                    eval_metric="aucpr",

                    random_state=42,

                    n_jobs=-1
                )
            )
        ]
    )


# =========================================================
# RETRAIN USING ALL AVAILABLE TRAINING DATA
# =========================================================

final_model.fit(
    X_full_train,
    y_full_train
)


print(
    "\nFINAL MODEL RETRAINED SUCCESSFULLY"
)

print(
    "Selected model:",
    selected_model_name
)

print(
    "OTP threshold:",
    round(
        OTP_THRESHOLD,
        4
    )
)

print(
    "Review threshold:",
    round(
        REVIEW_THRESHOLD,
        4
    )
)


print("\n# =========================================================")
print("# 25. PREPARE FINAL TEST DATA")
print("# =========================================================")

X_final_test = test_df.drop(
    columns=["is_fraud"]
)

y_final_test = test_df["is_fraud"]


print("\nFINAL TEST DATA")
print("X shape:", X_final_test.shape)
print("Y shape:", y_final_test.shape)

print("\nFINAL TEST FRAUD DISTRIBUTION")
print(y_final_test.value_counts())

print("\nFINAL TEST FRAUD PERCENTAGE")
print(
    (y_final_test.value_counts(normalize=True) * 100)
    .round(4)
)


print("\n# =========================================================")
print("# 26. FINAL TEST EVALUATION USING DEPLOYMENT THRESHOLDS")
print("# =========================================================")


# =========================================================
# GENERATE FINAL FRAUD PROBABILITIES
# =========================================================

final_probabilities = (
    final_model
    .predict_proba(
        X_final_test
    )[:, 1]
)


# =========================================================
# APPLY VELORAGATE DECISION THRESHOLDS
# =========================================================
#
# ALLOW:
#     risk score < OTP_THRESHOLD
#
# OTP:
#     OTP_THRESHOLD <= risk score < REVIEW_THRESHOLD
#
# REVIEW:
#     risk score >= REVIEW_THRESHOLD
#
# For the binary evaluation below:
#
#     ALLOW        = 0
#     OTP / REVIEW = 1
#
# Therefore the binary metrics measure how well VeloraGate
# identifies transactions that should be challenged.
# =========================================================

final_predictions = np.select(
    [
        final_probabilities >= REVIEW_THRESHOLD,
        final_probabilities >= OTP_THRESHOLD
    ],
    [
        1,
        1
    ],
    default=0
)


# =========================================================
# CONFUSION MATRIX
# =========================================================

final_confusion_matrix = confusion_matrix(
    y_final_test,
    final_predictions
)


tn, fp, fn, tp = (
    final_confusion_matrix
    .ravel()
)


print(
    "\nFINAL TEST CONFUSION MATRIX"
)


print(
    final_confusion_matrix
)


print(
    "\nTrue Negatives:",
    tn
)


print(
    "False Positives:",
    fp
)


print(
    "False Negatives:",
    fn
)


print(
    "True Positives:",
    tp
)


# =========================================================
# FINAL METRICS
# =========================================================

final_accuracy = accuracy_score(
    y_final_test,
    final_predictions
)


final_precision = precision_score(
    y_final_test,
    final_predictions,
    zero_division=0
)


final_recall = recall_score(
    y_final_test,
    final_predictions,
    zero_division=0
)


final_f1 = f1_score(
    y_final_test,
    final_predictions,
    zero_division=0
)


final_roc_auc = roc_auc_score(
    y_final_test,
    final_probabilities
)


final_pr_auc = average_precision_score(
    y_final_test,
    final_probabilities
)


# =========================================================
# PRINT FINAL RESULTS
# =========================================================

print(
    "\nFINAL TEST RESULTS"
)


print(
    "Model:",
    selected_model_name
)


print(
    "Accuracy:",
    round(
        final_accuracy,
        4
    )
)


print(
    "Challenge Precision:",
    round(
        final_precision,
        4
    )
)


print(
    "Challenge Recall:",
    round(
        final_recall,
        4
    )
)


print(
    "Challenge F1:",
    round(
        final_f1,
        4
    )
)


print(
    "ROC-AUC:",
    round(
        final_roc_auc,
        4
    )
)


print(
    "PR-AUC:",
    round(
        final_pr_auc,
        4
    )
)


# =========================================================
# CLASSIFICATION REPORT
# =========================================================

print(
    "\nCLASSIFICATION REPORT"
)


print(
    classification_report(
        y_final_test,
        final_predictions,
        target_names=[
            "Legitimate / Allow",
            "Fraud / Challenged"
        ],
        digits=4,
        zero_division=0
    )
)


# =========================================================
# SHOW THRESHOLDS USED
# =========================================================

print(
    "\nTHRESHOLDS USED"
)


print(
    "OTP Threshold:",
    round(
        OTP_THRESHOLD,
        4
    )
)


print(
    "Review Threshold:",
    round(
        REVIEW_THRESHOLD,
        4
    )
)


# =========================================================
# STORE FINAL RESULTS FOR EXPORT
# =========================================================

final_results = pd.DataFrame(
    [
        {
            "Model":
                selected_model_name,

            "Accuracy":
                final_accuracy,

            "Challenge Precision":
                final_precision,

            "Challenge Recall":
                final_recall,

            "Challenge F1":
                final_f1,

            "ROC-AUC":
                final_roc_auc,

            "PR-AUC":
                final_pr_auc,

            "True Negatives":
                tn,

            "False Positives":
                fp,

            "False Negatives":
                fn,

            "True Positives":
                tp,

            "OTP Threshold":
                OTP_THRESHOLD,

            "Review Threshold":
                REVIEW_THRESHOLD
        }
    ]
)

print("\n# =========================================================")
print("# 26B. VELORAGATE RISK DECISIONS")
print("# =========================================================")


# =========================================================
# ASSIGN EACH TEST TRANSACTION TO A DECISION BAND
# =========================================================
#
# ALLOW:
#     risk score < OTP_THRESHOLD
#
# OTP:
#     OTP_THRESHOLD <= risk score < REVIEW_THRESHOLD
#
# REVIEW:
#     risk score >= REVIEW_THRESHOLD
# =========================================================

test_bands = np.select(
    [
        final_probabilities >= REVIEW_THRESHOLD,
        final_probabilities >= OTP_THRESHOLD
    ],
    [
        "review",
        "otp"
    ],
    default="allow"
)


# =========================================================
# COUNT TRANSACTIONS IN EACH DECISION BAND
# =========================================================

print(
    "\nTEST TRANSACTIONS BY DECISION"
)


for decision in [
    "allow",
    "otp",
    "review"
]:

    decision_mask = (
        test_bands == decision
    )

    transaction_count = int(
        decision_mask.sum()
    )

    percentage = (
        decision_mask.mean()
        * 100
    )

    fraud_count = int(
        y_final_test[
            decision_mask
        ].sum()
    )

    print(
        "\n",
        decision.upper()
    )

    print(
        "Transactions:",
        transaction_count
    )

    print(
        "Percentage:",
        round(
            percentage,
            2
        ),
        "%"
    )

    print(
        "Fraud transactions:",
        fraud_count
    )


# =========================================================
# FRAUD CHALLENGED
# =========================================================
#
# Any transaction sent to OTP or REVIEW is considered
# "challenged".
#
# This measures how many actual fraud cases were stopped
# from simply being allowed through.
# =========================================================

challenged_mask = (
    test_bands != "allow"
)


fraud_challenged = int(
    y_final_test[
        challenged_mask
    ].sum()
)


total_fraud = int(
    y_final_test.sum()
)


if total_fraud > 0:

    fraud_challenged_percentage = (
        fraud_challenged
        / total_fraud
        * 100
    )

else:

    fraud_challenged_percentage = 0


print(
    "\nFRAUD SENT TO OTP OR REVIEW:"
)

print(
    fraud_challenged,
    "out of",
    total_fraud
)

print(
    "Percentage:",
    round(
        fraud_challenged_percentage,
        2
    ),
    "%"
)


# =========================================================
# DECISION BAND QUALITY
# =========================================================
#
# This section comes from fraud_detection1.py.
#
# Instead of only counting transactions, we check whether
# the OTP and REVIEW bands actually concentrate fraud.
#
# Fraud rate:
#     fraud transactions / transactions in that band
#
# Lift:
#     fraud rate in band / overall population fraud rate
#
# Higher lift means that the band is much more concentrated
# with fraud than the overall transaction population.
# =========================================================

base_fraud_rate = (
    y_final_test.mean()
)


print(
    "\nDECISION BAND QUALITY"
)


print(
    "Band".ljust(10)
    + "Transactions".rjust(14)
    + "Share".rjust(10)
    + "Fraud".rjust(9)
    + "Fraud rate".rjust(13)
    + "Lift".rjust(9)
)


for decision in [
    "allow",
    "otp",
    "review"
]:

    mask = (
        test_bands == decision
    )

    count = int(
        mask.sum()
    )

    fraud = int(
        y_final_test[
            mask
        ].sum()
    )

    if count > 0:

        fraud_rate = (
            fraud / count
        )

    else:

        fraud_rate = 0


    if base_fraud_rate > 0:

        lift = (
            fraud_rate
            / base_fraud_rate
        )

    else:

        lift = 0


    print(
        decision.ljust(10)
        + f"{count:,}".rjust(14)
        + f"{100 * count / len(y_final_test):.2f}%".rjust(10)
        + f"{fraud:,}".rjust(9)
        + f"{100 * fraud_rate:.2f}%".rjust(13)
        + f"{lift:.1f}x".rjust(9)
    )


print(
    "\nPopulation fraud rate:",
    round(
        100 * base_fraud_rate,
        3
    ),
    "%"
)


review_mask = (
    test_bands == "review"
)


challenged_mask = (
    test_bands != "allow"
)


if total_fraud > 0:

    fraud_caught_review_only = (
        100
        * y_final_test[
            review_mask
        ].sum()
        / total_fraud
    )

    fraud_caught_review_and_otp = (
        100
        * y_final_test[
            challenged_mask
        ].sum()
        / total_fraud
    )

else:

    fraud_caught_review_only = 0
    fraud_caught_review_and_otp = 0


customer_friction_percentage = (
    100
    * challenged_mask.mean()
)


print(
    "\nFraud caught by review alone:",
    round(
        fraud_caught_review_only,
        1
    ),
    "%"
)


print(
    "Fraud caught by review plus OTP:",
    round(
        fraud_caught_review_and_otp,
        1
    ),
    "%"
)


print(
    "Customers experiencing any friction(Transactions requiring extra verification (otp + review)):",
    round(
        customer_friction_percentage,
        2
    ),
    "%"
)

print("\n# =========================================================")
print("# 26C. EXPORT INDIVIDUAL TRANSACTION DECISIONS")
print("# =========================================================")


# =========================================================
# CREATE FULL TRANSACTION DECISION TABLE
# =========================================================
#
# raw_test_df contains the ORIGINAL test transaction rows.
#
# We now attach:
#
#     fraud_risk_score
#     fraud_risk_percent
#     decision
#
# to every transaction.
# =========================================================

decision_details = pd.read_csv(
    "machine_learning/data/fraudTest.csv"
)


decision_details[
    "fraud_risk_score"
] = (
    final_probabilities
)


decision_details[
    "fraud_risk_percent"
] = (
    final_probabilities
    * 100
)


decision_details[
    "decision"
] = (
    test_bands
)


decision_details[
    "decision"
] = (
    decision_details[
        "decision"
    ]
    .str.upper()
)


# =========================================================
# SPLIT TRANSACTIONS INTO THE THREE DECISION BANDS
# =========================================================

allow_transactions = (
    decision_details[
        decision_details[
            "decision"
        ]
        == "ALLOW"
    ]
    .copy()
)


otp_transactions = (
    decision_details[
        decision_details[
            "decision"
        ]
        == "OTP"
    ]
    .copy()
)


review_transactions = (
    decision_details[
        decision_details[
            "decision"
        ]
        == "REVIEW"
    ]
    .copy()
)


# =========================================================
# PRINT NUMBER OF TRANSACTIONS IN EACH BAND
# =========================================================

print(
    "\nTRANSACTION ROW COUNTS"
)


print(
    "ALLOW:",
    len(
        allow_transactions
    )
)


print(
    "OTP:",
    len(
        otp_transactions
    )
)


print(
    "REVIEW:",
    len(
        review_transactions
    )
)


# =========================================================
# PRINT SAMPLE ROWS
# =========================================================
#
# We only show the first 10 in the terminal because the
# complete dataset may contain hundreds of thousands of rows.
#
# The full results will be exported to Excel below.
# =========================================================

print(
    "\nFIRST 5 ALLOW TRANSACTIONS"
)


print(
    allow_transactions
    .head(5)
    .to_string(
        index=False
    )
)


print(
    "\nFIRST 5 OTP TRANSACTIONS"
)


print(
    otp_transactions
    .head(5)
    .to_string(
        index=False
    )
)


print(
    "\nFIRST 5 REVIEW TRANSACTIONS"
)


print(
    review_transactions
    .head(5)
    .to_string(
        index=False
    )
)


# =========================================================
# EXPORT THE THREE DECISION BANDS TO EXCEL
# =========================================================
#
# Excel workbook:
#
#     fraud_transaction_decisions.xlsx
#
# Sheets:
#
#     ALLOW
#     OTP
#     REVIEW
#
# Every row contains the original transaction information
# plus:
#
#     fraud_risk_score
#     fraud_risk_percent
#     decision
# =========================================================

from pathlib import Path


TRANSACTION_OUTPUT_DIR = Path(
    "machine_learning/results"
)


TRANSACTION_OUTPUT_DIR.mkdir(
    parents=True,
    exist_ok=True
)


TRANSACTION_OUTPUT_FILE = (
    TRANSACTION_OUTPUT_DIR
    / "fraud_transaction_decisions.xlsx"
)


with pd.ExcelWriter(
    TRANSACTION_OUTPUT_FILE,
    engine="openpyxl"
) as writer:

    allow_transactions.to_excel(
        writer,
        sheet_name="ALLOW",
        index=False
    )

    otp_transactions.to_excel(
        writer,
        sheet_name="OTP",
        index=False
    )

    review_transactions.to_excel(
        writer,
        sheet_name="REVIEW",
        index=False
    )


print(
    "\nTRANSACTION DECISION EXCEL CREATED:"
)


print(
    TRANSACTION_OUTPUT_FILE
)

print("\n# =========================================================")
print("# 27. FEATURE IMPORTANCE")
print("# =========================================================")


from sklearn.inspection import permutation_importance


importance_sample_size = min(
    50000,
    len(X_final_test)
)


importance_result = permutation_importance(
    final_model,

    X_final_test.iloc[
        :importance_sample_size
    ],

    y_final_test.iloc[
        :importance_sample_size
    ],

    scoring="average_precision",

    n_repeats=3,

    random_state=42
)


feature_importance = pd.DataFrame(
    {
        "Feature":
            X_final_test.columns,

        "Importance":
            importance_result.importances_mean
    }
)


feature_importance = (
    feature_importance
    .sort_values(
        "Importance",
        ascending=False
    )
    .reset_index(drop=True)
)


print(
    "\nFEATURE IMPORTANCE"
)

print(
    feature_importance
    .round(4)
    .to_string(index=False)
)

print("\n# =========================================================")
print("# 28. EXPORT FINAL MODEL")
print("# =========================================================")


import json
import joblib

from pathlib import Path


MODEL_DIR = Path(
    "machine_learning/models"
)


MODEL_DIR.mkdir(
    parents=True,
    exist_ok=True
)


model_bundle = {

    "model":
        final_model,

    "model_name":
        selected_model_name,

    "feature_order":
        X_final_test.columns.tolist(),

    "categorical_features":
        categorical_features,

    "numeric_features":
        numeric_features,

    "known_categories":
        sorted(
            train_df[
                "category"
            ].unique().tolist()
        ),

    "otp_threshold":
        float(
            OTP_THRESHOLD
        ),

    "review_threshold":
        float(
            REVIEW_THRESHOLD
        ),

    "model_version":
        "fraud-v1",

    "trained_rows":
        int(
            len(
                X_full_train
            )
        ),

    "test_pr_auc":
        float(
            final_pr_auc
        ),

    "test_roc_auc":
        float(
            final_roc_auc
        )
}


joblib.dump(
    model_bundle,

    MODEL_DIR
    / "fraud_model.joblib"
)


metadata = {

    key: value

    for key, value
    in model_bundle.items()

    if key != "model"
}


with open(
    MODEL_DIR
    / "fraud_model_metadata.json",

    "w"
) as metadata_file:

    json.dump(
        metadata,
        metadata_file,
        indent=2
    )


final_results.round(
    4
).to_csv(

    MODEL_DIR
    / "model_comparison.csv",

    index=False
)


feature_importance.round(
    4
).to_csv(

    MODEL_DIR
    / "feature_importance.csv",

    index=False
)


print(
    "\nSAVED MODEL:"
)

print(
    MODEL_DIR
    / "fraud_model.joblib"
)


print(
    "\nSAVED METADATA:"
)

print(
    MODEL_DIR
    / "fraud_model_metadata.json"
)


print("\n# =========================================================")
print("# 29. DEFINE SINGLE-TRANSACTION SCORING")
print("# =========================================================")


NO_PREVIOUS_TRANSACTION = -1


# =========================================================
# CALCULATE TIME SINCE PREVIOUS TRANSACTION
# =========================================================

def seconds_since_previous(
    transaction,
    timestamp
):

    last_timestamp = transaction.get(
        "last_transaction_timestamp"
    )


    # If the previous transaction timestamp is supplied,
    # calculate the gap automatically.
    if last_timestamp is not None:

        previous_timestamp = pd.to_datetime(
            last_timestamp
        )


        if pd.isna(
            previous_timestamp
        ):

            return (
                NO_PREVIOUS_TRANSACTION
            )


        gap_seconds = (
            timestamp
            - previous_timestamp
        ).total_seconds()


        # A previous transaction cannot occur
        # after the current transaction.
        if gap_seconds < 0:

            return (
                NO_PREVIOUS_TRANSACTION
            )


        return float(
            gap_seconds
        )


    # Alternatively, allow the gap to be supplied directly.
    supplied_gap = transaction.get(
        "seconds_since_previous_transaction"
    )


    if supplied_gap is None:

        return (
            NO_PREVIOUS_TRANSACTION
        )


    return float(
        supplied_gap
    )


# =========================================================
# DEFINE TRANSACTION SCORING FUNCTION
# =========================================================

def score_transaction(
    transaction,
    bundle=None
):

    # Use the currently loaded model bundle
    # unless another model bundle is supplied.
    if bundle is None:

        bundle = model_bundle


    # =====================================================
    # VALIDATE REQUIRED INPUTS
    # =====================================================

    required_fields = [
        "timestamp",
        "category",
        "amount",
        "customer_age"
    ]


    missing_fields = [
        field
        for field in required_fields
        if field not in transaction
    ]


    if missing_fields:

        raise ValueError(
            "Missing required transaction fields: "
            + ", ".join(
                missing_fields
            )
        )


    # =====================================================
    # CONVERT TRANSACTION TIMESTAMP
    # =====================================================

    timestamp = pd.to_datetime(
        transaction[
            "timestamp"
        ]
    )


    if pd.isna(
        timestamp
    ):

        raise ValueError(
            "Invalid transaction timestamp."
        )


    # =====================================================
    # CALCULATE TRANSACTION VELOCITY
    # =====================================================

    transaction_gap = (
        seconds_since_previous(
            transaction,
            timestamp
        )
    )


    # =====================================================
    # BUILD MODEL FEATURE ROW
    # =====================================================

    feature_row = pd.DataFrame(
        [
            {
                "category":
                    transaction[
                        "category"
                    ],

                "amt":
                    float(
                        transaction[
                            "amount"
                        ]
                    ),

                "hour":
                    timestamp.hour,

                "minute":
                    timestamp.minute,

                "second":
                    timestamp.second,

                "day_of_week":
                    timestamp.dayofweek,

                "month":
                    timestamp.month,

                "age":
                    int(
                        transaction[
                            "customer_age"
                        ]
                    ),

                "seconds_since_previous_transaction":
                    transaction_gap
            }
        ]
    )


    # Ensure feature order matches training.
    feature_row = feature_row[
        bundle[
            "feature_order"
        ]
    ]


    # =====================================================
    # GENERATE FRAUD RISK SCORE
    # =====================================================

    risk_score = float(
        bundle[
            "model"
        ]
        .predict_proba(
            feature_row
        )[0, 1]
    )


    # =====================================================
    # APPLY VELORAGATE DECISION THRESHOLDS
    # =====================================================

    if (
        risk_score
        >= bundle[
            "review_threshold"
        ]
    ):

        decision = "review"


    elif (
        risk_score
        >= bundle[
            "otp_threshold"
        ]
    ):

        decision = "otp"


    else:

        decision = "allow"


    # =====================================================
    # RETURN RESULT
    # =====================================================

    return {

        "risk_score":
            round(
                risk_score,
                4
            ),

        "decision":
            decision,

        "otp_threshold":
            round(
                float(
                    bundle[
                        "otp_threshold"
                    ]
                ),
                4
            ),

        "review_threshold":
            round(
                float(
                    bundle[
                        "review_threshold"
                    ]
                ),
                4
            ),

        "model_version":
            bundle[
                "model_version"
            ],

        "model_name":
            bundle[
                "model_name"
            ]
    }


# =========================================================
# 30. TEST SINGLE-TRANSACTION SCORING
# =========================================================

test_transactions = [
    {
        "label": "Normal shopping net purchase",
        "timestamp": "2020-06-21 14:30:00",
        "category": "shopping_net",
        "amount": 20,
        "customer_age": 30,
        "seconds_since_previous_transaction": 7200
    },

    {
        "label": "Suspicious shopping net purchase",
        "timestamp": "2020-06-21 23:45:00",
        "category": "shopping_net",
        "amount": 500,
        "customer_age": 30,
        "seconds_since_previous_transaction": 120
    },

    {
        "label": "High-risk shopping net purchase",
        "timestamp": "2020-06-22 02:15:00",
        "category": "shopping_net",
        "amount": 1000,
        "customer_age": 30,
        "seconds_since_previous_transaction": 30
    }
]


for transaction in test_transactions:

    result = score_transaction(
        transaction
    )

    print("\n----------------------------------------")
    print(transaction["label"])
    print("----------------------------------------")

    print(
        "Category:",
        transaction["category"]
    )

    print(
        "Amount:",
        transaction["amount"]
    )

    print(
        "Timestamp:",
        transaction["timestamp"]
    )

    print(
        "Seconds since previous transaction:",
        transaction["seconds_since_previous_transaction"]
    )

    print(
        "Risk score:",
        result["risk_score"]
    )

    print(
        "Decision:",
        result["decision"]
    )

    print(
        "OTP threshold:",
        result["otp_threshold"]
    )

    print(
        "Review threshold:",
        result["review_threshold"]
    )


print("\n# =========================================================")
print("# TOTAL SCRIPT RUNTIME")
print("# =========================================================")

script_end_time = time.perf_counter()

total_runtime_seconds = (
    script_end_time
    - script_start_time
)

total_runtime_minutes = (
    total_runtime_seconds
    / 60
)

total_runtime_hours = (
    total_runtime_minutes
    / 60
)

print(
    "Total runtime:",
    round(total_runtime_seconds, 2),
    "seconds"
)

print(
    "Total runtime:",
    round(total_runtime_minutes, 2),
    "minutes"
)

print(
    "Total runtime:",
    round(total_runtime_hours, 2),
    "hours"
)