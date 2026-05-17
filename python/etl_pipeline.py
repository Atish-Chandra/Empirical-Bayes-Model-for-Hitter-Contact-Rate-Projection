"""
etl_pipeline.py

Orchestrates the full NYC Rental Housing Investigation pipeline:
  1. Initialize SQLite database
  2. Execute SQL files in order (schema → staging → analysis)
  3. Export key analytical results to CSV
  4. Print investigation summary report to console

Usage:
    python python/etl_pipeline.py

Output:
    outputs/
     landlord_violation_profile.csv
     deregulation_flags.csv
     zip_complaint_density.csv
     bad_actor_scores.csv
     investigation_summary.txt
"""

import sqlite3
import logging
import pathlib
import sys
import textwrap
from datetime import datetime

import pandas as pd

# 
# Configuration
# 
BASE_DIR    = pathlib.Path(__file__).resolve().parent.parent
SQL_DIR     = BASE_DIR / "sql"
OUTPUT_DIR  = BASE_DIR / "outputs"
DB_PATH     = BASE_DIR / "outputs" / "nyc_housing.db"

SQL_FILES = [
    "01_schema_seed.sql",
    "02_staging.sql",
    "03_analysis_medium.sql",   # medium queries run but output goes to CSV below
    "04_analysis_advanced.sql", # advanced queries same
]

# 
# Logging
# 
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(OUTPUT_DIR / "pipeline.log", mode="w"),
    ],
)
log = logging.getLogger(__name__)


# 
# Helpers
# 

def get_connection(db_path: pathlib.Path) -> sqlite3.Connection:
    """Return a SQLite connection with row_factory for dict-like access."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    # Enable foreign keys and WAL mode for performance
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def run_sql_file(conn: sqlite3.Connection, filepath: pathlib.Path) -> None:
    """
    Execute all statements in a SQL file.
    Skips pure SELECT statements (analysis queries are run separately
    via export_results so we can capture their output as DataFrames).
    """
    log.info(f"Running SQL file: {filepath.name}")
    sql_text = filepath.read_text()

    # Split on semicolons, strip whitespace
    statements = [s.strip() for s in sql_text.split(";") if s.strip()]

    executed = 0
    for stmt in statements:
        # Skip bare SELECT statements — those are captured in export_results
        first_word = stmt.lstrip("-- \n").split()[0].upper() if stmt.lstrip("-- \n") else ""
        if first_word in ("SELECT",):
            continue
        try:
            conn.executescript(stmt + ";")
            executed += 1
        except sqlite3.Error as e:
            log.warning(f"  SQL warning in {filepath.name}: {e}")

    conn.commit()
    log.info(f"  ✓ Executed {executed} non-SELECT statements")


def export_results(conn: sqlite3.Connection, output_dir: pathlib.Path) -> dict[str, pd.DataFrame]:
    """
    Run key analytical queries and export results to CSV.
    Returns dict of {name: DataFrame} for use in summary report.
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    queries = {

        # --- Medium: Q1 Violation profile by landlord ---
        "landlord_violation_profile": """
            SELECT
                owner_name, borough,
                COUNT(*)                                                AS total_violations,
                SUM(CASE WHEN class='C' THEN 1 ELSE 0 END)             AS class_c_count,
                SUM(CASE WHEN class='B' THEN 1 ELSE 0 END)             AS class_b_count,
                SUM(CASE WHEN is_open=1 THEN 1 ELSE 0 END)             AS open_violations,
                ROUND(100.0*SUM(CASE WHEN is_open=1 THEN 1 ELSE 0 END)/COUNT(*),1)
                                                                        AS open_rate_pct,
                ROUND(AVG(days_open),0)                                 AS avg_days_open,
                COUNT(DISTINCT bbl)                                     AS buildings_affected
            FROM stg_violations
            GROUP BY owner_name, borough
            ORDER BY total_violations DESC
        """,

        # Medium: Q2 Deregulation flags
        "deregulation_flags": """
            SELECT
                bbl, address, borough, owner_name,
                stabilized_units_2019, stabilized_units_2024,
                stabilized_unit_change, pct_stabilized_change,
                CASE
                    WHEN pct_stabilized_change <= -50 THEN 'CRITICAL — >50% loss'
                    WHEN pct_stabilized_change <= -30 THEN 'HIGH — 30-50% loss'
                    WHEN pct_stabilized_change <= -15 THEN 'MODERATE — 15-30% loss'
                    ELSE 'Normal attrition'
                END AS deregulation_flag
            FROM stg_building_summary
            WHERE stabilized_units_2019 IS NOT NULL
            ORDER BY pct_stabilized_change ASC
        """,

        #  Medium: Q5 Complaint resolution by borough 
        "complaint_resolution_by_borough": """
            SELECT
                borough,
                COUNT(*)                                                AS total_complaints,
                SUM(CASE WHEN status='Closed' THEN 1 ELSE 0 END)       AS resolved,
                SUM(CASE WHEN is_open=1 THEN 1 ELSE 0 END)             AS unresolved,
                ROUND(100.0*SUM(CASE WHEN status='Closed' THEN 1 ELSE 0 END)/COUNT(*),1)
                                                                        AS resolution_rate_pct,
                COUNT(DISTINCT bbl)                                     AS buildings_with_complaints
            FROM stg_complaints
            GROUP BY borough
            ORDER BY resolution_rate_pct ASC
        """,

        #  Advanced: Q3 ZIP complaint density 
        "zip_complaint_density": """
            WITH zip_complaints AS (
                SELECT
                    zip, borough,
                    COUNT(*)                                            AS complaint_count,
                    SUM(CASE WHEN is_open=1 THEN 1 ELSE 0 END)         AS open_complaints,
                    COUNT(DISTINCT bbl)                                 AS buildings_affected,
                    SUM(total_units)                                    AS total_units_in_zip
                FROM stg_complaints
                GROUP BY zip, borough
            )
            SELECT
                zip, borough,
                complaint_count, open_complaints,
                buildings_affected, total_units_in_zip,
                ROUND(complaint_count*1.0/NULLIF(buildings_affected,0),1) AS complaints_per_building,
                ROUND(complaint_count*1.0/NULLIF(total_units_in_zip,0),2) AS complaints_per_unit,
                SUM(complaint_count) OVER (
                    ORDER BY ROUND(complaint_count*1.0/NULLIF(total_units_in_zip,0),2) DESC
                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                ) AS running_total,
                ROUND(100.0*complaint_count/SUM(complaint_count) OVER(),1) AS pct_of_all,
                RANK() OVER (
                    ORDER BY ROUND(complaint_count*1.0/NULLIF(total_units_in_zip,0),2) DESC
                ) AS density_rank
            FROM zip_complaints
            ORDER BY complaints_per_unit DESC
        """,

        # Advanced: Q5 Composite bad actor scores 
        "bad_actor_scores": """
            WITH
            viol_base AS (
                SELECT
                    sv.owner_name,
                    COUNT(DISTINCT sv.bbl)                              AS buildings,
                    SUM(p.total_units)                                  AS total_units,
                    COUNT(*)                                            AS total_violations,
                    SUM(CASE WHEN sv.class='C' THEN 2 WHEN sv.class='B' THEN 1 ELSE 0 END)
                                                                        AS weighted_violations,
                    SUM(CASE WHEN sv.is_open=1 THEN 1 ELSE 0 END)      AS open_violations,
                    ROUND(100.0*SUM(CASE WHEN sv.is_open=1 THEN 1 ELSE 0 END)/COUNT(*),1)
                                                                        AS open_rate_pct
                FROM stg_violations sv
                JOIN raw_properties p ON p.bbl=sv.bbl
                GROUP BY sv.owner_name
            ),
            complaint_base AS (
                SELECT
                    owner_name,
                    COUNT(*)                                            AS total_complaints,
                    ROUND(100.0*SUM(is_open)/COUNT(*),1)               AS complaint_open_rate,
                    ROUND(COUNT(*)*1.0/SUM(total_units),3)             AS complaints_per_unit
                FROM stg_complaints
                GROUP BY owner_name
            ),
            deregulation_base AS (
                SELECT
                    p.owner_name,
                    ROUND(100.0*(SUM(rs24.stabilized_units)-SUM(rs19.stabilized_units))
                          /NULLIF(SUM(rs19.stabilized_units),0),1)     AS pct_deregulated
                FROM raw_properties p
                LEFT JOIN raw_rent_stabilization rs19 ON rs19.bbl=p.bbl AND rs19.year=2019
                LEFT JOIN raw_rent_stabilization rs24 ON rs24.bbl=p.bbl AND rs24.year=2024
                GROUP BY p.owner_name
            ),
            combined AS (
                SELECT
                    v.owner_name, v.buildings, v.total_units,
                    v.total_violations, v.open_rate_pct,
                    ROUND(v.weighted_violations*1.0/NULLIF(v.total_units,0),3) AS weighted_viol_per_unit,
                    COALESCE(c.total_complaints,0)                      AS total_complaints,
                    COALESCE(c.complaints_per_unit,0)                   AS complaints_per_unit,
                    COALESCE(c.complaint_open_rate,0)                   AS complaint_open_rate,
                    COALESCE(d.pct_deregulated,0)                       AS pct_deregulated
                FROM viol_base v
                LEFT JOIN complaint_base    c ON c.owner_name=v.owner_name
                LEFT JOIN deregulation_base d ON d.owner_name=v.owner_name
            ),
            normalized AS (
                SELECT *,
                    ROUND(100.0*(weighted_viol_per_unit  -MIN(weighted_viol_per_unit)  OVER())/
                          NULLIF(MAX(weighted_viol_per_unit)  OVER()-MIN(weighted_viol_per_unit)  OVER(),0),1) AS score_violation_intensity,
                    ROUND(100.0*(open_rate_pct           -MIN(open_rate_pct)           OVER())/
                          NULLIF(MAX(open_rate_pct)           OVER()-MIN(open_rate_pct)           OVER(),0),1) AS score_noncompliance,
                    ROUND(100.0*(ABS(pct_deregulated)    -MIN(ABS(pct_deregulated))    OVER())/
                          NULLIF(MAX(ABS(pct_deregulated))    OVER()-MIN(ABS(pct_deregulated))    OVER(),0),1) AS score_deregulation,
                    ROUND(100.0*(complaints_per_unit     -MIN(complaints_per_unit)     OVER())/
                          NULLIF(MAX(complaints_per_unit)     OVER()-MIN(complaints_per_unit)     OVER(),0),1) AS score_complaint_burden,
                    ROUND(100.0*(complaint_open_rate     -MIN(complaint_open_rate)     OVER())/
                          NULLIF(MAX(complaint_open_rate)     OVER()-MIN(complaint_open_rate)     OVER(),0),1) AS score_complaint_resolution
                FROM combined
            )
            SELECT
                owner_name, buildings, total_units, total_violations, pct_deregulated,
                score_violation_intensity, score_noncompliance, score_deregulation,
                score_complaint_burden, score_complaint_resolution,
                ROUND((score_violation_intensity*0.30)+(score_noncompliance*0.20)+
                      (score_deregulation*0.30)+(score_complaint_burden*0.10)+
                      (score_complaint_resolution*0.10),1)              AS composite_score,
                CASE
                    WHEN ROUND((score_violation_intensity*0.30)+(score_noncompliance*0.20)+
                               (score_deregulation*0.30)+(score_complaint_burden*0.10)+
                               (score_complaint_resolution*0.10),1) >= 70
                    THEN 'TIER 1 — Immediate Investigation'
                    WHEN ROUND((score_violation_intensity*0.30)+(score_noncompliance*0.20)+
                               (score_deregulation*0.30)+(score_complaint_burden*0.10)+
                               (score_complaint_resolution*0.10),1) >= 40
                    THEN 'TIER 2 — Enhanced Monitoring'
                    ELSE 'TIER 3 — Standard Monitoring'
                END AS investigation_tier,
                RANK() OVER (ORDER BY
                    ROUND((score_violation_intensity*0.30)+(score_noncompliance*0.20)+
                          (score_deregulation*0.30)+(score_complaint_burden*0.10)+
                          (score_complaint_resolution*0.10),1) DESC
                ) AS priority_rank
            FROM normalized
            ORDER BY composite_score DESC
        """,
    }

    results = {}
    for name, query in queries.items():
        log.info(f"  Exporting: {name}")
        df = pd.read_sql_query(query, conn)
        csv_path = output_dir / f"{name}.csv"
        df.to_csv(csv_path, index=False)
        log.info(f"    → {csv_path} ({len(df)} rows)")
        results[name] = df

    return results


def print_investigation_summary(results: dict[str, pd.DataFrame], output_dir: pathlib.Path) -> None:
    """
    Print a plain-English investigation summary — the kind an analyst
    would attach to a briefing for an attorney.
    """
    scores_df    = results["bad_actor_scores"]
    dereg_df     = results["deregulation_flags"]
    zip_df       = results["zip_complaint_density"]
    res_df       = results["complaint_resolution_by_borough"]

    tier1 = scores_df[scores_df["investigation_tier"].str.startswith("TIER 1")]
    tier2 = scores_df[scores_df["investigation_tier"].str.startswith("TIER 2")]

    critical_dereg = dereg_df[dereg_df["deregulation_flag"].str.startswith("CRITICAL")]
    high_dereg     = dereg_df[dereg_df["deregulation_flag"].str.startswith("HIGH")]

    top_zip    = zip_df.iloc[0] if not zip_df.empty else {}
    worst_res  = res_df.iloc[0] if not res_df.empty else {}

    report = textwrap.dedent(f"""
    
      NYC RENTAL HOUSING INVESTIGATION — SUMMARY REPORT                
      Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}                                    ║

    DATASET OVERVIEW
    
    Buildings analyzed : 15
    Boroughs covered   : Manhattan, Bronx, Brooklyn, Queens, Staten Island
    Violations loaded  : 70
    Complaints loaded  : 71
    Rent stab. records : 90 (15 buildings × 6 years, 2019–2024)

    ── FINDING 1: BAD ACTOR SCORING 
    Landlords flagged as TIER 1 (Immediate Investigation):
    {chr(10).join(f"  • {row['owner_name']} — composite score: {row['composite_score']}" for _, row in tier1.iterrows()) or "  None"}

    Landlords flagged as TIER 2 (Enhanced Monitoring):
    {chr(10).join(f"  • {row['owner_name']} — composite score: {row['composite_score']}" for _, row in tier2.iterrows()) or "  None"}

    ── FINDING 2: RENT DEREGULATION 
    Buildings with CRITICAL deregulation (>50% stabilized unit loss, 2019–2024):
    {chr(10).join(f"  • {row['address']} ({row['owner_name']}) — {row['pct_stabilized_change']}% change" for _, row in critical_dereg.iterrows()) or "  None"}

    Buildings with HIGH deregulation (30–50% loss):
    {chr(10).join(f"  • {row['address']} ({row['owner_name']}) — {row['pct_stabilized_change']}% change" for _, row in high_dereg.iterrows()) or "  None"}

    ── FINDING 3: GEOGRAPHIC COMPLAINT CLUSTERING 
    Highest complaint density ZIP: {top_zip.get('zip','N/A')} ({top_zip.get('borough','N/A')})
      Complaints per unit : {top_zip.get('complaints_per_unit','N/A')}
      Buildings affected  : {top_zip.get('buildings_affected','N/A')}
      % of all complaints : {top_zip.get('pct_of_all','N/A')}%

    ── FINDING 4: COMPLAINT RESOLUTION 
    Borough with lowest complaint resolution rate: {worst_res.get('borough','N/A')}
      Resolution rate : {worst_res.get('resolution_rate_pct','N/A')}%
      Unresolved      : {worst_res.get('unresolved','N/A')} of {worst_res.get('total_complaints','N/A')} complaints

    ── RECOMMENDED NEXT STEPS 
    1. Request DHCR rent rolls for Tier 1 landlords to confirm deregulation
    2. Cross-reference HPD violation data with ACRIS deed transfers
    3. Subpoena building management records for 2001001, 2001002, 2001003
    4. Map Tier 1 buildings against tenant harassment complaint history

    OUTPUT FILES
    
    All results exported to: {output_dir}/
    """)

    print(report)
    (output_dir / "investigation_summary.txt").write_text(report)
    log.info("Investigation summary written to outputs/investigation_summary.txt")


# 
# Main pipeline
# 
def main():
    log.info("=" * 60)
    log.info("NYC Rental Housing Investigation Pipeline — START")
    log.info("=" * 60)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # Remove stale DB if present (clean run)
    if DB_PATH.exists():
        DB_PATH.unlink()
        log.info("Removed existing database for clean run")

    conn = get_connection(DB_PATH)
    log.info(f"Connected to SQLite: {DB_PATH}")

    # Step 1 & 2: Schema, seed data, staging views
    for sql_file in SQL_FILES[:2]:  # 01 and 02 only — DDL/DML files
        run_sql_file(conn, SQL_DIR / sql_file)

    # Step 3: Run analytical queries and export to CSV
    log.info("Exporting analytical results to CSV...")
    results = export_results(conn, OUTPUT_DIR)

    # Step 4: Print summary report
    print_investigation_summary(results, OUTPUT_DIR)

    conn.close()
    log.info("Pipeline complete.")


if __name__ == "__main__":
    main()
