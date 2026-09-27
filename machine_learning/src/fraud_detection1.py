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

from sklearn.base import clone

print("\n# =========================================================")
print("# 26B. WHAT DID THE TUNING ACTUALLY BUY US?")
print("# =========================================================")

# Sections 20 to 22 ran 45 model fits. This section measures whether that
# was worth doing, by fitting each model once at library defaults and
# comparing against the tuned version on the same test data.
#
# Two baselines are reported, because a single one would mislead:
#
#   Untuned, no imbalance handling
#       Pure library defaults. On 0.58% fraud this collapses, because the
#       model minimises error by predicting "legitimate" almost always.
#       It shows the cost of ignoring the imbalance, not the value of
#       hyperparameter tuning.
#
#   Untuned, imbalance handled
#       Defaults everywhere EXCEPT class_weight / scale_pos_weight. This
#       is the fair comparison: only the parameters we actually tuned are
#       allowed to differ, so the gap is attributable to the tuning.

baseline_scale_pos_weight = (
    (y_full_train == 0).sum() / (y_full_train == 1).sum()
)


baseline_models = {

    "Logistic Regression": {
        "no_imbalance": LogisticRegression(
            max_iter=1000,
            random_state=42
        ),
        "with_imbalance": LogisticRegression(
            class_weight="balanced",
            max_iter=1000,
            random_state=42
        )
    },

    "Random Forest": {
        "no_imbalance": RandomForestClassifier(
            random_state=42,
            n_jobs=-1
        ),
        "with_imbalance": RandomForestClassifier(
            class_weight="balanced",
            random_state=42,
            n_jobs=-1
        )
    },

    "XGBoost": {
        "no_imbalance": XGBClassifier(
            eval_metric="aucpr",
            random_state=42,
            n_jobs=-1
        ),
        "with_imbalance": XGBClassifier(
            scale_pos_weight=baseline_scale_pos_weight,
            eval_metric="aucpr",
            random_state=42,
            n_jobs=-1
        )
    }
}


comparison_rows = []


for model_name, variants in baseline_models.items():

    for variant_name, classifier in variants.items():

        print(
            "Fitting baseline: "
            + model_name
            + " ("
            + variant_name.replace("_", " ")
            + ")..."
        )

        baseline_pipeline = Pipeline(
            steps=[
                (
                    "preprocessor",
                    clone(preprocessor)
                ),
                (
                    "classifier",
                    classifier
                )
            ]
        )

        baseline_pipeline.fit(
            X_full_train,
            y_full_train
        )

        baseline_predictions = baseline_pipeline.predict(X_final_test)
        baseline_probabilities = baseline_pipeline.predict_proba(X_final_test)[:, 1]

        comparison_rows.append(
            {
                "Model": model_name,
                "Setup": (
                    "Untuned, no imbalance handling"
                    if variant_name == "no_imbalance"
                    else "Untuned, imbalance handled"
                ),
                "Fraud Precision": precision_score(
                    y_final_test, baseline_predictions, zero_division=0
                ),
                "Fraud Recall": recall_score(
                    y_final_test, baseline_predictions, zero_division=0
                ),
                "Fraud F1": f1_score(
                    y_final_test, baseline_predictions, zero_division=0
                ),
                "PR-AUC": average_precision_score(
                    y_final_test, baseline_probabilities
                )
            }
        )


# Add the tuned results already computed in section 26.

for _, tuned_row in final_results.iterrows():

    comparison_rows.append(
        {
            "Model": tuned_row["Model"],
            "Setup": "Tuned hyperparameters",
            "Fraud Precision": tuned_row["Fraud Precision"],
            "Fraud Recall": tuned_row["Fraud Recall"],
            "Fraud F1": tuned_row["Fraud F1"],
            "PR-AUC": tuned_row["PR-AUC"]
        }
    )


tuning_comparison = pd.DataFrame(comparison_rows)

setup_order = [
    "Untuned, no imbalance handling",
    "Untuned, imbalance handled",
    "Tuned hyperparameters"
]

tuning_comparison["Setup"] = pd.Categorical(
    tuning_comparison["Setup"],
    categories=setup_order,
    ordered=True
)

tuning_comparison = tuning_comparison.sort_values(
    ["Model", "Setup"]
)


print("\nUNTUNED VERSUS TUNED, MEASURED ON THE SAME TEST DATA")

print(
    tuning_comparison
    .round(4)
    .to_string(index=False)
)


# The headline number: how much did tuning move PR-AUC for each model,
# measured against the fair baseline rather than the collapsed one.

print("\nGAIN FROM HYPERPARAMETER TUNING (fair baseline)")

for model_name in baseline_models:

    fair_baseline = tuning_comparison[
        (tuning_comparison["Model"] == model_name)
        & (tuning_comparison["Setup"] == "Untuned, imbalance handled")
    ]["PR-AUC"].iloc[0]

    tuned_value = tuning_comparison[
        (tuning_comparison["Model"] == model_name)
        & (tuning_comparison["Setup"] == "Tuned hyperparameters")
    ]["PR-AUC"].iloc[0]

    print(
        "  "
        + model_name.ljust(22)
        + str(round(fair_baseline, 4)).rjust(8)
        + "  ->  "
        + str(round(tuned_value, 4)).ljust(8)
        + "  ("
        + ("+" if tuned_value >= fair_baseline else "")
        + str(round(100 * (tuned_value - fair_baseline) / fair_baseline, 1))
        + "%)"
    )


tuning_comparison.round(4).to_csv(
    "machine_learning/models/tuning_comparison.csv",
    index=False
)

print("\nSaved: machine_learning/models/tuning_comparison.csv")


print("\n# =========================================================")
print("# 27. SELECT THE FINAL MODEL")
print("# =========================================================")

# PR-AUC decides, not accuracy or F1.
#
# Accuracy cannot separate these models: always predicting "legitimate"
# already scores above 99% on this data. F1 depends entirely on where the
# default 0.5 cut-off happens to fall, and that cut-off is arbitrary for
# an imbalanced problem — we tune it in the next section anyway.
#
# PR-AUC summarises the precision and recall trade-off across every
# possible threshold, measured only on the fraud class we care about.

best_final_row = final_results.loc[
    final_results["PR-AUC"].idxmax()
]

selected_model_name = best_final_row["Model"]

selected_model = final_models[
    selected_model_name
]


print("\nSELECTED MODEL")
print("Model:  ", selected_model_name)
print("PR-AUC: ", round(best_final_row["PR-AUC"], 4))
print("ROC-AUC:", round(best_final_row["ROC-AUC"], 4))
print("Fraud F1 at 0.5:", round(best_final_row["Fraud F1"], 4))


print("\n# =========================================================")
print("# 28. TUNE THE DECISION THRESHOLDS")
print("# =========================================================")

# Sections 20 to 22 tuned the model's hyperparameters. This section tunes
# the decision boundary, which is a separate question and matters just as
# much on imbalanced data.
#
# VeloraGate needs TWO thresholds, not one, because the payment flow has
# three outcomes:
#
#     allow   - the payment proceeds untouched
#     otp     - the customer verifies with a one-time password
#     review  - the payment is held for an administrator
#
# An OTP is a cheap intervention, so it fires at a lower score.
# A review stops a payment, so it demands more confidence.
#
# IMPORTANT: thresholds must come from data the model has not trained on.
# The models in section 24 were retrained on the FULL training file, which
# includes the 30% validation split, so they cannot be used here. We refit
# the selected configuration on the 70% split only and read the thresholds
# off the untouched 30%. The test file remains untouched by any tuning.

import numpy as np

from sklearn.base import clone

from sklearn.metrics import precision_recall_curve


# A scikit-learn Pipeline fits its steps in place rather than copying them,
# so every pipeline built from the shared "preprocessor" object points at
# the SAME encoder and scaler. Refitting the model below on the 70% split
# would therefore re-fit that shared object, and the final models from
# section 24 would silently start using a scaler fitted on 70% of the data.
#
# clone() gives this section its own unfitted copy, leaving the models
# selected in section 24 exactly as they were evaluated.

threshold_preprocessor = clone(preprocessor)


if selected_model_name == "Logistic Regression":

    threshold_model = Pipeline(
        steps=[
            (
                "preprocessor",
                threshold_preprocessor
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

elif selected_model_name == "Random Forest":

    threshold_model = Pipeline(
        steps=[
            (
                "preprocessor",
                threshold_preprocessor
            ),
            (
                "classifier",
                RandomForestClassifier(
                    n_estimators=best_rf_settings["n_estimators"],
                    max_depth=best_rf_settings["max_depth"],
                    class_weight="balanced",
                    random_state=42,
                    n_jobs=-1
                )
            )
        ]
    )

else:

    threshold_scale_pos_weight = (
        (y_train == 0).sum() / (y_train == 1).sum()
    )

    threshold_model = Pipeline(
        steps=[
            (
                "preprocessor",
                threshold_preprocessor
            ),
            (
                "classifier",
                XGBClassifier(
                    n_estimators=best_xgb_settings["n_estimators"],
                    max_depth=best_xgb_settings["max_depth"],
                    learning_rate=best_xgb_settings["learning_rate"],
                    scale_pos_weight=threshold_scale_pos_weight,
                    eval_metric="aucpr",
                    random_state=42,
                    n_jobs=-1
                )
            )
        ]
    )


print(
    "\nRefitting "
    + selected_model_name
    + " on the 70% split to derive thresholds..."
)

threshold_model.fit(
    X_train,
    y_train
)

validation_probabilities = threshold_model.predict_proba(
    X_validation
)[:, 1]


precision_curve, recall_curve, threshold_values = precision_recall_curve(
    y_validation,
    validation_probabilities
)


# Review threshold: the point with the best balance of precision and
# recall. Holding a payment inconveniences a real customer, so precision
# carries more weight at this end of the scale.

f1_curve = (
    2 * precision_curve * recall_curve
    / np.clip(precision_curve + recall_curve, 1e-9, None)
)

best_threshold_index = int(
    np.argmax(f1_curve[:-1])
)

REVIEW_THRESHOLD = float(
    threshold_values[best_threshold_index]
)


# OTP threshold: the lowest score that still catches the target share of
# fraud. More false positives are acceptable here, because the cost is one
# extra verification step rather than a refused payment.

TARGET_OTP_RECALL = 0.95

eligible_indexes = np.where(
    recall_curve[:-1] >= TARGET_OTP_RECALL
)[0]

if len(eligible_indexes) > 0:
    OTP_THRESHOLD = float(
        threshold_values[eligible_indexes[-1]]
    )
else:
    OTP_THRESHOLD = REVIEW_THRESHOLD / 2


print("\nTHRESHOLDS DERIVED ON THE 30% VALIDATION SPLIT")

print(
    "OTP step-up : "
    + str(round(OTP_THRESHOLD, 4))
    + "   (recall "
    + str(round(recall_curve[eligible_indexes[-1]], 3))
    + ", precision "
    + str(round(precision_curve[eligible_indexes[-1]], 3))
    + ")"
)

print(
    "Review      : "
    + str(round(REVIEW_THRESHOLD, 4))
    + "   (recall "
    + str(round(recall_curve[best_threshold_index], 3))
    + ", precision "
    + str(round(precision_curve[best_threshold_index], 3))
    + ", F1 "
    + str(round(f1_curve[best_threshold_index], 3))
    + ")"
)


print("\n# =========================================================")
print("# 29. APPLY THE THRESHOLDS TO THE TEST DATA")
print("# =========================================================")

# The thresholds meet the test file only here, and nothing after this
# point is tuned. This is what the gateway would actually do in production.

test_probabilities = selected_model.predict_proba(
    X_final_test
)[:, 1]


tuned_predictions = (
    test_probabilities >= REVIEW_THRESHOLD
).astype(int)


print("\nDEFAULT 0.5 CUT-OFF")
print(
    classification_report(
        y_final_test,
        selected_model.predict(X_final_test),
        digits=3,
        target_names=["legitimate", "fraud"]
    )
)

print("TUNED REVIEW THRESHOLD")
print(
    classification_report(
        y_final_test,
        tuned_predictions,
        digits=3,
        target_names=["legitimate", "fraud"]
    )
)


test_bands = np.select(
    [
        test_probabilities >= REVIEW_THRESHOLD,
        test_probabilities >= OTP_THRESHOLD
    ],
    [
        "review",
        "otp"
    ],
    default="allow"
)


print("HOW THE TEST SET DIVIDES ACROSS THE THREE OUTCOMES")

for band_name in ["allow", "otp", "review"]:

    band_mask = test_bands == band_name

    print(
        "  "
        + band_name.ljust(7)
        + str(band_mask.sum()).rjust(8)
        + " transactions ("
        + str(round(100 * band_mask.mean(), 2)).rjust(6)
        + "%)   fraud in this band: "
        + str(int(y_final_test[band_mask].sum())).rjust(5)
    )


fraud_challenged = int(
    y_final_test[test_bands != "allow"].sum()
)

print(
    "\n  Fraud reaching an OTP or a review: "
    + str(fraud_challenged)
    + " of "
    + str(int(y_final_test.sum()))
    + " ("
    + str(round(100 * fraud_challenged / y_final_test.sum(), 1))
    + "%)"
)


print("\n# =========================================================")
print("# 30. FEATURE IMPORTANCE")
print("# =========================================================")

# Permutation importance shuffles one column at a time and measures how
# far the score falls. A large drop means the model relied on that column.
# This is the evidence behind our design claim that merchant category and
# transaction amount together carry the fraud signal.

from sklearn.inspection import permutation_importance


importance_sample_size = min(
    50000,
    len(X_final_test)
)


importance_result = permutation_importance(
    selected_model,
    X_final_test.iloc[:importance_sample_size],
    y_final_test.iloc[:importance_sample_size],
    scoring="average_precision",
    n_repeats=3,
    random_state=42
)


feature_importance = pd.DataFrame(
    {
        "Feature": X_final_test.columns,
        "Importance": importance_result.importances_mean
    }
).sort_values(
    "Importance",
    ascending=False
)


print("\nDROP IN PR-AUC WHEN THE FEATURE IS SHUFFLED")

print(
    feature_importance
    .round(4)
    .to_string(index=False)
)


print("\n# =========================================================")
print("# 31. EXPORT THE FINAL MODEL FOR VELORAGATE")
print("# =========================================================")

# The exported object is the entire Pipeline, so one-hot encoding and
# scaling travel with the model. The Flask application only has to supply
# a DataFrame with these column names; it repeats no preprocessing of its
# own, which is what stops training and live scoring from drifting apart.

import json

from pathlib import Path

import joblib


MODEL_DIR = Path("machine_learning/models")

MODEL_DIR.mkdir(
    parents=True,
    exist_ok=True
)


model_bundle = {
    "model": selected_model,
    "model_name": selected_model_name,
    "feature_order": X_final_test.columns.tolist(),
    "categorical_features": categorical_features,
    "numeric_features": numeric_features,
    "known_categories": sorted(
        train_df["category"].unique().tolist()
    ),
    "otp_threshold": OTP_THRESHOLD,
    "review_threshold": REVIEW_THRESHOLD,
    "model_version": "fraud-v1",
    "trained_rows": int(len(X_full_train)),
    "test_pr_auc": float(best_final_row["PR-AUC"]),
    "test_roc_auc": float(best_final_row["ROC-AUC"])
}


joblib.dump(
    model_bundle,
    MODEL_DIR / "fraud_model.joblib"
)


with open(
    MODEL_DIR / "fraud_model_metadata.json",
    "w"
) as metadata_file:

    json.dump(
        {
            key: value
            for key, value in model_bundle.items()
            if key != "model"
        },
        metadata_file,
        indent=2
    )


final_results.round(4).to_csv(
    MODEL_DIR / "model_comparison.csv",
    index=False
)


print("\nModel saved      :", MODEL_DIR / "fraud_model.joblib")
print("Metadata saved   :", MODEL_DIR / "fraud_model_metadata.json")
print("Comparison saved :", MODEL_DIR / "model_comparison.csv")


print("\n# =========================================================")
print("# 32. SCORING A SINGLE TRANSACTION")
print("# =========================================================")

# This is the call VeloraGate makes during checkout. The gateway supplies
# the transaction details, we rebuild one row using the same column names
# the pipeline was fitted on, and return a risk score with its decision.

# Sentinel used when a card has never transacted before. Section 14 fills
# the same value into the training data, so the model has already learned
# what -1 means and treats it as its own case rather than as a short gap.

NO_PREVIOUS_TRANSACTION = -1


def seconds_since_previous(transaction, timestamp):
    """Work out the gap since this card's last transaction.

    The gateway can supply either value:

        last_transaction_timestamp          - what the database holds
        seconds_since_previous_transaction  - an already-computed gap

    When neither is available, or the card has no earlier transaction,
    -1 is returned to match the sentinel used during training.
    """

    last_timestamp = transaction.get(
        "last_transaction_timestamp"
    )

    if last_timestamp is not None:

        previous_timestamp = pd.to_datetime(
            last_timestamp
        )

        if pd.isna(previous_timestamp):
            return NO_PREVIOUS_TRANSACTION

        gap_seconds = (
            timestamp - previous_timestamp
        ).total_seconds()

        # A previous timestamp in the future means the caller passed the
        # records the wrong way round, so it is not a usable gap.
        if gap_seconds < 0:
            return NO_PREVIOUS_TRANSACTION

        return float(gap_seconds)

    supplied_gap = transaction.get(
        "seconds_since_previous_transaction"
    )

    if supplied_gap is None:
        return NO_PREVIOUS_TRANSACTION

    return float(supplied_gap)


def score_transaction(transaction, bundle=None):
    """Score one transaction and return the risk decision."""

    if bundle is None:
        bundle = model_bundle

    timestamp = pd.to_datetime(
        transaction["timestamp"]
    )

    transaction_gap = seconds_since_previous(
        transaction,
        timestamp
    )

    feature_row = pd.DataFrame(
        [
            {
                "category": transaction["category"],
                "amt": float(transaction["amount"]),
                "hour": timestamp.hour,
                "minute": timestamp.minute,
                "second": timestamp.second,
                "day_of_week": timestamp.dayofweek,
                "month": timestamp.month,
                "age": int(
                    transaction.get("customer_age", 40)
                ),
                "seconds_since_previous_transaction": transaction_gap
            }
        ]
    )[bundle["feature_order"]]


    risk_score = float(
        bundle["model"].predict_proba(feature_row)[0, 1]
    )


    if risk_score >= bundle["review_threshold"]:
        decision = "review"
    elif risk_score >= bundle["otp_threshold"]:
        decision = "otp"
    else:
        decision = "allow"


    return {
        "risk_score": round(risk_score, 4),
        "decision": decision,
        "model_version": bundle["model_version"]
    }


example_transactions = [
    {
        "label": "Normal dining payment",
        "timestamp": "2020-07-01 12:30:00",
        "category": "food_dining",
        "amount": 38.50
    },
    {
        "label": "Implausible dining payment",
        "timestamp": "2020-07-01 03:15:00",
        "category": "food_dining",
        "amount": 4200.00
    },
    {
        "label": "Normal online shopping",
        "timestamp": "2020-07-01 20:00:00",
        "category": "shopping_net",
        "amount": 12.99
    },
    {
        "label": "Implausible online shopping",
        "timestamp": "2020-07-01 02:45:00",
        "category": "shopping_net",
        "amount": 1850.00
    },
    {
        "label": "Small rapid card test",
        "timestamp": "2020-07-01 02:47:00",
        "category": "gas_transport",
        "amount": 3.20,
        "last_transaction_timestamp": "2020-07-01 02:46:51"
    },
    {
        "label": "First ever card use",
        "timestamp": "2020-07-01 14:05:00",
        "category": "grocery_pos",
        "amount": 64.20,
        "last_transaction_timestamp": None
    }
]


print("\nEXAMPLE PREDICTIONS USING " + selected_model_name.upper())

print(
    "(a gap of -1 means the card has no previous transaction)\n"
)

for example in example_transactions:

    result = score_transaction(example)

    example_gap = seconds_since_previous(
        example,
        pd.to_datetime(example["timestamp"])
    )

    print(
        "  "
        + example["label"].ljust(30)
        + "$"
        + str(round(example["amount"], 2)).rjust(9)
        + "   gap "
        + str(round(example_gap, 1)).rjust(10)
        + "s   score "
        + str(result["risk_score"]).ljust(8)
        + " -> "
        + result["decision"]
    )
