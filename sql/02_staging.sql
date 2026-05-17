-- 
-- FILE: 02_staging.sql
-- PURPOSE: ETL Transform layer — clean, join, and derive fields from raw tables.
--          Creates views that serve as the single source of truth for analysis.
--
-- LAYERS:
--   stg_violations  — enriched violations with owner info and derived flags
--   stg_complaints  — enriched complaints with building context
--   stg_rent_trends — YoY stabilized unit change per building
--   stg_building_summary — denormalized building-level rollup for analysis
-- 

DROP VIEW IF EXISTS stg_building_summary;
DROP VIEW IF EXISTS stg_rent_trends;
DROP VIEW IF EXISTS stg_complaints;
DROP VIEW IF EXISTS stg_violations;


-- 
-- VIEW: stg_violations
-- Joins violations to property/owner data, derives severity flags
-- 
CREATE VIEW stg_violations AS
SELECT
    v.violation_id,
    v.bbl,
    p.address,
    p.borough,
    p.zip,
    p.owner_name,
    p.total_units,
    v.open_date,
    v.close_date,
    v.class,
    v.category,
    v.description,
    v.status,
    -- Derived: days open (NULL if closed same day)
    CASE
        WHEN v.status = 'Open'
        THEN CAST(julianday('2024-12-31') - julianday(v.open_date) AS INTEGER)
        ELSE CAST(julianday(v.close_date) - julianday(v.open_date) AS INTEGER)
    END AS days_open,
    -- Derived: is this a serious (Class B or C) violation?
    CASE WHEN v.class IN ('B','C') THEN 1 ELSE 0 END AS is_serious,
    -- Derived: is this still unresolved?
    CASE WHEN v.status = 'Open' THEN 1 ELSE 0 END AS is_open,
    -- Derived: year opened for time-series aggregation
    CAST(SUBSTR(v.open_date, 1, 4) AS INTEGER) AS year_opened
FROM raw_violations v
JOIN raw_properties p ON p.bbl = v.bbl;


-- 
-- VIEW: stg_complaints
-- Joins complaints to property/owner context
-- 
CREATE VIEW stg_complaints AS
SELECT
    c.complaint_id,
    c.bbl,
    p.address,
    p.borough,
    p.zip,
    p.owner_name,
    p.total_units,
    c.complaint_date,
    c.complaint_type,
    c.status,
    CAST(SUBSTR(c.complaint_date, 1, 4) AS INTEGER) AS year_filed,
    CAST(SUBSTR(c.complaint_date, 6, 2) AS INTEGER) AS month_filed,
    -- Derived: is complaint still unresolved?
    CASE WHEN c.status = 'Open' THEN 1 ELSE 0 END AS is_open
FROM raw_complaints c
JOIN raw_properties p ON p.bbl = c.bbl;


-- 
-- VIEW: stg_rent_trends
-- Calculates YoY change in stabilized units per building
-- Uses self-join to access prior year (no window functions yet — medium layer)
-- 
CREATE VIEW stg_rent_trends AS
SELECT
    r.bbl,
    p.address,
    p.borough,
    p.owner_name,
    p.total_units,
    r.year,
    r.stabilized_units,
    r.stabilized_units AS units_this_year,
    prev.stabilized_units AS units_prior_year,
    -- Units lost vs prior year
    (r.stabilized_units - COALESCE(prev.stabilized_units, r.stabilized_units)) AS yoy_unit_change,
    -- Pct change vs prior year
    CASE
        WHEN prev.stabilized_units IS NULL OR prev.stabilized_units = 0 THEN NULL
        ELSE ROUND(
            100.0 * (r.stabilized_units - prev.stabilized_units) / prev.stabilized_units,
            2
        )
    END AS yoy_pct_change,
    -- Baseline (2019) for cumulative tracking
    base.stabilized_units AS baseline_2019_units,
    -- Cumulative loss vs 2019 baseline
    (r.stabilized_units - base.stabilized_units) AS cumulative_unit_change,
    -- Cumulative pct change vs 2019
    CASE
        WHEN base.stabilized_units = 0 THEN NULL
        ELSE ROUND(
            100.0 * (r.stabilized_units - base.stabilized_units) / base.stabilized_units,
            2
        )
    END AS cumulative_pct_change
FROM raw_rent_stabilization r
JOIN raw_properties p           ON p.bbl = r.bbl
-- Self-join: get prior year row
LEFT JOIN raw_rent_stabilization prev
    ON prev.bbl = r.bbl AND prev.year = r.year - 1
-- Self-join: get 2019 baseline
LEFT JOIN raw_rent_stabilization base
    ON base.bbl = r.bbl AND base.year = 2019;


-- 
-- VIEW: stg_building_summary
-- Denormalized rollup combining violations, complaints, and rent data
-- Used as input for analysis and ML scoring queries
-- 
CREATE VIEW stg_building_summary AS
SELECT
    p.bbl,
    p.address,
    p.borough,
    p.zip,
    p.owner_name,
    p.total_units,

    -- === Violation metrics ===
    COALESCE(v.total_violations, 0)   AS total_violations,
    COALESCE(v.open_violations, 0)    AS open_violations,
    COALESCE(v.class_c_violations, 0) AS class_c_violations,
    COALESCE(v.class_b_violations, 0) AS class_b_violations,
    COALESCE(v.avg_days_open, 0)      AS avg_days_open_violations,
    ROUND(COALESCE(v.total_violations, 0) * 1.0 /
          NULLIF(p.total_units, 0), 2) AS violations_per_unit,

    -- === Complaint metrics ===
    COALESCE(c.total_complaints, 0)   AS total_complaints,
    COALESCE(c.open_complaints, 0)    AS open_complaints,
    ROUND(COALESCE(c.total_complaints, 0) * 1.0 /
          NULLIF(p.total_units, 0), 2) AS complaints_per_unit,

    -- === Rent stabilization metrics (2024 vs 2019) ===
    rs_2019.stabilized_units          AS stabilized_units_2019,
    rs_2024.stabilized_units          AS stabilized_units_2024,
    (rs_2024.stabilized_units - rs_2019.stabilized_units) AS stabilized_unit_change,
    CASE
        WHEN rs_2019.stabilized_units = 0 THEN NULL
        ELSE ROUND(
            100.0 * (rs_2024.stabilized_units - rs_2019.stabilized_units)
                  / rs_2019.stabilized_units,
        2)
    END AS pct_stabilized_change

FROM raw_properties p

LEFT JOIN (
    SELECT
        bbl,
        COUNT(*)                                               AS total_violations,
        SUM(CASE WHEN status = 'Open' THEN 1 ELSE 0 END)      AS open_violations,
        SUM(CASE WHEN class = 'C' THEN 1 ELSE 0 END)          AS class_c_violations,
        SUM(CASE WHEN class = 'B' THEN 1 ELSE 0 END)          AS class_b_violations,
        ROUND(AVG(CASE WHEN status = 'Open'
              THEN CAST(julianday('2024-12-31') - julianday(open_date) AS REAL)
              ELSE CAST(julianday(close_date) - julianday(open_date) AS REAL)
              END), 0)                                         AS avg_days_open
    FROM raw_violations
    GROUP BY bbl
) v ON v.bbl = p.bbl

LEFT JOIN (
    SELECT
        bbl,
        COUNT(*)                                              AS total_complaints,
        SUM(CASE WHEN status = 'Open' THEN 1 ELSE 0 END)     AS open_complaints
    FROM raw_complaints
    GROUP BY bbl
) c ON c.bbl = p.bbl

LEFT JOIN raw_rent_stabilization rs_2019
    ON rs_2019.bbl = p.bbl AND rs_2019.year = 2019

LEFT JOIN raw_rent_stabilization rs_2024
    ON rs_2024.bbl = p.bbl AND rs_2024.year = 2024;
