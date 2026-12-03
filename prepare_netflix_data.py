"""
Netflix Titles → Power BI Star Schema Prep
==========================================
Cleans netflix_titles.csv, engineers features, and outputs normalized
dimension / fact / bridge tables into ./powerbi_data for Power BI.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pandas as pd

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
INPUT_CSV = BASE_DIR / "netflix_titles.csv"
OUTPUT_DIR = BASE_DIR / "powerbi_data"

STRING_COLS = [
    "show_id",
    "type",
    "title",
    "director",
    "cast",
    "country",
    "date_added",
    "rating",
    "duration",
    "listed_in",
    "description",
]


# ---------------------------------------------------------------------------
# 1. Data Cleaning
# ---------------------------------------------------------------------------
def load_raw(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"Input file not found: {path}")
    df = pd.read_csv(path, dtype={"show_id": "string"})
    print(f"[LOAD] {path.name}: {len(df):,} rows × {df.shape[1]} columns")
    return df


def strip_string_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Strip leading/trailing whitespace on all string-like columns."""
    out = df.copy()
    for col in STRING_COLS:
        if col not in out.columns:
            continue
        # Preserve true nulls; only strip non-null string values
        mask = out[col].notna()
        out.loc[mask, col] = out.loc[mask, col].astype(str).str.strip()
        # Empty strings after strip → NaN (except we leave date_added handling later)
        empty = mask & (out[col] == "")
        out.loc[empty, col] = pd.NA
    return out


def fix_shifted_rating_duration(df: pd.DataFrame) -> pd.DataFrame:
    """
    Records where rating holds a duration like '74 min' (s5542, s5795, s5814):
    move rating → duration and set rating to 'Not Rated'.
    """
    out = df.copy()
    shifted_mask = out["rating"].astype("string").str.contains("min", case=False, na=False)
    n = int(shifted_mask.sum())
    if n:
        ids = out.loc[shifted_mask, "show_id"].tolist()
        print(f"[CLEAN] Fixing {n} shifted rating→duration row(s): {ids}")
        out.loc[shifted_mask, "duration"] = out.loc[shifted_mask, "rating"]
        out.loc[shifted_mask, "rating"] = "Not Rated"
    else:
        print("[CLEAN] No shifted rating/duration rows found.")
    return out


def handle_missing_values(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for col in ("director", "cast", "country"):
        before = int(out[col].isna().sum())
        out[col] = out[col].fillna("Unknown")
        print(f"[CLEAN] {col}: filled {before} nulls with 'Unknown'")

    before_rating = int(out["rating"].isna().sum())
    out["rating"] = out["rating"].fillna("Not Rated")
    print(f"[CLEAN] rating: filled {before_rating} nulls with 'Not Rated'")

    # date_added nulls intentionally left as NaT after parsing
    print(f"[CLEAN] date_added: leaving {int(out['date_added'].isna().sum())} nulls for date parse")
    return out


def enforce_dtypes(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["date_added"] = pd.to_datetime(out["date_added"], format="mixed", errors="coerce")
    out["release_year"] = pd.to_numeric(out["release_year"], errors="coerce").astype("Int64")
    parsed_nulls = int(out["date_added"].isna().sum())
    print(f"[CLEAN] date_added parsed → YYYY-MM-DD; null/unparseable: {parsed_nulls}")
    print(f"[CLEAN] release_year cast to Int64")
    return out


# ---------------------------------------------------------------------------
# 2. Feature Engineering
# ---------------------------------------------------------------------------
def split_duration(df: pd.DataFrame) -> pd.DataFrame:
    """
    Extract numeric duration_value and set duration_unit from type:
      Movie → Minutes, TV Show → Seasons
    """
    out = df.copy()

    def extract_value(val) -> int | pd.NA:
        if pd.isna(val):
            return pd.NA
        m = re.search(r"(\d+)", str(val))
        return int(m.group(1)) if m else pd.NA

    out["duration_value"] = out["duration"].map(extract_value).astype("Int64")
    out["duration_unit"] = out["type"].map(
        {"Movie": "Minutes", "TV Show": "Seasons"}
    ).astype("string")

    missing_dur = int(out["duration_value"].isna().sum())
    print(f"[FEAT] duration_value / duration_unit created; missing values: {missing_dur}")
    return out


def add_years_to_platform(df: pd.DataFrame) -> pd.DataFrame:
    """years_to_add = Year(date_added) - release_year; null date_added → NA; negatives capped at 0."""
    out = df.copy()
    year_added = out["date_added"].dt.year.astype("Int64")
    raw = year_added - out["release_year"]

    negative_mask = raw.notna() & (raw < 0)
    n_neg = int(negative_mask.sum())
    if n_neg:
        print(f"[FEAT] WARNING: {n_neg} negative years_to_add anomal(y/ies) capped at 0:")
        cols = ["show_id", "title", "release_year", "date_added"]
        print(out.loc[negative_mask, cols].assign(raw_years_to_add=raw[negative_mask]).to_string(index=False))
        raw = raw.clip(lower=0)

    out["years_to_add"] = raw.astype("Int64")
    print(f"[FEAT] years_to_add created; nulls: {int(out['years_to_add'].isna().sum())}")
    return out


def add_content_freshness(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()

    def categorize(y) -> str:
        if pd.isna(y):
            return "Unknown"
        y = int(y)
        if y == 0:
            return "New Release"
        if 1 <= y <= 3:
            return "Recent (1-3 Yrs)"
        if y >= 4:
            return "Catalog/Archive (4+ Yrs)"
        return "Unknown"

    out["content_freshness"] = out["years_to_add"].map(categorize).astype("string")
    print("[FEAT] content_freshness distribution:")
    print(out["content_freshness"].value_counts().to_string())
    return out


# ---------------------------------------------------------------------------
# 3. Star Schema builders
# ---------------------------------------------------------------------------
def build_fact_titles(df: pd.DataFrame) -> pd.DataFrame:
    cols = [
        "show_id",
        "type",
        "title",
        "rating",
        "release_year",
        "date_added",
        "duration_value",
        "duration_unit",
        "years_to_add",
        "content_freshness",
        "description",
    ]
    fact = df[cols].copy()
    # Export date as clean YYYY-MM-DD string (empty for null)
    fact["date_added"] = fact["date_added"].dt.strftime("%Y-%m-%d")
    print(f"[MODEL] fact_titles: {len(fact):,} rows")
    return fact


def build_dim_date(df: pd.DataFrame) -> pd.DataFrame:
    dates = df["date_added"].dropna()
    if dates.empty:
        print("[MODEL] dim_date: no dates available — empty calendar")
        return pd.DataFrame(
            columns=["date", "year", "quarter", "month_num", "month_name", "year_month", "day_of_week"]
        )

    min_d = dates.min().normalize()
    max_d = dates.max().normalize()
    calendar = pd.date_range(min_d, max_d, freq="D")

    dim = pd.DataFrame({"date": calendar})
    dim["year"] = dim["date"].dt.year
    dim["quarter"] = dim["date"].dt.quarter
    dim["month_num"] = dim["date"].dt.month
    dim["month_name"] = dim["date"].dt.strftime("%B")
    dim["year_month"] = dim["date"].dt.strftime("%Y-%m")
    dim["day_of_week"] = dim["date"].dt.strftime("%A")
    dim["date"] = dim["date"].dt.strftime("%Y-%m-%d")

    print(f"[MODEL] dim_date: {len(dim):,} days ({min_d.date()} → {max_d.date()})")
    return dim


def build_country_tables(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    tmp = df[["show_id", "country"]].copy()
    tmp["country"] = tmp["country"].fillna("").astype(str).str.split(",")
    tmp = tmp.explode("country")
    tmp["country"] = tmp["country"].str.strip()
    tmp = tmp[tmp["country"].ne("") & tmp["country"].notna()]

    countries = sorted(tmp["country"].unique())
    dim = pd.DataFrame(
        {"country_id": range(1, len(countries) + 1), "country_name": countries}
    )
    bridge = (
        tmp.merge(dim, left_on="country", right_on="country_name", how="inner")
        [["show_id", "country_id"]]
        .drop_duplicates()
        .reset_index(drop=True)
    )
    print(f"[MODEL] dim_country: {len(dim):,} | bridge_title_country: {len(bridge):,}")
    return dim, bridge


def build_genre_tables(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    tmp = df[["show_id", "listed_in"]].copy()
    tmp["listed_in"] = tmp["listed_in"].fillna("").astype(str).str.split(",")
    tmp = tmp.explode("listed_in")
    tmp["listed_in"] = tmp["listed_in"].str.strip()
    tmp = tmp[tmp["listed_in"].ne("") & tmp["listed_in"].notna()]

    genres = sorted(tmp["listed_in"].unique())
    dim = pd.DataFrame({"genre_id": range(1, len(genres) + 1), "genre_name": genres})
    bridge = (
        tmp.merge(dim, left_on="listed_in", right_on="genre_name", how="inner")
        [["show_id", "genre_id"]]
        .drop_duplicates()
        .reset_index(drop=True)
    )
    print(f"[MODEL] dim_genre: {len(dim):,} | bridge_title_genre: {len(bridge):,}")
    return dim, bridge


def build_person_tables(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    frames = []

    for role_col, role_name in (("director", "Director"), ("cast", "Cast")):
        tmp = df[["show_id", role_col]].copy()
        tmp[role_col] = tmp[role_col].fillna("").astype(str).str.split(",")
        tmp = tmp.explode(role_col)
        tmp["person_name"] = tmp[role_col].str.strip()
        tmp = tmp[
            tmp["person_name"].ne("")
            & tmp["person_name"].notna()
            & tmp["person_name"].ne("Unknown")
        ]
        tmp["role"] = role_name
        frames.append(tmp[["show_id", "person_name", "role"]])

    all_roles = pd.concat(frames, ignore_index=True)
    people = sorted(all_roles["person_name"].unique())
    dim = pd.DataFrame({"person_id": range(1, len(people) + 1), "person_name": people})
    bridge = (
        all_roles.merge(dim, on="person_name", how="inner")
        [["show_id", "person_id", "role"]]
        .drop_duplicates()
        .reset_index(drop=True)
    )
    print(f"[MODEL] dim_person: {len(dim):,} | bridge_title_person: {len(bridge):,}")
    return dim, bridge


# ---------------------------------------------------------------------------
# 4. Validation & Documentation
# ---------------------------------------------------------------------------
def validate(
    fact: pd.DataFrame,
    dim_date: pd.DataFrame,
    dim_country: pd.DataFrame,
    bridge_country: pd.DataFrame,
    dim_genre: pd.DataFrame,
    bridge_genre: pd.DataFrame,
    dim_person: pd.DataFrame,
    bridge_person: pd.DataFrame,
) -> None:
    sep = "=" * 72
    print(f"\n{sep}")
    print("VALIDATION SUMMARY REPORT")
    print(sep)

    # Row counts
    print("\n--- Row Counts ---")
    tables = {
        "fact_titles": fact,
        "dim_date": dim_date,
        "dim_country": dim_country,
        "bridge_title_country": bridge_country,
        "dim_genre": dim_genre,
        "bridge_title_genre": bridge_genre,
        "dim_person": dim_person,
        "bridge_title_person": bridge_person,
    }
    for name, t in tables.items():
        print(f"  {name:28s} {len(t):>8,} rows")

    # Null checks on key fact columns
    print("\n--- Null Checks (fact_titles) ---")
    for col in fact.columns:
        n = int(fact[col].isna().sum())
        # date_added / years_to_add may legitimately be null
        flag = " (expected ok)" if col in ("date_added", "years_to_add", "duration_value") and n else ""
        status = "OK" if n == 0 or col in ("date_added", "years_to_add", "duration_value") else "WARN"
        print(f"  [{status}] {col}: {n} nulls{flag}")

    # PK uniqueness
    print("\n--- Primary Key Uniqueness ---")
    pk_checks = [
        ("fact_titles", fact, "show_id"),
        ("dim_date", dim_date, "date"),
        ("dim_country", dim_country, "country_id"),
        ("dim_genre", dim_genre, "genre_id"),
        ("dim_person", dim_person, "person_id"),
    ]
    for name, t, pk in pk_checks:
        if t.empty:
            print(f"  [SKIP] {name}.{pk}: empty table")
            continue
        unique = t[pk].is_unique and t[pk].notna().all()
        status = "PASS" if unique else "FAIL"
        print(f"  [{status}] {name}.{pk} unique={t[pk].is_unique}, nulls={int(t[pk].isna().sum())}")

    # Referential integrity
    print("\n--- Referential Integrity (bridges → fact / dims) ---")
    fact_ids = set(fact["show_id"])

    def check_bridge(name: str, bridge: pd.DataFrame, dim: pd.DataFrame, dim_pk: str) -> None:
        orphan_fact = set(bridge["show_id"]) - fact_ids
        orphan_dim = set(bridge[dim_pk]) - set(dim[dim_pk])
        ok = len(orphan_fact) == 0 and len(orphan_dim) == 0
        status = "PASS" if ok else "FAIL"
        print(
            f"  [{status}] {name}: orphan show_ids={len(orphan_fact)}, "
            f"orphan {dim_pk}s={len(orphan_dim)}"
        )

    check_bridge("bridge_title_country", bridge_country, dim_country, "country_id")
    check_bridge("bridge_title_genre", bridge_genre, dim_genre, "genre_id")
    check_bridge("bridge_title_person", bridge_person, dim_person, "person_id")

    # date_added → dim_date coverage
    fact_dates = set(fact["date_added"].dropna().astype(str))
    dim_dates = set(dim_date["date"].astype(str)) if not dim_date.empty else set()
    missing_dates = fact_dates - dim_dates
    status = "PASS" if not missing_dates else "FAIL"
    print(f"  [{status}] fact.date_added ⊆ dim_date.date: missing={len(missing_dates)}")

    print(f"\n{sep}\n")


def write_powerbi_setup_md(path: Path) -> None:
    content = """# Power BI Setup Guide — Netflix Star Schema

This folder contains cleaned, star-schema tables generated by `prepare_netflix_data.py`.

## Import

1. In Power BI Desktop: **Get data → Text/CSV**.
2. Import every `.csv` in this folder (except this markdown file).
3. Prefer **Data** view / Power Query: set `date_added` and `dim_date[date]` to **Date** type; set integer columns (`release_year`, `duration_value`, `years_to_add`, `*_id`) to **Whole number**.

## Table Relationships

| From (many) | To (one) | Key(s) | Cardinality | Cross-filter direction |
|---|---|---|---|---|
| `fact_titles` | `dim_date` | `fact_titles[date_added]` → `dim_date[date]` | Many-to-One (`*`:1) | Single (dim → fact) |
| `bridge_title_country` | `fact_titles` | `bridge_title_country[show_id]` → `fact_titles[show_id]` | Many-to-One (`*`:1) | Both |
| `bridge_title_country` | `dim_country` | `bridge_title_country[country_id]` → `dim_country[country_id]` | Many-to-One (`*`:1) | Single (dim → bridge) |
| `bridge_title_genre` | `fact_titles` | `bridge_title_genre[show_id]` → `fact_titles[show_id]` | Many-to-One (`*`:1) | Both |
| `bridge_title_genre` | `dim_genre` | `bridge_title_genre[genre_id]` → `dim_genre[genre_id]` | Many-to-One (`*`:1) | Single (dim → bridge) |
| `bridge_title_person` | `fact_titles` | `bridge_title_person[show_id]` → `fact_titles[show_id]` | Many-to-One (`*`:1) | Both |
| `bridge_title_person` | `dim_person` | `bridge_title_person[person_id]` → `dim_person[person_id]` | Many-to-One (`*`:1) | Single (dim → bridge) |

### Notes on bridges (many-to-many)

Country, genre, and person are **many-to-many** with titles. The bridge tables resolve that pattern:

- Filter from `dim_country` / `dim_genre` / `dim_person` flows into the bridge, then into `fact_titles` (use **Both** on the bridge↔fact side so title filters can also constrain the dims when needed).
- Do **not** hide bridge tables if you need role-level analysis on people; otherwise you can hide bridges and expose only dims + fact.

### Recommended inactive / unused relationships

None required for the starter model. Keep `dim_date` related only via `date_added` (platform add date), not `release_year`.

## Starter DAX Measures

Create a measure table (e.g. `_Measures`) and paste:

```dax
Total Titles =
DISTINCTCOUNT ( fact_titles[show_id] )
```

```dax
Total Movies =
CALCULATE (
    DISTINCTCOUNT ( fact_titles[show_id] ),
    fact_titles[type] = "Movie"
)
```

```dax
Total TV Shows =
CALCULATE (
    DISTINCTCOUNT ( fact_titles[show_id] ),
    fact_titles[type] = "TV Show"
)
```

```dax
Avg Movie Duration (Min) =
CALCULATE (
    AVERAGE ( fact_titles[duration_value] ),
    fact_titles[type] = "Movie",
    fact_titles[duration_unit] = "Minutes"
)
```

```dax
Avg TV Show Seasons =
CALCULATE (
    AVERAGE ( fact_titles[duration_value] ),
    fact_titles[type] = "TV Show",
    fact_titles[duration_unit] = "Seasons"
)
```

```dax
YoY Growth % =
VAR CurrentYearTitles =
    CALCULATE (
        DISTINCTCOUNT ( fact_titles[show_id] ),
        VALUES ( dim_date[year] )
    )
VAR PriorYearTitles =
    CALCULATE (
        DISTINCTCOUNT ( fact_titles[show_id] ),
        DATEADD ( dim_date[date], -1, YEAR )
    )
RETURN
    DIVIDE ( CurrentYearTitles - PriorYearTitles, PriorYearTitles )
```

### Extra useful measures

```dax
Avg Years to Add =
AVERAGE ( fact_titles[years_to_add] )
```

```dax
Pct New Release =
DIVIDE (
    CALCULATE (
        DISTINCTCOUNT ( fact_titles[show_id] ),
        fact_titles[content_freshness] = "New Release"
    ),
    [Total Titles]
)
```

```dax
Titles Added =
COUNTROWS ( fact_titles )
```

## Suggested Visual Starters

| Visual | Fields |
|---|---|
| KPI cards | `[Total Titles]`, `[Total Movies]`, `[Total TV Shows]` |
| Line chart | `dim_date[year_month]` vs `[Titles Added]` |
| Bar chart | `dim_genre[genre_name]` vs `[Total Titles]` (top N) |
| Map / bar | `dim_country[country_name]` vs `[Total Titles]` |
| Donut | `fact_titles[content_freshness]` vs `[Total Titles]` |
| Clustered bar | `fact_titles[rating]` vs `[Total Titles]` |

## Data Quality Notes

- `director`, `cast`, `country` nulls were replaced with `"Unknown"` in the source cleaning step; `"Unknown"` persons are **excluded** from `dim_person` / `bridge_title_person`.
- A few titles have null `date_added` → they will not match `dim_date` (expected).
- Shifted duration values previously stored in `rating` (`s5542`, `s5795`, `s5814`) were corrected; rating set to `"Not Rated"`.
"""
    path.write_text(content, encoding="utf-8")
    print(f"[DOC] Wrote {path}")


def save_csv(df: pd.DataFrame, path: Path) -> None:
    df.to_csv(path, index=False, encoding="utf-8")
    print(f"[SAVE] {path.name}: {len(df):,} rows")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> int:
    print("=" * 72)
    print("Netflix → Power BI Star Schema Pipeline")
    print("=" * 72)

    raw = load_raw(INPUT_CSV)

    # --- Cleaning ---
    df = strip_string_columns(raw)
    df = fix_shifted_rating_duration(df)
    df = handle_missing_values(df)
    df = enforce_dtypes(df)

    # --- Feature engineering ---
    df = split_duration(df)
    df = add_years_to_platform(df)
    df = add_content_freshness(df)

    # --- Star schema ---
    fact = build_fact_titles(df)
    dim_date = build_dim_date(df)
    dim_country, bridge_country = build_country_tables(df)
    dim_genre, bridge_genre = build_genre_tables(df)
    dim_person, bridge_person = build_person_tables(df)

    # --- Persist ---
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    save_csv(fact, OUTPUT_DIR / "fact_titles.csv")
    save_csv(dim_date, OUTPUT_DIR / "dim_date.csv")
    save_csv(dim_country, OUTPUT_DIR / "dim_country.csv")
    save_csv(bridge_country, OUTPUT_DIR / "bridge_title_country.csv")
    save_csv(dim_genre, OUTPUT_DIR / "dim_genre.csv")
    save_csv(bridge_genre, OUTPUT_DIR / "bridge_title_genre.csv")
    save_csv(dim_person, OUTPUT_DIR / "dim_person.csv")
    save_csv(bridge_person, OUTPUT_DIR / "bridge_title_person.csv")

    write_powerbi_setup_md(OUTPUT_DIR / "POWERBI_SETUP.md")

    # --- Validate ---
    validate(
        fact,
        dim_date,
        dim_country,
        bridge_country,
        dim_genre,
        bridge_genre,
        dim_person,
        bridge_person,
    )

    print(f"Done. Outputs in: {OUTPUT_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
