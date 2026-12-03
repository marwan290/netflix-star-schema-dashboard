# Netflix Titles Analytics — Star Schema Power BI Portfolio Project

End-to-end **data engineering + BI** portfolio piece: clean a real-world Netflix catalog CSV in Python, model it as a **Star Schema**, and deliver an executive Power BI report (`.pbip` / TMDL / PBIR) with production-style DAX.

**Tools:** Python · Pandas · Power BI Desktop Projects (`.pbip`) · TMDL · PBIR · DAX · Star Schema / Bridge tables

---

## Business questions answered

| Theme | Questions the dashboard supports |
|---|---|
| Catalog mix | How many titles are Movies vs TV Shows? What is the share split? |
| Growth | How has Netflix’s catalog grown by year added? What is YoY growth? |
| Geography & genre | Which countries and genres dominate the catalog (without double-counting multi-label titles)? |
| Freshness | Are titles added as new releases or older catalog/archive content? |
| Duration | What are typical movie runtimes and TV season counts? |
| Detail | Drill to title-level metadata (rating, dates, description) for investigation |

---

## Architecture & data model

```
netflix_titles.csv
        │
        ▼
prepare_netflix_data.py      ← cleaning, feature engineering, star-schema export
        │
        ▼
powerbi_data/                ← fact + dims + bridges (CSV)
        │
        ▼
Movie analysis.SemanticModel ← TMDL model, relationships, DAX (_Measures)
        │
        ▼
Movie analysis.Report        ← PBIR pages: Executive Overview + Content Deep Dive
```

### Star Schema (tables)

| Role | Table | Grain / purpose |
|---|---|---|
| Fact | `fact_titles` | One row per `show_id` (title) |
| Date dim | `dim_date` | Continuous calendar over `date_added` |
| Country dim | `dim_country` | Distinct countries |
| Genre dim | `dim_genre` | Distinct genres (`listed_in`) |
| Person dim | `dim_person` | Distinct directors/cast (excludes `"Unknown"`) |
| Bridge | `bridge_title_country` | Title ↔ country (M:M) |
| Bridge | `bridge_title_genre` | Title ↔ genre (M:M) |
| Bridge | `bridge_title_person` | Title ↔ person + `role` (Director/Cast) |
| Measures | `_Measures` | Dedicated DAX measure table |

```
                 dim_date
                    │ 1
                    │
                    │ *
              ┌─ fact_titles ─┐
              │       │       │
              │       │       │
   dim_country│       │       │ dim_genre
        1 └─* bridge  │  bridge *─┘ 1
              │       │       │
              │       │       │
              │  bridge_person│
              │       *       │
              │       │       │
              │       1       │
              │   dim_person  │
```

**Cross-filter design:** Single direction on dim→bridge and fact→date. **Bidirectional only** on bridge↔fact so country/genre/person filters reach titles without ambiguous cycles. Volume metrics use `DISTINCTCOUNT(fact_titles[show_id])` to avoid bridge fan-out inflation.

See `powerbi_data/POWERBI_SETUP.md` for relationship details and starter DAX.

---

## Data cleaning & preprocessing highlights

Implemented in `prepare_netflix_data.py`:

- **Shifted rating/duration fix** for rows where `rating` held values like `74 min` (`s5542`, `s5795`, `s5814`) → moved to `duration`, rating set to `Not Rated`
- **Missing values:** `director` / `cast` / `country` → `"Unknown"`; `rating` → `"Not Rated"`; `date_added` left null for safe parsing
- **Whitespace strip** on string columns (including `date_added` before parse)
- **Types:** `date_added` → date; `release_year` → `Int64`
- **Duration split:** `duration_value` (numeric) + `duration_unit` (`Minutes` / `Seasons` by type)
- **`years_to_add`:** year(date_added) − release_year; null-safe; negative anomalies capped at `0` (logged)
- **`content_freshness`:** New Release / Recent (1–3 Yrs) / Catalog/Archive (4+ Yrs) / Unknown
- **Normalized multi-value fields** into dims + bridges (countries, genres, people)

---

## Dashboard pages & key KPIs

### Page 1 — Executive Overview
KPI cards, growth trend (Movie vs TV by year added), top countries & genres, rating & freshness mix, global slicers (`type`, year, rating, freshness).

### Page 2 — Content Deep Dive
Genre/country × type matrices, movie runtime & TV season distributions, release-lag / freshness analysis, title detail table, person-role slicer.

### Core DAX (`_Measures`)

| Folder | Measures |
|---|---|
| Volume & Mix | `Total Titles`, `Total Movies`, `Total TV Shows`, `Movie Share %`, `TV Show Share %` |
| Trends | `Titles Added YTD`, `Titles Added PY`, `YoY Growth %` |
| Duration & Freshness | `Avg Movie Duration (Min)`, `Avg TV Show Seasons`, `New Release Share %`, `Avg Years to Add` |
| Rankings | `Top Country Rank`, `Top Genre Rank` |

### Snapshot metrics (full catalog)

| KPI | Value |
|---|---|
| Total titles | 8,807 |
| Movies / TV Shows | 69.6% / 30.4% |
| Avg movie duration | ~99.6 min |
| Avg TV seasons | ~1.76 |
| New release share | ~37% |
| Avg years to add | ~4.7 |
| Top country / genre | United States / International Movies |

---

## How to run & reproduce

### Prerequisites
- Python 3.10+
- Power BI Desktop (recent build with **PBIP / TMDL / PBIR** support)
- Git

### 1. Clone & install

```bash
git clone https://github.com/marwan290/netflix-star-schema-dashboard.git
cd netflix-star-schema-dashboard
python -m pip install -r requirements.txt
```

### 2. Rebuild cleaned star-schema CSVs (optional if `powerbi_data/` already present)

```bash
python prepare_netflix_data.py
```

### 3. Point the Power BI model at this clone’s data folder

```bash
python configure_data_folder.py
```

This rewrites `Movie analysis.SemanticModel/definition/expressions.tmdl` so the `DataFolder` parameter is the absolute path to `./powerbi_data/` on **your** machine.

### 4. Open the report

1. Open `Movie analysis.pbip` in Power BI Desktop  
2. Click **Refresh**  
3. (Recommended) Model view → mark `dim_date` as **Date table** on column `date`  
4. (Optional) Filters pane → Top N = 10 on country/genre ranking visuals  

> Optional: `build_pbip_star_schema.py` regenerates TMDL/PBIR definitions from the star-schema CSVs. Only needed if you intentionally rebuild the model/report metadata.

---

## Repository structure

```
.
├── Movie analysis.pbip                 # Power BI project entrypoint
├── Movie analysis.SemanticModel/       # TMDL semantic model (tables, relationships, DAX)
├── Movie analysis.Report/              # PBIR report pages & visuals
├── powerbi_data/                       # Clean star-schema CSVs + POWERBI_SETUP.md
├── netflix_titles.csv                  # Source dataset
├── prepare_netflix_data.py             # Cleaning → star schema pipeline
├── configure_data_folder.py            # Portable DataFolder path helper
├── build_pbip_star_schema.py           # Optional PBIP/TMDL/PBIR regenerator
├── requirements.txt
├── LICENSE                             # MIT
├── README.md
└── docs/
    ├── SCREENSHOTS.md
    └── images/                         # Add dashboard PNGs here
```

---

## Key insights / preview

**Findings from the cleaned model:**

1. **Movie-heavy catalog** — ~70% movies vs ~30% TV shows; movies average ~100 minutes, TV shows ~1.8 seasons.  
2. **US-centric, internationally tagged** — United States leads production geography; *International Movies* / *Dramas* / *Comedies* lead genre labels.  
3. **Mixed freshness** — roughly a third new releases, a third recent (1–3 yrs), a third catalog/archive (avg lag ~4.7 years to platform).  
4. **Mature-audience skew** — TV-MA and TV-14 dominate ratings.  
5. **Growth era** — additions accelerated mid-2010s, peaking around 2019 before a softer 2021 add volume.

### Screenshots

Add exports under `docs/images/` (see `docs/SCREENSHOTS.md`), then embed:

```markdown
![Executive Overview](docs/images/01-executive-overview.png)
![Content Deep Dive](docs/images/02-content-deep-dive.png)
![Model View](docs/images/03-model-view.png)
```

---

## License

MIT — see [LICENSE](LICENSE).

---

## Acknowledgments

Source data: public Netflix titles catalog CSV (community Kaggle / open datasets). This project is an independent analytics portfolio demonstration and is not affiliated with Netflix.
