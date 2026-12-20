
"""
MistMap - Experimental US AQI estimation model.

Trains a regression model using the available 72-hour dataset.
This is an experimental estimate, not a validated AQI forecast.

Target:
    us_aqi

Features must match ai/inference/inference.py exactly.
"""

from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score


PROJECT_ROOT = Path(__file__).resolve().parents[2]

DATASET_PATH = (
    PROJECT_ROOT
    / "ai"
    / "data"
    / "processed"
    / "weather_air_quality_delhi.csv"
)

MODEL_PATH = PROJECT_ROOT / "ai" / "models" / "aqi_model.joblib"

FEATURE_COLUMNS = [
    "temperature_c",
    "humidity_pct",
    "wind_speed_mps",
    "pressure_hpa",
    "pm25_ug_m3",
    "near_zero_wind",
]

TARGET_COLUMN = "us_aqi"


def main():
    print("\nMISTMAP - EXPERIMENTAL AQI MODEL TRAINING")
    print("=" * 50)

    if not DATASET_PATH.exists():
        raise FileNotFoundError(
            f"Dataset not found: {DATASET_PATH}"
        )

    # Load dataset.
    df = pd.read_csv(DATASET_PATH)

    required_columns = [
        "time_utc",
        "temperature_c",
        "relative_humidity_pct",
        "wind_speed_mps",
        "pressure_hpa",
        "pm25_ug_m3",
        TARGET_COLUMN,
    ]

    missing = [
        column for column in required_columns
        if column not in df.columns
    ]

    if missing:
        raise ValueError(
            f"Dataset is missing columns: {missing}"
        )

    # Sort chronologically before splitting.
    df["time_utc"] = pd.to_datetime(
        df["time_utc"],
        errors="coerce",
    )

    df = df.dropna(subset=["time_utc"]).sort_values("time_utc")

    # Convert dataset column names to inference feature names.
    df["humidity_pct"] = df["relative_humidity_pct"]

    # Calm wind indicator.
    df["near_zero_wind"] = (
        df["wind_speed_mps"] <= 1.0
    ).astype(float)

    # Keep required columns and remove invalid records.
    data = df[FEATURE_COLUMNS + [TARGET_COLUMN]].copy()

    data = data.replace([np.inf, -np.inf], np.nan)
    data = data.dropna()

    if len(data) < 30:
        raise ValueError(
            "At least 30 valid records are required."
        )

    X = data[FEATURE_COLUMNS]
    y = data[TARGET_COLUMN].astype(float)

    print("Valid records:", len(data))
    print("Target:", TARGET_COLUMN)
    print("Features:", FEATURE_COLUMNS)

    # Chronological 80/20 split.
    split_index = int(len(data) * 0.8)

    X_train = X.iloc[:split_index]
    X_test = X.iloc[split_index:]

    y_train = y.iloc[:split_index]
    y_test = y.iloc[split_index:]

    print("\nTraining records:", len(X_train))
    print("Testing records:", len(X_test))

    # Small model to limit overfitting on this tiny dataset.
    model = RandomForestRegressor(
        n_estimators=100,
        max_depth=3,
        min_samples_leaf=2,
        random_state=42,
    )

    print("\nTraining model...")
    model.fit(X_train, y_train)

    # Evaluate on later observations.
    predictions = model.predict(X_test)

    mae = mean_absolute_error(y_test, predictions)
    rmse = np.sqrt(mean_squared_error(y_test, predictions))
    r2 = r2_score(y_test, predictions)

    print("\n===== EXPERIMENTAL EVALUATION =====")
    print(f"MAE:  {mae:.3f}")
    print(f"RMSE: {rmse:.3f}")
    print(f"R2:   {r2:.3f}")

    print("\n===== SAMPLE TEST PREDICTIONS =====")

    for actual, predicted in zip(
        y_test.iloc[:5],
        predictions[:5],
    ):
        print(
            f"Actual US AQI: {actual:.1f} | "
            f"Estimated US AQI: {predicted:.1f}"
        )

    # Save the estimator in the format expected by inference.py.
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, MODEL_PATH)

    print("\nModel saved to:")
    print(MODEL_PATH)

    print("\nIMPORTANT:")
    print("This is an experimental US AQI estimation model.")
    print("It is not a validated future AQI forecasting model.")
    print("Do not interpret its test metrics as production accuracy.")


if __name__ == "__main__":
    main()
