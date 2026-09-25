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