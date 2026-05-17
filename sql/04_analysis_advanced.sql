-- 
-- FILE: 04_analysis_advanced.sql
-- PURPOSE: Advanced analytical queries using window functions, multi-CTE
--          chains, correlated subqueries, and a composite bad actor scoring
--          model — directly mirroring investigative data analysis at the OAG.
--
-- TECHNIQUES:
--   - Window functions: LAG, RANK, DENSE_RANK, PERCENT_RANK, SUM OVER,
--                       ROW_NUMBER, AVG OVER
--   - Multi-step CTE chains (5+ CTEs)
--   - Correlated subqueries
--   - Conditional aggregation inside windows
--   - Composite scoring with percentile normalization
-- 


-- 
-- Q1. Deregulation detection with LAG()
--     Track YoY unit changes per building; flag suspicious single-year drops
--     Window: LAG to access prior year without a self-join
-- 
SELECT
    bbl,
    address,
    owner_name,
    borough,
    year,
    stabilized_units,
    -- Prior year via window LAG (avoids self-join in stg_rent_trends)
    LAG(stabilized_units) OVER (
        PARTITION BY bbl
        ORDER BY year
    ) AS units_prior_year,
    -- YoY change
    stabilized_units - LAG(stabilized_units) OVER (
        PARTITION BY bbl ORDER BY year
    ) AS yoy_unit_change,
    -- YoY pct change
    ROUND(
        100.0 * (stabilized_units - LAG(stabilized_units) OVER (
                     PARTITION BY bbl ORDER BY year))
              / NULLIF(LAG(stabilized_units) OVER (
                     PARTITION BY bbl ORDER BY year), 0),
    1) AS yoy_pct_change,
    -- Cumulative change since first year in window
    stabilized_units - FIRST_VALUE(stabilized_units) OVER (
        PARTITION BY bbl ORDER BY year
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) AS cumulative_change_since_2019,
    -- Running minimum — has the building EVER been lower than now?
    MIN(stabilized_units) OVER (
        PARTITION BY bbl
        ORDER BY year
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) AS running_min_units,
    -- Flag: single year drop > 15% of prior year units
    CASE
        WHEN ROUND(
                100.0 * (stabilized_units - LAG(stabilized_units) OVER (
                             PARTITION BY bbl ORDER BY year))
                      / NULLIF(LAG(stabilized_units) OVER (
                             PARTITION BY bbl ORDER BY year), 0),
             1) <= -15
        THEN 'SUSPICIOUS SINGLE-YEAR DROP'
        ELSE NULL
    END AS deregulation_alert
FROM stg_rent_trends
ORDER BY bbl, year;


-- 
-- Q2. Landlord violation ranking with window RANK
--     Who is worst on each metric? Compare across peers.
-- 
WITH landlord_metrics AS (
    SELECT
        owner_name,
        borough,
        COUNT(DISTINCT bbl)                                    AS buildings,
        COUNT(*)                                               AS total_violations,
        SUM(CASE WHEN class = 'C' THEN 1 ELSE 0 END)          AS class_c_count,
        SUM(CASE WHEN is_open = 1 THEN 1 ELSE 0 END)          AS open_violations,
        ROUND(
            100.0 * SUM(CASE WHEN is_open = 1 THEN 1 ELSE 0 END) / COUNT(*),
        1)                                                     AS open_rate_pct,
        ROUND(AVG(days_open), 0)                               AS avg_days_open,
        SUM(p.total_units)                                     AS total_units_managed
    FROM stg_violations sv
    JOIN raw_properties p ON p.bbl = sv.bbl
    GROUP BY owner_name, borough
)
SELECT
    owner_name,
    borough,
    buildings,
    total_violations,
    class_c_count,
    open_violations,
    open_rate_pct,
    avg_days_open,
    total_units_managed,
    -- Violations per unit managed (intensity metric)
    ROUND(total_violations * 1.0 / NULLIF(total_units_managed, 0), 2) AS viol_per_unit,
    -- Rank worst to best on each metric (1 = worst)
    RANK() OVER (ORDER BY total_violations DESC)        AS rank_by_total_violations,
    RANK() OVER (ORDER BY class_c_count DESC)           AS rank_by_class_c,
    RANK() OVER (ORDER BY open_rate_pct DESC)           AS rank_by_open_rate,
    RANK() OVER (ORDER BY avg_days_open DESC)           AS rank_by_days_open,
    -- Percentile position (0=best, 1=worst)
    ROUND(PERCENT_RANK() OVER (ORDER BY total_violations), 2) AS pctile_total_viol,
    ROUND(PERCENT_RANK() OVER (ORDER BY class_c_count),   2)  AS pctile_class_c
FROM landlord_metrics
ORDER BY class_c_count DESC;


-- 
-- Q3. ZIP code complaint density with running totals
--     Geographic clustering — where are complaints concentrated?
-- 
WITH zip_complaints AS (
    SELECT
        zip,
        borough,
        COUNT(*)                                                  AS complaint_count,
        SUM(CASE WHEN is_open = 1 THEN 1 ELSE 0 END)             AS open_complaints,
        COUNT(DISTINCT bbl)                                       AS buildings_affected,
        SUM(total_units)                                          AS total_units_in_zip
    FROM stg_complaints
    GROUP BY zip, borough
),
zip_density AS (
    SELECT *,
        ROUND(complaint_count * 1.0 / NULLIF(buildings_affected, 0), 1) AS complaints_per_building,
        ROUND(complaint_count * 1.0 / NULLIF(total_units_in_zip, 0), 2) AS complaints_per_unit
    FROM zip_complaints
)
SELECT
    zip,
    borough,
    complaint_count,
    open_complaints,
    buildings_affected,
    total_units_in_zip,
    complaints_per_building,
    complaints_per_unit,
    -- Running total of complaints ordered by density (highest first)
    SUM(complaint_count) OVER (
        ORDER BY complaints_per_unit DESC
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) AS running_total_complaints,
    -- What % of all complaints does this ZIP represent?
    ROUND(
        100.0 * complaint_count /
        SUM(complaint_count) OVER (),
    1) AS pct_of_all_complaints,
    -- Density rank (1 = highest complaint density)
    RANK() OVER (ORDER BY complaints_per_unit DESC) AS density_rank
FROM zip_density
ORDER BY complaints_per_unit DESC;


-- 
-- Q4. Violation trend over time — is it getting worse?
--     Month-over-month new violations with 3-month moving average
-- 
WITH monthly_violations AS (
    SELECT
        year_opened                                              AS yr,
        CASE
            WHEN CAST(SUBSTR(open_date,6,2) AS INTEGER) BETWEEN 1  AND 3  THEN 'Q1'
            WHEN CAST(SUBSTR(open_date,6,2) AS INTEGER) BETWEEN 4  AND 6  THEN 'Q2'
            WHEN CAST(SUBSTR(open_date,6,2) AS INTEGER) BETWEEN 7  AND 9  THEN 'Q3'
            ELSE 'Q4'
        END                                                     AS quarter,
        COUNT(*)                                                AS new_violations,
        SUM(CASE WHEN class = 'C' THEN 1 ELSE 0 END)           AS new_class_c
    FROM stg_violations
    GROUP BY yr, quarter
)
SELECT
    yr,
    quarter,
    new_violations,
    new_class_c,
    -- Prior quarter via LAG
    LAG(new_violations) OVER (ORDER BY yr, quarter)  AS prev_quarter_violations,
    -- QoQ change
    new_violations - LAG(new_violations) OVER (ORDER BY yr, quarter) AS qoq_change,
    -- 4-quarter moving average (smoothed trend)
    ROUND(AVG(CAST(new_violations AS REAL)) OVER (
        ORDER BY yr, quarter
        ROWS BETWEEN 3 PRECEDING AND CURRENT ROW
    ), 1) AS rolling_4q_avg,
    -- Cumulative violations filed to date
    SUM(new_violations) OVER (
        ORDER BY yr, quarter
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) AS cumulative_violations
FROM monthly_violations
ORDER BY yr, quarter;


-- 
-- Q5. COMPOSITE BAD ACTOR SCORE (multi-CTE investigation model)
--     Combines violations, deregulation, and complaint signals into a
--     single ranked score per landlord. This is the investigation prioritization
--     output — the query an analyst would hand to an attorney.
--
--     Scoring dimensions (each 0–100 scaled):
--       A. Violation intensity    = violations per unit (Class C weighted 2×)
--       B. Non-compliance rate    = pct of violations still open
--       C. Deregulation severity  = cumulative % drop in stabilized units
--       D. Complaint burden       = complaints per unit
--       E. Resolution failure     = pct of complaints still unresolved
-- 
WITH
-- Step 1: Violation metrics per landlord
viol_base AS (
    SELECT
        owner_name,
        COUNT(DISTINCT bbl)                                        AS buildings,
        SUM(p.total_units)                                         AS total_units,
        COUNT(*)                                                   AS total_violations,
        SUM(CASE WHEN sv.class = 'C' THEN 2
                 WHEN sv.class = 'B' THEN 1
                 ELSE 0 END)                                       AS weighted_violations,
        SUM(CASE WHEN sv.is_open = 1 THEN 1 ELSE 0 END)           AS open_violations,
        ROUND(100.0 * SUM(CASE WHEN sv.is_open = 1 THEN 1 ELSE 0 END) / COUNT(*), 1)
                                                                   AS open_rate_pct
    FROM stg_violations sv
    JOIN raw_properties p ON p.bbl = sv.bbl
    GROUP BY owner_name
),

-- Step 2: Complaint metrics per landlord
complaint_base AS (
    SELECT
        owner_name,
        COUNT(*)                                                   AS total_complaints,
        SUM(is_open)                                               AS open_complaints,
        ROUND(100.0 * SUM(is_open) / COUNT(*), 1)                 AS complaint_open_rate
    FROM stg_complaints
    GROUP BY owner_name
),

-- Step 3: Deregulation metrics per landlord (2019 → 2024)
deregulation_base AS (
    SELECT
        p.owner_name,
        SUM(rs_2019.stabilized_units)                              AS total_stabilized_2019,
        SUM(rs_2024.stabilized_units)                              AS total_stabilized_2024,
        ROUND(
            100.0 * (SUM(rs_2024.stabilized_units) - SUM(rs_2019.stabilized_units))
                  / NULLIF(SUM(rs_2019.stabilized_units), 0),
        1)                                                         AS pct_deregulated
    FROM raw_properties p
    LEFT JOIN raw_rent_stabilization rs_2019 ON rs_2019.bbl = p.bbl AND rs_2019.year = 2019
    LEFT JOIN raw_rent_stabilization rs_2024 ON rs_2024.bbl = p.bbl AND rs_2024.year = 2024
    GROUP BY p.owner_name
),

-- Step 4: Join all signals together
combined AS (
    SELECT
        v.owner_name,
        v.buildings,
        v.total_units,
        v.total_violations,
        v.open_rate_pct,
        ROUND(v.weighted_violations * 1.0 / NULLIF(v.total_units, 0), 3) AS weighted_viol_per_unit,
        c.total_complaints,
        ROUND(c.total_complaints  * 1.0 / NULLIF(v.total_units, 0), 3)   AS complaints_per_unit,
        c.complaint_open_rate,
        d.pct_deregulated
    FROM viol_base v
    LEFT JOIN complaint_base   c ON c.owner_name = v.owner_name
    LEFT JOIN deregulation_base d ON d.owner_name = v.owner_name
),

-- Step 5: Normalize each metric to 0–100 using min-max scaling
normalized AS (
    SELECT
        owner_name,
        buildings,
        total_units,
        total_violations,
        pct_deregulated,
        complaint_open_rate,
        -- Scale each metric: (val - min) / (max - min) * 100
        ROUND(100.0 * (weighted_viol_per_unit   - MIN(weighted_viol_per_unit)   OVER ())
                    / NULLIF(MAX(weighted_viol_per_unit)   OVER () - MIN(weighted_viol_per_unit)   OVER (), 0), 1) AS score_violation_intensity,
        ROUND(100.0 * (open_rate_pct            - MIN(open_rate_pct)            OVER ())
                    / NULLIF(MAX(open_rate_pct)            OVER () - MIN(open_rate_pct)            OVER (), 0), 1) AS score_noncompliance,
        ROUND(100.0 * (ABS(COALESCE(pct_deregulated,0)) - MIN(ABS(COALESCE(pct_deregulated,0))) OVER ())
                    / NULLIF(MAX(ABS(COALESCE(pct_deregulated,0))) OVER () - MIN(ABS(COALESCE(pct_deregulated,0))) OVER (), 0), 1) AS score_deregulation,
        ROUND(100.0 * (COALESCE(complaints_per_unit,0)  - MIN(COALESCE(complaints_per_unit,0))  OVER ())
                    / NULLIF(MAX(COALESCE(complaints_per_unit,0))  OVER () - MIN(COALESCE(complaints_per_unit,0))  OVER (), 0), 1) AS score_complaint_burden,
        ROUND(100.0 * (COALESCE(complaint_open_rate,0)  - MIN(COALESCE(complaint_open_rate,0))  OVER ())
                    / NULLIF(MAX(COALESCE(complaint_open_rate,0))  OVER () - MIN(COALESCE(complaint_open_rate,0))  OVER (), 0), 1) AS score_complaint_resolution
    FROM combined
)

-- Step 6: Composite score = weighted average of all dimensions
--         Weights: violations 30%, non-compliance 20%, deregulation 30%, complaints 10%, resolution 10%
SELECT
    owner_name,
    buildings,
    total_units,
    total_violations,
    pct_deregulated,
    score_violation_intensity,
    score_noncompliance,
    score_deregulation,
    score_complaint_burden,
    score_complaint_resolution,
    -- Composite weighted score
    ROUND(
        (score_violation_intensity   * 0.30) +
        (score_noncompliance         * 0.20) +
        (score_deregulation          * 0.30) +
        (score_complaint_burden      * 0.10) +
        (score_complaint_resolution  * 0.10),
    1) AS composite_bad_actor_score,
    -- Final investigation tier
    CASE
        WHEN ROUND(
            (score_violation_intensity   * 0.30) +
            (score_noncompliance         * 0.20) +
            (score_deregulation          * 0.30) +
            (score_complaint_burden      * 0.10) +
            (score_complaint_resolution  * 0.10),
        1) >= 70 THEN 'TIER 1 — Immediate Investigation'
        WHEN ROUND(
            (score_violation_intensity   * 0.30) +
            (score_noncompliance         * 0.20) +
            (score_deregulation          * 0.30) +
            (score_complaint_burden      * 0.10) +
            (score_complaint_resolution  * 0.10),
        1) >= 40 THEN 'TIER 2 — Enhanced Monitoring'
        ELSE           'TIER 3 — Standard Monitoring'
    END AS investigation_tier,
    -- Rank 1 = highest priority
    RANK() OVER (ORDER BY
        (score_violation_intensity   * 0.30) +
        (score_noncompliance         * 0.20) +
        (score_deregulation          * 0.30) +
        (score_complaint_burden      * 0.10) +
        (score_complaint_resolution  * 0.10) DESC
    ) AS investigation_priority_rank
FROM normalized
ORDER BY composite_bad_actor_score DESC;
