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
best_logistic_f1 = -1


for c_value in logistic_c_values:

    model = Pipeline(
        steps=[
            (
                "preprocessor",
                preprocessor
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


    if f1 > best_logistic_f1:

        best_logistic_f1 = f1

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
        "Fraud F1",
        ascending=False
    )
    .round(4)
    .to_string(index=False)
)


print("\nBEST LOGISTIC REGRESSION SETTINGS")
print(best_logistic_settings)

print(
    "Best Validation F1:",
    round(best_logistic_f1, 4)
)


print("\n# =========================================================")
print("# 21. TUNE RANDOM FOREST")
print("# =========================================================")

rf_n_estimators = [
    200,
    250,
    400,
    450,
    500
]

rf_max_depths = [
    None,
    20
]

rf_tuning_results = []

best_rf_settings = None
best_rf_f1 = -1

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
                    preprocessor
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

        if f1 > best_rf_f1:

            best_rf_f1 = f1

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
        "Fraud F1",
        ascending=False
    )
    .round(4)
    .to_string(index=False)
)


print("\nBEST RANDOM FOREST SETTINGS")
print(best_rf_settings)

print(
    "Best Validation F1:",
    round(best_rf_f1, 4)
)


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
    round(balanced_weight, 2)
)


xgb_n_estimators = [
    300,
    350,
    400,
    450,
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
best_xgb_f1 = -1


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
                        preprocessor
                    ),
                    (
                        "classifier",
                        XGBClassifier(
                            n_estimators=n_estimators,
                            max_depth=max_depth,
                            learning_rate=learning_rate,
                            scale_pos_weight=balanced_weight,
                            eval_metric="logloss",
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


            if f1 > best_xgb_f1:

                best_xgb_f1 = f1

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
        "Fraud F1",
        ascending=False
    )
    .round(4)
    .to_string(index=False)
)


print("\nBEST XGBOOST SETTINGS")
print(best_xgb_settings)

print(
    "Best Validation F1:",
    round(best_xgb_f1, 4)
)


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
            "Validation F1": best_logistic_f1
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
            "Validation F1": best_rf_f1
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
            "Validation F1": best_xgb_f1
        }
    ]
)


print("\nBEST SETTINGS FOUND USING VALIDATION DATA")

print(
    best_validation_results
    .round(4)
    .to_string(index=False)
)


print("\n# =========================================================")
print("# 24. RETRAIN BEST MODELS USING FULL FRAUD TRAIN DATA")
print("# =========================================================")

X_full_train = train_df.drop(
    columns=["is_fraud"]
)

y_full_train = train_df["is_fraud"]


print("\nFULL FRAUD TRAIN DATA FOR FINAL RETRAINING")
print("X shape:", X_full_train.shape)
print("Y shape:", y_full_train.shape)


final_logistic_model = Pipeline(
    steps=[
        (
            "preprocessor",
            preprocessor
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


final_logistic_model.fit(
    X_full_train,
    y_full_train
)


final_rf_model = Pipeline(
    steps=[
        (
            "preprocessor",
            preprocessor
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


final_rf_model.fit(
    X_full_train,
    y_full_train
)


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


final_xgb_model = Pipeline(
    steps=[
        (
            "preprocessor",
            preprocessor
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
                scale_pos_weight=full_scale_pos_weight,
                eval_metric="logloss",
                random_state=42,
                n_jobs=-1
            )
        )
    ]
)


final_xgb_model.fit(
    X_full_train,
    y_full_train
)


print("\nFINAL MODELS RETRAINED SUCCESSFULLY")

print("\nLogistic Regression:")
print(best_logistic_settings)

print("\nRandom Forest:")
print(best_rf_settings)

print("\nXGBoost:")
print(best_xgb_settings)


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
print("# 26. FINAL TEST EVALUATION")
print("# =========================================================")

final_models = {
    "Logistic Regression": final_logistic_model,
    "Random Forest": final_rf_model,
    "XGBoost": final_xgb_model
}

final_results = []

total_models = len(final_models)

for model_number, (model_name, model) in enumerate(
    final_models.items(),
    start=1
):

    print(
        f"\nEvaluating {model_number}/{total_models}: "
        f"{model_name}..."
    )

    predictions = model.predict(
        X_final_test
    )

    probabilities = model.predict_proba(
        X_final_test
    )[:, 1]

    cm = confusion_matrix(
        y_final_test,
        predictions
    )

    tn, fp, fn, tp = cm.ravel()

    final_results.append(
        {
            "Model": model_name,
            "Accuracy": accuracy_score(
                y_final_test,
                predictions
            ),
            "Fraud Precision": precision_score(
                y_final_test,
                predictions,
                zero_division=0
            ),
            "Fraud Recall": recall_score(
                y_final_test,
                predictions,
                zero_division=0
            ),
            "Fraud F1": f1_score(
                y_final_test,
                predictions,
                zero_division=0
            ),
            "ROC-AUC": roc_auc_score(
                y_final_test,
                probabilities
            ),
            "PR-AUC": average_precision_score(
                y_final_test,
                probabilities
            ),
            "True Negatives": tn,
            "False Positives": fp,
            "False Negatives": fn,
            "True Positives": tp
        }
    )

    print(
        f"Completed {model_number}/{total_models}: "
        f"{model_name}"
    )


final_results = pd.DataFrame(
    final_results
)


print("\nFINAL TEST RESULTS")

print(
    final_results
    .round(4)
    .to_string(index=False)
)