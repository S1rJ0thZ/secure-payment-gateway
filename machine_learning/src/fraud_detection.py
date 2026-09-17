import pandas as pd

pd.set_option("display.max_columns", None)

train_df = pd.read_csv("machine_learning/data/fraudTrain.csv")
test_df = pd.read_csv("machine_learning/data/fraudTest.csv")

print("Train shape:", train_df.shape)
print("Test shape:", test_df.shape)

# See first 5 rows
print("\n===== FIRST 5 TRAINING ROWS =====")
print(train_df.head())
print("\n===== First 5 Test ROWS =====")
print(test_df.head())

# See what columns are present
print("\n===== COLUMNS =====")
print(train_df.columns.tolist())
print(test_df.columns.tolist())

# Check if the columns are the same in both datasets
print(train_df.columns.tolist() == test_df.columns.tolist())

columns_to_drop = [
    "Unnamed: 0",   # Just the CSV row index, does not contain useful transaction information

    "cc_num",       # Unique card number. We do not want the model memorising specific cards/customers

    "first",        # Customer name is not relevant for fraud prediction
    "last",         # Customer name is not relevant for fraud prediction
    "gender",       # Not necessary for fraud prediction and could introduce demographic bias

    "street",       # VeloraGate is designed for Singapore users only, so detailed US address data is not useful
    "city",         # Dataset contains US cities, which are not relevant to our Singapore-based system
    "state",        # US state information does not apply to VeloraGate
    "zip",          # US ZIP code is not applicable to Singapore users

    "lat",          # Customer latitude from the US dataset is not useful because VeloraGate targets Singapore users
    "long",         # Customer longitude from the US dataset is not useful for our Singapore-only implementation
    "city_pop",     # Population of the customer's US city; not meaningful for Singapore deployment

    "job",          # Customer occupation is unlikely to be available during payment and does not fit our gateway input

    "merchant",     # Exact merchant name may cause memorisation; we keep merchant category instead

    "trans_num",    # Unique transaction ID. It identifies a transaction but does not describe whether it is fraudulent

    "unix_time",    # Duplicate representation of transaction time; we already have trans_date_trans_time

    "merch_lat",    # Merchant latitude is based on the US dataset and does not match our Singapore merchant environment
    "merch_long"    # Merchant longitude is based on the US dataset and does not match our Singapore merchant environment
]

train_df = train_df.drop(columns=columns_to_drop)
test_df = test_df.drop(columns=columns_to_drop)

# See first 5 rows after dropping irrelevant columns
print("\n===== FIRST 5 TRAINING ROWS AFTER DROPPING IRRELEVANT COLUMNS =====")
print(train_df.head())
print("\n===== FIRST 5 TEST ROWS AFTER DROPPING IRRELEVANT COLUMNS =====")
print(test_df.head())

# Check for fraud imbalance in the training dataset
print("\n===== FRAUD DISTRIBUTION =====")
print(train_df["is_fraud"].value_counts())

print("\n===== FRAUD PERCENTAGE =====")
print(train_df["is_fraud"].value_counts(normalize=True) * 100)

# Count category occurrences
print("\n===== CATEGORY COUNTS =====")
print(train_df["category"].value_counts())

# Calculate fraud rate by category
print("\n===== FRAUD RATE BY CATEGORY =====")
category_fraud = train_df.groupby("category")["is_fraud"].agg(["count", "sum", "mean"])
category_fraud["fraud_rate_percent"] = category_fraud["mean"] * 100
print(category_fraud.sort_values("fraud_rate_percent", ascending=False))

# Calculate amount statistics
print("\n===== TRANSACTION AMOUNT SUMMARY =====")
print(train_df["amt"].describe())

print("\n===== AMOUNT BY FRAUD STATUS =====")
print(
    train_df.groupby("is_fraud")["amt"]
    .agg(["count", "mean", "median", "std", "min", "max"])
)