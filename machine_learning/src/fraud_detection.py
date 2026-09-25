import pandas as pd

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

    "cc_num",       # Unique card number; may cause the model to memorise specific cards/customers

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

for df in [train_df, test_df]:
    df["hour"] = df["trans_date_trans_time"].dt.hour
    df["day_of_week"] = df["trans_date_trans_time"].dt.dayofweek
    df["month"] = df["trans_date_trans_time"].dt.month

    # Saturday = 5, Sunday = 6
    df["is_weekend"] = (
        df["day_of_week"].isin([5, 6])
    ).astype(int)

print("Created: hour, day_of_week, month, is_weekend")


print("\n# =========================================================")
print("# 14. FEATURE ENGINEERING - CUSTOMER AGE")
print("# =========================================================")

for df in [train_df, test_df]:
    df["age"] = (
        (
            df["trans_date_trans_time"] - df["dob"]
        ).dt.days / 365.25
    ).astype(int)

print("Created: age")


print("\n# =========================================================")
print("# 15. VIEW DATA AFTER FEATURE ENGINEERING")
print("# =========================================================")

print("\nDATA AFTER FEATURE ENGINEERING")
print(train_df.head())

print("\nCOLUMNS AFTER FEATURE ENGINEERING")
print(train_df.columns.tolist())

print("\nDATA TYPES AFTER FEATURE ENGINEERING")
print(train_df.dtypes)