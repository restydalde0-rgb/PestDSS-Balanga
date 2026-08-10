import pandas as pd
import os
import warnings
warnings.filterwarnings("ignore")

SEP = "=" * 70


def section(title):
    print(f"\n{SEP}")
    print(f"  {title}")
    print(SEP)


def analyze_df(name, df, date_cols=None):
    print(f"\n--- {name} ---")
    print(f"Shape        : {df.shape[0]} rows x {df.shape[1]} cols")
    print(f"Columns      : {list(df.columns)}")
    print(f"Dtypes:\n{df.dtypes.to_string()}")

    missing = df.isnull().sum()
    missing = missing[missing > 0]
    if missing.empty:
        print("Missing values: None")
    else:
        print(f"Missing values:\n{missing.to_string()}")

    if date_cols:
        for col in date_cols:
            if col in df.columns:
                sample = df[col].dropna().head(5).tolist()
                print(f"Date samples [{col}]: {sample}")

    print(f"\nFirst 3 rows:\n{df.head(3).to_string()}")


# ---------------------------------------------------------------------------
# 1. BALANGA OUTBREAK RECORDS (xlsx)
# ---------------------------------------------------------------------------
section("1. BALANGA OUTBREAK RECORDS")

outbreak_path_candidates = [
    "data/raw/balanga_outbreak_records.xlsx",
    "data/raw/balanga_outbreak_records.xlsx.xlsx",
]
outbreak_df = None
for p in outbreak_path_candidates:
    if os.path.exists(p):
        print(f"Loading: {p}")
        try:
            xl = pd.ExcelFile(p, engine="openpyxl")
            print(f"Sheets: {xl.sheet_names}")
            for sheet in xl.sheet_names:
                df = xl.parse(sheet)
                analyze_df(f"Sheet: {sheet}", df, date_cols=["Date", "date", "Year", "Month"])
            outbreak_df = xl.parse(xl.sheet_names[0])
        except Exception as e:
            print(f"  ERROR reading {p}: {e}")
        break
else:
    print("WARNING: balanga_outbreak_records.xlsx not found at expected paths.")

# ---------------------------------------------------------------------------
# 2. FARMER INTERVIEW DATA
# ---------------------------------------------------------------------------
section("2. FARMER INTERVIEW DATA")

farmer_path_candidates = [
    "data/raw/farmer_interview_data.csv",
    "data/raw/farmer_interview_dataset.csv",
]
farmer_df = None
for p in farmer_path_candidates:
    if os.path.exists(p):
        print(f"Loading: {p}")
        farmer_df = pd.read_csv(p)
        analyze_df("farmer_interview", farmer_df)
        break
else:
    print("WARNING: farmer_interview data not found.")

# ---------------------------------------------------------------------------
# 3. PAGASA WEATHER FILES (all inside data/raw/weather ds/)
# ---------------------------------------------------------------------------
section("3. PAGASA WEATHER FILES")

weather_root = "data/raw/weather ds"
weather_dfs = {}

for dirpath, dirnames, filenames in os.walk(weather_root):
    for fname in filenames:
        fpath = os.path.join(dirpath, fname)
        rel = os.path.relpath(fpath, weather_root)
        ext = os.path.splitext(fname)[1].lower()
        try:
            if ext == ".csv":
                try:
                    df = pd.read_csv(fpath)
                except UnicodeDecodeError:
                    df = pd.read_csv(fpath, encoding="latin-1")
                analyze_df(rel, df, date_cols=["datetime", "Date", "Month", "date"])
                weather_dfs[rel] = df
            elif ext == ".xlsx":
                xl = pd.ExcelFile(fpath, engine="openpyxl")
                for sheet in xl.sheet_names:
                    df = xl.parse(sheet)
                    key = f"{rel} [{sheet}]"
                    analyze_df(key, df, date_cols=["datetime", "Date", "Month", "Year", "date"])
                    weather_dfs[key] = df
        except Exception as e:
            print(f"  ERROR reading {rel}: {e}")

# ---------------------------------------------------------------------------
# 4. CROSS-DATASET JOIN ANALYSIS
# ---------------------------------------------------------------------------
section("4. CROSS-DATASET JOIN ANALYSIS")

pest_path = "data/raw/pest_data.csv"
if os.path.exists(pest_path):
    pest_df = pd.read_csv(pest_path)
    print(f"\npest_data.csv shape : {pest_df.shape}")
    print(f"Columns             : {list(pest_df.columns)}")
    print(f"Years in pest_data  : {sorted(pest_df['Year'].unique().tolist())}")
    print(f"Months in pest_data : {pest_df['Month'].unique().tolist()}")

print("\nJoin Feasibility:")
print("  - pest_data        -> join key: Year + Month (string month)")
print("  - Balanga outbreak -> check if Year/Month columns exist")
print("  - PAGASA CSVs      -> join key: Month (aggregate by month if needed)")
print("  - Farmer interview -> NO join possible (qualitative data)")

# ---------------------------------------------------------------------------
# 5. ML READINESS SUMMARY
# ---------------------------------------------------------------------------
section("5. ML READINESS SUMMARY")

datasets_summary = {}

if outbreak_df is not None:
    datasets_summary["Balanga Outbreak"] = {
        "rows": len(outbreak_df),
        "cols": len(outbreak_df.columns),
        "has_dates": any(c in outbreak_df.columns for c in ["Date","date","Year","Month"]),
        "missing_pct": round(outbreak_df.isnull().mean().mean() * 100, 2),
    }

if farmer_df is not None:
    datasets_summary["Farmer Interview"] = {
        "rows": len(farmer_df),
        "cols": len(farmer_df.columns),
        "has_dates": False,
        "missing_pct": round(farmer_df.isnull().mean().mean() * 100, 2),
    }

for key, wdf in weather_dfs.items():
    datasets_summary[f"Weather: {key[:50]}"] = {
        "rows": len(wdf),
        "cols": len(wdf.columns),
        "has_dates": any(c in wdf.columns for c in ["datetime","Date","Month","date"]),
        "missing_pct": round(wdf.isnull().mean().mean() * 100, 2),
    }

print(f"\n{'Dataset':<55} {'Rows':>6} {'Cols':>5} {'Has Dates':>10} {'Missing%':>10}")
print("-" * 90)
for name, info in datasets_summary.items():
    print(f"{name:<55} {info['rows']:>6} {info['cols']:>5} {str(info['has_dates']):>10} {info['missing_pct']:>9}%")

# ---------------------------------------------------------------------------
# 6. FEATURE USEFULNESS RATING
# ---------------------------------------------------------------------------
section("6. FEATURE USEFULNESS RATING")

features = [
    ("Rainfall (mm)",        "PAGASA CSVs",          "Very High", "Directly triggers BPH and Blast outbreaks"),
    ("Mean Temperature",     "PAGASA CSVs",           "Very High", "Blast optimum 25-28C; BPH at higher humidity"),
    ("Max/Min Temperature",  "PAGASA CSVs",           "High",      "Diurnal range signals stress conditions"),
    ("Humidity (%)",         "weather_data.csv",      "High",      "High humidity = fungal disease risk"),
    ("Month / Season",       "pest_data + PAGASA",   "Very High", "Strongest seasonal predictor"),
    ("Growth Stage",         "pest_data.csv",         "High",      "Heading/Booting = peak vulnerability"),
    ("Area Affected (%)",    "pest_data.csv",         "Medium",    "Regression target or severity label"),
    ("Pest Type",            "pest_data.csv",         "TARGET",    "Primary classification label (5 classes)"),
    ("Outbreak Confirmed",   "Balanga outbreak",      "High",      "Real ground-truth if binary label present"),
    ("Farmer observations",  "Farmer interview",      "Low-ML",    "Useful for rule-based recommendations only"),
]

print(f"\n{'Feature':<25} {'Source':<25} {'ML Value':<12} {'Reason'}")
print("-" * 100)
for feat, src, val, reason in features:
    print(f"{feat:<25} {src:<25} {val:<12} {reason}")

# ---------------------------------------------------------------------------
# 7. OVERFITTING RISKS
# ---------------------------------------------------------------------------
section("7. OVERFITTING RISKS")

risks = [
    ("Small dataset (pest_data)",   "180 rows total; ~25 per minority class — too few for deep models"),
    ("Repetitive yearly patterns",  "Same pest per month each year; model may memorize Month->Pest mapping"),
    ("Synthetic pest_data",         "Area_Affected increases linearly each year — likely simulated, not field data"),
    ("PAGASA climate projections",  "SSP scenarios are future projections (2031-2100), not historical — NOT for training"),
    ("CERAM/CLIRAM files",          "Climate change indices, not historical observations — wrong for ML training"),
    ("Farmer interview (18 rows)",  "Too few rows; qualitative format — cannot be used as ML features directly"),
    ("No rainfall in weather_data", "Old synthetic weather_data.csv has no rainfall column — critical gap"),
    ("Month dominates prediction",  "Feature importance will collapse onto Month; real environmental signal lost"),
]

for risk, detail in risks:
    print(f"\n  [RISK] {risk}")
    print(f"         {detail}")

# ---------------------------------------------------------------------------
# 8. FINAL RECOMMENDATIONS
# ---------------------------------------------------------------------------
section("8. FINAL RECOMMENDATIONS")

print("""
PRIMARY ML DATASET (for training):
  -> Build from: Balanga outbreak records (if it has real per-incident rows)
     merged with PAGASA municipal monthly weather (City of Balanga_municipal_monthly.csv)
     which provides: Rainfall, MaxTemp, MinTemp, MeanTemp per Month
     This is the only dataset with REAL observed weather and REAL location specificity.

SUPPORTING DATASET (feature engineering):
  -> PAGASA Bataan_province_monthly.csv
     Use to fill gaps or as fallback when municipal data is missing.
  -> pest_data.csv (existing synthetic data)
     Use ONLY as structure reference and for supplementary training rows
     if the Balanga outbreak dataset is too small on its own.
     Label clearly as synthetic in the thesis.

RECOMMENDATION / EXPLANATION SUPPORT:
  -> farmer_interview_dataset.csv
     DO NOT use as ML training data.
     Use to justify which pests and symptoms are most common (qualitative validation).
     Quote the interviewed farmers (Interviewee column) in the
     background/methodology chapter. Respondents are anonymised as Farmer A /
     Farmer B; the un-anonymised originals are local only, under
     data/raw/_private/ (gitignored).
     Maps to rule-based recommendation messages in the DSS.

CLIMATE PROJECTION FILES (SSP/CERAM/CLIRAM):
  -> DO NOT use for ML training — these are future climate scenarios (2031-2100).
     Possible use: add a 'Future Risk' section in the thesis discussion chapter only.

BEST TARGET VARIABLE:
  -> For classification : Pest type (5 classes) — most academically interesting
  -> For regression     : Area_Affected (%) — if Balanga records contain severity data
  -> For binary         : Outbreak / No Outbreak — if Balanga has confirmed incident flag

BEST FEATURE SET (after join):
  Month_Num, Season (Wet/Dry), Rainfall_mm, MeanTemp, MaxTemp, MinTemp,
  Humidity, Growth_Stage (encoded), [Pest_Type as target]

BEST ML ARCHITECTURE FOR UNDERGRADUATE THESIS:
  1. Random Forest Classifier   (primary — best accuracy + feature importance)
  2. Decision Tree Classifier   (interpretability — show tree diagram in defense)
  3. Naive Bayes                (baseline comparison)
  4. Logistic Regression        (if binary target used)
  Evaluation: StratifiedKFold (k=5), Accuracy + F1 per class + Confusion Matrix
""")

print(SEP)
print("  Analysis complete.")
print(SEP)
