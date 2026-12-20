
from pathlib import Path
import pandas as pd

# Project paths
BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BASE_DIR / "data"

RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
CLEAN_DIR = DATA_DIR / "clean"


def clean_dataset(file_path):
    print(f"\nCleaning: {file_path.name}")

    df = pd.read_csv(file_path)

    # Normalize column names
    df.columns = (
        df.columns.str.strip()
        .str.lower()
        .str.replace(" ", "_")
    )

    # Remove duplicate rows
    df = df.drop_duplicates()

    # Convert timestamp columns
    for col in ["time_utc", "datetime", "datetime_utc"]:
        if col in df.columns:
            df[col] = pd.to_datetime(
                df[col], errors="coerce", utc=True
            )

    # Convert numeric columns
    for col in df.columns:
        if col not in ["time_utc", "datetime", "datetime_utc",
                       "source", "source_model"]:
            converted = pd.to_numeric(df[col], errors="coerce")
            if converted.notna().sum() > 0:
                df[col] = converted

    # Remove rows without timestamps if timestamp exists
    for col in ["time_utc", "datetime", "datetime_utc"]:
        if col in df.columns:
            df = df.dropna(subset=[col])
            break

    return df


def main():
    CLEAN_DIR.mkdir(parents=True, exist_ok=True)

    if not RAW_DIR.exists():
        raise FileNotFoundError(f"Raw folder not found: {RAW_DIR}")

    files = list(RAW_DIR.glob("*.csv"))

    if not files:
        raise FileNotFoundError("No CSV files found in data/raw")

    for file in files:
        cleaned = clean_dataset(file)

        output = CLEAN_DIR / f"cleaned_{file.name}"
        cleaned.to_csv(output, index=False)

        print("Original records:", pd.read_csv(file).shape[0])
        print("Cleaned records:", len(cleaned))
        print("Saved to:", output)

    print("\nDATA CLEANING COMPLETED!")


if __name__ == "__main__":
    main()
