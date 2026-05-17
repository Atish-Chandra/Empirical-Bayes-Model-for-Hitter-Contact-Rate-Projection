# NYC Rental Housing Investigation Pipeline

**Identifying landlords engaged in illegal rent deregulation, systematic code violations, and tenant harassment in New York City**

---

## Overview

This project builds a full investigation-ready data pipeline modeled after the kind of analysis performed by government enforcement offices (e.g., NY Attorney General, HPD, DHCR). It combines three public data sources to surface landlords who may be engaged in illegal tenant displacement through a combination of:

1. **Systematic building code violations** — allowing buildings to deteriorate to force tenants out
2. **Suspected illegal deregulation** — rapid, unexplained drops in rent-stabilized unit counts
3. **Geographic complaint clustering** — concentrated 311 housing complaints signaling systemic neglect

The pipeline produces a **composite bad actor score** per landlord, tiering them for investigation priority — directly analogous to enforcement triage used by regulatory agencies.

---

## Data Sources

| Source | Real Dataset | This Repo |
|---|---|---|
| Building violations | [NYC HPD Violations](https://data.cityofnewyork.us/Housing-Development/Housing-Maintenance-Code-Violations/wvxf-dwi5) | Synthetic seed data |
| Rent stabilization | [DHCR Annual Unit Counts](https://rentguidelinesboard.cityofnewyork.us/resources/rent-stabilized-building-lists/) | Synthetic seed data |
| 311 complaints | [NYC 311 Service Requests](https://data.cityofnewyork.us/Social-Services/311-Service-Requests-from-2010-to-Present/erm2-nwe9) | Synthetic seed data |
| Property/owner info | [NYC MapPLUTO](https://www.nyc.gov/site/planning/data-maps/open-data/dwn-pluto-mappluto.page) | Synthetic seed data |

> **Note:** Seed data is synthetic but structurally mirrors real NYC open datasets. To run against real data, replace the INSERT statements in `01_schema_seed.sql` with your CSV exports — the schema and all downstream views/queries are production-ready.

---

## Repository Structure

```
nyc-rental-investigation/
├── README.md
├── requirements.txt
│
├── sql/
│   ├── 01_schema_seed.sql       # Raw table definitions + synthetic seed data
│   ├── 02_staging.sql           # ETL transform layer: cleaned views, derived fields
│   ├── 03_analysis_medium.sql   # Medium SQL: joins, aggregations, CTEs, CASE WHEN
│   └── 04_analysis_advanced.sql # Advanced SQL: window functions, composite scoring
│
└── python/
    ├── etl_pipeline.py          # Orchestrates SQL execution, exports CSVs, prints report
    └── analysis.py              # Visualizations: matplotlib + plotly
```

---

## How to Run

```bash
# 1. Clone and install dependencies
git clone https://github.com/yourhandle/nyc-rental-investigation.git
cd nyc-rental-investigation
pip install -r requirements.txt

# 2. Run the ETL pipeline
#    Creates SQLite DB, runs all SQL, exports CSVs, prints investigation summary
python python/etl_pipeline.py

# 3. Generate visualizations
python python/analysis.py
```

**No external database required.** The pipeline uses SQLite (Python stdlib) — zero infrastructure setup.

---

## Investigation Narrative

### The Suspects

The seed data surfaces **Apex Holdings LLC** (Bronx) as the primary bad actor:

- **100 E 170th St** (BBL 2001001): 12 violations, 10 still open, including 4 Class C (immediately hazardous). Stabilized units fell from **18 → 6** between 2019 and 2024 — a **67% drop**.
- **200 Grand Concourse** (BBL 2001002): 9 violations, 8 open. Stabilized units: **26 → 8** (**−69%**).
- **300 Tremont Ave** (BBL 2001003): 6 violations, 5 open. Stabilized units: **14 → 5** (**−64%**).

ZIP code **10456** (Apex's core holdings) has the highest complaint density in the dataset.

### Investigation Flags

| Signal | Apex Holdings | Market Average |
|---|---|---|
| Class C violations per building | 4.0 | 0.9 |
| Open violation rate | 89% | 42% |
| Stabilized unit loss (2019–2024) | −67% | −8% |
| Complaints per unit | 0.57 | 0.22 |

### Recommended Next Steps (as printed by pipeline)

1. Request DHCR rent rolls for Tier 1 landlords to confirm deregulation
2. Cross-reference HPD violation data with ACRIS deed transfers
3. Subpoena building management records for flagged BBLs
4. Map Tier 1 buildings against tenant harassment complaint history

---

## SQL Techniques Demonstrated

### Medium Layer (`03_analysis_medium.sql`)
- Multi-table `JOIN` with aggregation
- `CASE WHEN` for conditional categorization
- `GROUP BY` / `HAVING` for filtered aggregates
- Multi-step `WITH` (CTE) for dual-flag detection

### Advanced Layer (`04_analysis_advanced.sql`)

| Technique | Used In |
|---|---|
| `LAG()` | YoY deregulation detection; prior-year unit comparison |
| `FIRST_VALUE()` | Cumulative change since 2019 baseline |
| `RANK()` / `DENSE_RANK()` | Landlord violation ranking |
| `PERCENT_RANK()` | Percentile normalization for scoring |
| `SUM() OVER` (running total) | Cumulative complaints by ZIP |
| `AVG() OVER` (rolling window) | 4-quarter moving average of new violations |
| `MIN() OVER` | Running minimum stabilized units |
| 5-CTE chain | Composite bad actor score construction |
| Min-max normalization | Scaling each metric to 0–100 for composite score |

---

## Output Files

After running the pipeline:

```
outputs/
├── nyc_housing.db                    # SQLite database
├── pipeline.log                      # Execution log
├── investigation_summary.txt         # Plain-English briefing report
├── bad_actor_scores.csv              # Composite scores + investigation tiers
├── deregulation_flags.csv            # Stabilization decline by building
├── zip_complaint_density.csv         # Complaint density with window metrics
├── landlord_violation_profile.csv    # Violation breakdown by landlord
├── complaint_resolution_by_borough.csv
└── figures/
    ├── fig1_bad_actor_scores.png
    ├── fig2_stabilization_trends.png
    ├── fig3_zip_complaint_density.html   ← interactive Plotly
    ├── fig3_zip_complaint_density.png
    ├── fig4_violation_breakdown.png
    └── fig5_resolution_rates.png
```

---

## Skills Demonstrated (mapped to job requirements)

| Job Requirement | Where Demonstrated |
|---|---|
| Advanced SQL: subqueries, window functions | `04_analysis_advanced.sql` — Q1–Q5 |
| Data ETL pipeline | `02_staging.sql`, `etl_pipeline.py` |
| Aggregating disparate data sources | Joins across 4 raw tables |
| Flagging/filtering/segregating data | Deregulation flags, bad actor tiers |
| Communicating findings to non-technical audience | `investigation_summary.txt`, figure captions |
| Data visualization (matplotlib, plotly) | `analysis.py` — 5 figures including interactive HTML |
| Reproducible methodology | All steps scripted; clean-run on every execution |
| Examining market/industry behavior | Rent stabilization trends, complaint clustering |
| Understanding data limitations | README notes on synthetic vs. real data |

---

## License

MIT — free to use, adapt, and extend.
