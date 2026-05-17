-- 
-- FILE: 03_analysis_medium.sql
-- PURPOSE: Medium-complexity analytical queries using joins, aggregations,
--          GROUP BY / HAVING, CASE WHEN, and basic CTEs.
--
-- QUESTIONS ANSWERED:
--   Q1. Violation profile by landlord — count, class breakdown, open rate
--   Q2. Buildings with declining stabilized units (potential deregulation)
--   Q3. Top complaint types by borough — what are tenants reporting?
--   Q4. Buildings flagging on BOTH violations AND deregulation simultaneously
--   Q5. Complaint resolution rate by borough
-- 


-- 
-- Q1. Violation profile by landlord
--     Who has the most violations? What class? How many are unresolved?
-- 
SELECT
    owner_name,
    borough,
    COUNT(*)                                              AS total_violations,
    SUM(CASE WHEN class = 'C' THEN 1 ELSE 0 END)         AS class_c_count,
    SUM(CASE WHEN class = 'B' THEN 1 ELSE 0 END)         AS class_b_count,
    SUM(CASE WHEN class = 'A' THEN 1 ELSE 0 END)         AS class_a_count,
    SUM(CASE WHEN is_open  = 1 THEN 1 ELSE 0 END)        AS open_violations,
    ROUND(
        100.0 * SUM(CASE WHEN is_open = 1 THEN 1 ELSE 0 END) / COUNT(*),
    1)                                                    AS open_rate_pct,
    ROUND(AVG(days_open), 0)                              AS avg_days_open,
    COUNT(DISTINCT bbl)                                   AS buildings_affected
FROM stg_violations
GROUP BY owner_name, borough
ORDER BY total_violations DESC;


-- 
-- Q2. Rent stabilization decline by building
--     Focus on 2019 baseline vs 2024 — which buildings lost the most?
-- 
SELECT
    bbl,
    address,
    borough,
    owner_name,
    stabilized_units_2019,
    stabilized_units_2024,
    stabilized_unit_change,
    pct_stabilized_change,
    CASE
        WHEN pct_stabilized_change <= -50 THEN 'CRITICAL — >50% loss'
        WHEN pct_stabilized_change <= -30 THEN 'HIGH — 30–50% loss'
        WHEN pct_stabilized_change <= -15 THEN 'MODERATE — 15–30% loss'
        ELSE 'Normal attrition'
    END AS deregulation_flag
FROM stg_building_summary
WHERE stabilized_units_2019 IS NOT NULL
ORDER BY pct_stabilized_change ASC;


-- 
-- Q3. Top complaint types by borough
--     What are tenants calling 311 about most, and where?
-- 
SELECT
    borough,
    complaint_type,
    COUNT(*)                                              AS complaint_count,
    SUM(CASE WHEN is_open = 1 THEN 1 ELSE 0 END)        AS open_count,
    ROUND(
        100.0 * SUM(CASE WHEN is_open = 1 THEN 1 ELSE 0 END) / COUNT(*),
    1)                                                    AS open_rate_pct
FROM stg_complaints
GROUP BY borough, complaint_type
HAVING COUNT(*) >= 2
ORDER BY borough, complaint_count DESC;


-- 
-- Q4. Dual-flag buildings — high violations AND declining stabilization
--     These are the buildings most likely warranting further investigation
-- 
WITH violation_flags AS (
    SELECT
        bbl,
        owner_name,
        COUNT(*)                                           AS total_violations,
        SUM(CASE WHEN class = 'C' THEN 1 ELSE 0 END)      AS class_c_count,
        SUM(CASE WHEN is_open = 1 THEN 1 ELSE 0 END)      AS open_violations
    FROM stg_violations
    GROUP BY bbl, owner_name
    HAVING COUNT(*) >= 5                                   -- material violation threshold
       AND SUM(CASE WHEN class = 'C' THEN 1 ELSE 0 END) >= 2
),
deregulation_flags AS (
    SELECT
        bbl,
        pct_stabilized_change
    FROM stg_building_summary
    WHERE pct_stabilized_change <= -20                    -- flagged deregulation threshold
)
SELECT
    v.bbl,
    v.owner_name,
    v.total_violations,
    v.class_c_count,
    v.open_violations,
    ROUND(d.pct_stabilized_change, 1)                     AS pct_stabilized_change,
    'Dual flag: violations + deregulation'                AS investigation_flag
FROM violation_flags v
JOIN deregulation_flags d ON d.bbl = v.bbl
ORDER BY v.class_c_count DESC, d.pct_stabilized_change ASC;


-- 
-- Q5. Complaint resolution rate by borough
--     Are complaints getting resolved — or ignored?
-- 
SELECT
    borough,
    COUNT(*)                                               AS total_complaints,
    SUM(CASE WHEN status = 'Closed' THEN 1 ELSE 0 END)    AS resolved,
    SUM(CASE WHEN is_open = 1 THEN 1 ELSE 0 END)          AS unresolved,
    ROUND(
        100.0 * SUM(CASE WHEN status = 'Closed' THEN 1 ELSE 0 END) / COUNT(*),
    1)                                                     AS resolution_rate_pct,
    COUNT(DISTINCT bbl)                                    AS buildings_with_complaints
FROM stg_complaints
GROUP BY borough
ORDER BY resolution_rate_pct ASC;
