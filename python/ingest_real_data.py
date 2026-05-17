"""
ingest_real_data.py

Pulls REAL data from NYC Open Data APIs — column names verified directly
from live API responses and official data dictionaries.

VERIFIED SOURCES:

1. HPD Housing Maintenance Code Violations (wvxf-dwi5)
   Verified from: live API fetch + HPD open data PDF
   Key real columns: violationid, boroid, block, lot, boro, housenumber,
   streetname, zip, class, novdescription, novissueddate (NOT novissuedate),
   currentstatusdate, currentstatus, violationstatus, rentimpairing
   BBL: NOT pre-built → construct from boroid + block + lot
   Some rows also have: bbl, latitude, longitude, nta, bin (but NOT all rows)

2. HPD Housing Maintenance Code Complaints and Problems (ygpa-z7cr)
   *** REPLACES retired dataset uwyv-629c (sunsetted Jan 2024) ***
   Verified from: official NYCDB data dictionary (github.com/nycdb/nycdb)
   Key real columns: ReceivedDate, ProblemID, ComplaintID, BuildingID,
   Borough, HouseNumber, StreetName, PostCode, Block, Lot, Apartment,
   UnitType, SpaceType, Type, MajorCategory, MinorCategory, ProblemCode,
   ComplaintStatus, ComplaintStatusDate, ProblemStatus, ProblemStatusDate,
   StatusDescription, BBL (pre-built!), Bin, Latitude, Longitude, NTA,
   UniqueKey, CommunityBoard
   NOTE: Socrata lowercases all column names in API responses

3. NYC MapPLUTO (64uk-42ks)
   Verified from: live CSV header row from NYC Open Data
   Key real columns: borough (2-letter), block, lot, postcode, address,
   bldgclass, ownername, lotarea, bldgarea, numbldgs, numfloors,
   unitsres, unitstotal, yearbuilt, BBL (field name is uppercase 'BBL'
   in CSV but Socrata API lowercases it to 'bbl')

4. DHCR Rent Stabilization (manual Excel download)
   URL: rentguidelinesboard.cityofnewyork.us/resources/rent-stabilized-building-lists/

USAGE:
    python python/ingest_real_data.py                        # Bronx, 5000 rows
    python python/ingest_real_data.py --borough BRONX --limit 50000
    python python/ingest_real_data.py --borough ALL --limit 200000
    python python/ingest_real_data.py --token YOUR_APP_TOKEN

FREE TOKEN (removes rate throttling):
    https://data.cityofnewyork.us/signup → Developer Settings → Create App Token
    Or: export SOCRATA_APP_TOKEN=your_token_here
"""

import argparse
import logging
import os
import pathlib
import sqlite3
import sys
import time

import pandas as pd
import requests

# 
# Paths
# 
BASE_DIR   = pathlib.Path(__file__).resolve().parent.parent
OUTPUT_DIR = BASE_DIR / "outputs"
DATA_DIR   = BASE_DIR / "data" / "dhcr"
DB_PATH    = OUTPUT_DIR / "nyc_housing.db"
SOCRATA    = "https://data.cityofnewyork.us/resource"

# Dataset IDs
DATASET = {
    "violations": "wvxf-dwi5",   # HPD Violations (daily updates)
    "complaints": "ygpa-z7cr",   # HPD Complaints+Problems (replaces uwyv-629c)
    "properties": "64uk-42ks",   # MapPLUTO
}

# Borough lookups
BORO_CODE  = {"MANHATTAN":"MN","BRONX":"BX","BROOKLYN":"BK","QUEENS":"QN","STATEN ISLAND":"SI"}
BORO_DIGIT = {"MANHATTAN":"1","BRONX":"2","BROOKLYN":"3","QUEENS":"4","STATEN ISLAND":"5"}
BORO_FULL  = {"MN":"Manhattan","BX":"Bronx","BK":"Brooklyn","QN":"Queens","SI":"Staten Island",
              "MANHATTAN":"Manhattan","BRONX":"Bronx","BROOKLYN":"Brooklyn",
              "QUEENS":"Queens","STATEN ISLAND":"Staten Island"}
BORO_FROM_DIGIT = {"1":"Manhattan","2":"Bronx","3":"Brooklyn","4":"Queens","5":"Staten Island"}

# 
logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s [%(levelname)s] %(message)s",
                    handlers=[logging.StreamHandler(sys.stdout)])
log = logging.getLogger(__name__)


# 
# BBL builder — verified from live API data
# Format: boroid(1) + block(5 zero-padded) + lot(4 zero-padded)
# Example: boroid=2, block=3031, lot=15 → '2030310015'
# 
def build_bbl(boroid, block, lot) -> str:
    try:
        return (str(int(float(str(boroid).strip()))).zfill(1) +
                str(int(float(str(block).strip()))).zfill(5) +
                str(int(float(str(lot).strip()))).zfill(4))
    except (ValueError, TypeError):
        return ""


# 
# Socrata fetcher — handles pagination, token auth, polite delays
# 
def fetch(dataset_id: str, where: str, select: str,
          limit: int, token: str = None, order: str = None) -> pd.DataFrame:
    url     = f"{SOCRATA}/{dataset_id}.json"
    headers = {"Accept": "application/json"}
    if token:
        headers["X-App-Token"] = token

    rows, offset, page = [], 0, min(limit, 50_000)
    log.info(f"  Endpoint : {url}")
    log.info(f"  Filter   : {where[:100]}")

    while len(rows) < limit:
        params = {"$select": select, "$where": where,
                  "$limit": page, "$offset": offset}
        if order:
            params["$order"] = order
        try:
            r = requests.get(url, headers=headers, params=params, timeout=60)
            r.raise_for_status()
        except requests.exceptions.HTTPError:
            log.error(f"  HTTP {r.status_code}: {r.text[:300]}")
            break
        except requests.exceptions.ConnectionError:
            log.error("  Connection failed. Check internet access.")
            break

        batch = r.json()
        if not batch:
            break
        rows.extend(batch)
        offset += len(batch)
        log.info(f"    {len(rows):,} rows fetched...")
        if len(batch) < page:
            break
        time.sleep(0.3)

    df = pd.DataFrame(rows)
    log.info(f"  ✓ {len(df):,} total rows retrieved")
    return df


# 
# Violation categorizer (from novdescription text)
# 
def categorize_violation(desc: str) -> str:
    if pd.isna(desc): return "OTHER"
    d = desc.upper()
    if any(x in d for x in ["HEAT","HOT WATER","BOILER","TEMPERATURE","27-2029","27-2031"]):
        return "HEAT"
    if any(x in d for x in ["MOLD","MILDEW","FUNGUS"]):
        return "MOLD"
    if "ELEVATOR" in d:
        return "ELEVATOR"
    if any(x in d for x in ["ROACH","RAT","MICE","MOUSE","PEST","VERMIN","BEDBUG","BED BUG","FLIES"]):
        return "PESTS"
    if any(x in d for x in ["PLUMB","SEWAGE","SEWER","DRAIN","PIPE","LEAK","WATER CLOSET","FAUCET"]):
        return "PLUMBING"
    if any(x in d for x in ["STRUCTURAL","CEILING","COLLAPSE","FIRE ESCAPE","STAIR","DROPLADDER"]):
        return "STRUCTURAL"
    if any(x in d for x in ["PAINT","PLASTER","LEAD","PEELING"]):
        return "PAINT/PLASTER"
    return "OTHER"


# 
# 1. HPD VIOLATIONS → raw_violations
#
# VERIFIED REAL COLUMNS (from live fetch of wvxf-dwi5.json):
#   violationid, buildingid, registrationid, boroid, boro,
#   housenumber, lowhousenumber, highhousenumber, streetname, streetcode,
#   zip, apartment, story, block, lot,
#   class,                   ← A / B / C / I
#   inspectiondate, approveddate, originalcertifybydate, originalcorrectbydate,
#   ordernumber, novid, novdescription,
#   novissueddate,           ← NOTE: 'novissueddate' (with extra 'd'), NOT 'novissuedate'
#   currentstatusid, currentstatus, currentstatusdate,
#   novtype, violationstatus, rentimpairing
#   certifieddate            ← only present on some rows
#   latitude, longitude, communityboard, councildistrict,
#   censustract, bin, bbl, nta  ← only present on SOME rows (not all)
#
# IMPORTANT: bbl field exists on some rows but NOT all — build it ourselves
# to guarantee consistency across all rows.
# 
def ingest_violations(conn, borough, limit, token):
    log.info("\n" + "="*62)
    log.info("STEP 1: HPD Building Violations  [wvxf-dwi5]")
    log.info("  https://data.cityofnewyork.us/Housing-Development/"
             "Housing-Maintenance-Code-Violations/wvxf-dwi5")
    log.info("="*62)

    # Filter: only A/B/C class (exclude I = info orders)
    # violationstatus values: 'Open', 'Close'
    cond = ["class IN('A','B','C')"]
    if borough != "ALL":
        cond.append(f"boro='{borough}'")
    where = " AND ".join(cond)

    # Select only the columns we verified exist
    select = (
        "violationid,boroid,block,lot,boro,"
        "housenumber,streetname,zip,"
        "class,novdescription,"
        "novissueddate,"          # ← correct spelling verified from live API
        "currentstatusdate,currentstatus,violationstatus,"
        "rentimpairing"
    )

    df = fetch(DATASET["violations"], where=where, select=select,
               limit=limit, token=token, order="novissueddate DESC")
    if df.empty:
        log.warning("  No violation data returned.")
        return

    # Build BBL from boroid + block + lot
    df["bbl"] = df.apply(
        lambda r: build_bbl(r.get("boroid",""), r.get("block",""), r.get("lot","")),
        axis=1
    )

    out = pd.DataFrame({
        "violation_id": df["violationid"].astype(str),
        "bbl":          df["bbl"],
        "open_date":    pd.to_datetime(df["novissueddate"], errors="coerce").dt.strftime("%Y-%m-%d"),
        "close_date":   pd.to_datetime(df["currentstatusdate"], errors="coerce").dt.strftime("%Y-%m-%d"),
        "class":        df["class"].str.upper().str.strip(),
        "category":     df["novdescription"].apply(categorize_violation),
        "description":  df["novdescription"].str[:120],
        "status":       df["violationstatus"].str.strip(),  # 'Open' or 'Close'
    })

    # Null close_date for open violations
    out.loc[out["status"] == "Open", "close_date"] = None
    # Keep only rows with a valid 10-digit BBL
    out = out[out["bbl"].str.len() == 10]

    out.to_sql("raw_violations", conn, if_exists="replace", index=False)
    conn.commit()
    log.info(f"  ✓ {len(out):,} rows → raw_violations")
    log.info(f"    Class C: {(out['class']=='C').sum():,}  |  "
             f"Open: {(out['status']=='Open').sum():,}  |  "
             f"Unique buildings: {out['bbl'].nunique():,}")


# 
# 2. HPD COMPLAINTS → raw_complaints
#
# *** IMPORTANT: Old dataset uwyv-629c was RETIRED January 2024 ***
# NEW dataset: Housing Maintenance Code Complaints and Problems (ygpa-z7cr)
#
# VERIFIED REAL COLUMNS (from NYCDB official data dictionary):
#   ReceivedDate, ProblemID, ComplaintID, BuildingID,
#   Borough,               ← full name e.g. "Bronx" (NOT boroid)
#   HouseNumber, StreetName, PostCode,
#   Block, Lot,            ← used to build BBL
#   Apartment, CommunityBoard,
#   UnitType, SpaceType,
#   Type,                  ← "Emergency", "Hazardous", "Immediate Emergency", "Non emergency"
#   MajorCategory,         ← human-readable e.g. "PLUMBING", "PAINT/PLASTER"
#   MinorCategory, ProblemCode,
#   ComplaintStatus,       ← "Close" or "Open"
#   ComplaintStatusDate, ProblemStatus, ProblemStatusDate,
#   StatusDescription, ProblemDuplicateFlag, ComplaintAnonymousFlag,
#   UniqueKey,
#   BBL,                   ← pre-built 10-digit BBL (available on this dataset!)
#   Bin, Latitude, Longitude, CouncilDistrict, CensusTract, NTA
#
# NOTE: Socrata API lowercases all column names:
#   ReceivedDate → receiveddate, ComplaintID → complaintid, BBL → bbl, etc.
# NOTE: Borough is full name ('Bronx') not code — filter with borough='Bronx'
# NOTE: MajorCategory is human-readable text — no need to map from numeric ID
# 
def ingest_complaints(conn, borough, limit, token):
    log.info("\n" + "="*62)
    log.info("STEP 2: HPD Complaints & Problems  [ygpa-z7cr]")
    log.info("  https://data.cityofnewyork.us/Housing-Development/"
             "Housing-Maintenance-Code-Complaints-and-Problems/ygpa-z7cr")
    log.info("  *** Replaces retired dataset uwyv-629c (sunsetted Jan 2024) ***")
    log.info("="*62)

    # Borough filter: this dataset uses full name e.g. 'Bronx' (title case)
    boro_title = BORO_FULL.get(borough, borough).title() if borough != "ALL" else None
    cond = ["receiveddate IS NOT NULL"]
    if boro_title:
        cond.append(f"borough='{boro_title}'")
    where = " AND ".join(cond)

    # Column names are lowercased by Socrata API
    select = (
        "complaintid,problemid,bbl,"          # bbl is pre-built on this dataset
        "borough,postcode,block,lot,"
        "receiveddate,complaintstatus,complaintstatusdate,"
        "type,majorcategory,minorcategory,"   # majorcategory is human-readable text
        "unittype,statusdescription"
    )

    df = fetch(DATASET["complaints"], where=where, select=select,
               limit=limit, token=token, order="receiveddate DESC")
    if df.empty:
        log.warning("  No complaint data returned.")
        return

    # Use pre-built BBL where available; fall back to building from block/lot
    def get_bbl(row):
        bbl = str(row.get("bbl", "")).strip().replace("-","")
        if len(bbl) == 10 and bbl.isdigit():
            return bbl
        # Derive borough digit from borough name
        boro_name = str(row.get("borough","")).strip().title()
        boro_map  = {"Manhattan":"1","Bronx":"2","Brooklyn":"3","Queens":"4","Staten Island":"5"}
        boroid    = boro_map.get(boro_name, "")
        return build_bbl(boroid, row.get("block",""), row.get("lot",""))

    df["bbl_clean"] = df.apply(get_bbl, axis=1)

    out = pd.DataFrame({
        "complaint_id":   df["complaintid"].astype(str),
        "bbl":            df["bbl_clean"],
        "complaint_date": pd.to_datetime(df["receiveddate"], errors="coerce").dt.strftime("%Y-%m-%d"),
        # majorcategory is already human-readable (e.g. "PLUMBING", "PAINT/PLASTER")
        "complaint_type": df.get("majorcategory", pd.Series(["OTHER"]*len(df))).fillna("OTHER").str.upper().str.strip(),
        "status":         df["complaintstatus"].str.strip().str.title(),  # 'Open' or 'Close'→'Close'
        "borough":        df["borough"].str.strip().str.title(),
        "zip":            df.get("postcode", pd.Series([""]*len(df))).astype(str).str[:5],
    })

    out = out[out["bbl"].str.len() == 10].dropna(subset=["complaint_date"])
    # De-duplicate: one row per complaint (dataset has multiple rows per complaint — one per problem)
    out = out.drop_duplicates(subset=["complaint_id"])

    out.to_sql("raw_complaints", conn, if_exists="replace", index=False)
    conn.commit()
    log.info(f"  ✓ {len(out):,} rows → raw_complaints")
    log.info(f"    Open: {(out['status']=='Open').sum():,}  |  "
             f"Closed: {(out['status']=='Close').sum():,}  |  "
             f"Unique buildings: {out['bbl'].nunique():,}")


# 
# 3. MapPLUTO → raw_properties
#
# VERIFIED REAL COLUMNS (from live CSV header of 64uk-42ks):
#   borough (2-letter: MN/BX/BK/QN/SI), block, lot, postcode, address,
#   bldgclass, landuse, ownertype, ownername,
#   lotarea, bldgarea, comarea, resarea,
#   numbldgs, numfloors, unitsres, unitstotal,
#   yearbuilt, yearalter1, yearalter2,
#   borocode, BBL (uppercase in CSV; Socrata API lowercases to 'bbl'),
#   latitude, longitude, xcoord, ycoord, geom
#
# NOTE: 'borough' here is 2-letter code (BX, MN, etc.) NOT full name
# NOTE: 'BBL' in CSV becomes 'bbl' in Socrata JSON response
# NOTE: 'postcode' is zip code field (NOT 'zipcode' or 'zip')
# 
def ingest_properties(conn, borough, limit, token):
    log.info("\n" + "="*62)
    log.info("STEP 3: NYC MapPLUTO — Buildings & Owners  [64uk-42ks]")
    log.info("  https://data.cityofnewyork.us/City-Government/"
             "Primary-Land-Use-Tax-Lot-Output-PLUTO-/64uk-42ks")
    log.info("="*62)

    # MapPLUTO uses 2-letter codes: BX, MN, BK, QN, SI
    cond = ["unitsres > 0"]
    if borough != "ALL":
        bcode = BORO_CODE.get(borough, "BX")
        cond.append(f"borough='{bcode}'")
    where = " AND ".join(cond)

    # Verified column names from CSV header
    select = (
        "bbl,address,borough,postcode,"   # postcode = zip, borough = 2-letter code
        "ownername,bldgclass,"
        "yearbuilt,unitstotal,unitsres,"
        "numbldgs,numfloors"
    )

    # Pull more properties than violations/complaints — we need broad coverage
    prop_limit = min(limit * 10, 500_000)

    df = fetch(DATASET["properties"], where=where, select=select,
               limit=prop_limit, token=token)
    if df.empty:
        log.warning("  No property data returned.")
        return

    out = pd.DataFrame({
        "bbl":            df["bbl"].astype(str).str.strip(),
        "address":        df.get("address", pd.Series(["Unknown"]*len(df))).fillna("Unknown"),
        # borough is 2-letter code → map to full name
        "borough":        df["borough"].map(BORO_FULL).fillna(df["borough"]),
        "zip":            df.get("postcode", pd.Series([""]*len(df))).astype(str).str[:5],
        "owner_name":     df.get("ownername", pd.Series(["Unknown"]*len(df))).fillna("Unknown").str.strip(),
        "building_class": df.get("bldgclass", pd.Series([""]*len(df))).fillna(""),
        "year_built":     pd.to_numeric(df.get("yearbuilt", pd.Series([0]*len(df))), errors="coerce").fillna(0).astype(int),
        "total_units":    pd.to_numeric(df.get("unitstotal", pd.Series([0]*len(df))), errors="coerce").fillna(0).astype(int),
    })

    # Clean up
    out = out[out["bbl"].str.len() == 10]
    out = out[out["total_units"] > 0]
    out = out.drop_duplicates(subset=["bbl"])

    out.to_sql("raw_properties", conn, if_exists="replace", index=False)
    conn.commit()
    log.info(f"  ✓ {len(out):,} rows → raw_properties")
    log.info(f"    Unique owners: {out['owner_name'].nunique():,}  |  "
             f"Boroughs: {out['borough'].nunique()}")


# 
# 4. DHCR Rent Stabilization Excel → raw_rent_stabilization
#
# Download from:
#   https://rentguidelinesboard.cityofnewyork.us/resources/rent-stabilized-building-lists/
#
# Save as: data/dhcr/dhcr_2019.xlsx ... data/dhcr/dhcr_2024.xlsx
#
# Real Excel columns (vary slightly by year):
#   Column 1: BBL (10-digit, sometimes formatted with dashes)
#   UCxxx:    stabilized unit count for that year (e.g. UC2024, UC2023...)
#   + address, zip, owner, etc.
# 
def ingest_dhcr(conn, borough):
    log.info("\n" + "="*62)
    log.info("STEP 4: DHCR Rent Stabilization (Excel files)")
    log.info("  https://rentguidelinesboard.cityofnewyork.us/resources/"
             "rent-stabilized-building-lists/")
    log.info("="*62)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    all_dfs, missing = [], []

    for year in range(2019, 2025):
        path = next((p for p in [
            DATA_DIR / f"dhcr_{year}.xlsx",
            DATA_DIR / f"dhcr_{year}.xls",
            DATA_DIR / f"UC{year}_DHCR.xlsx",
            DATA_DIR / f"Uc{year}_DHCR.xlsx",
        ] if p.exists()), None)

        if not path:
            missing.append(year)
            continue

        log.info(f"  Reading {path.name}...")
        try:
            df = pd.read_excel(path, dtype=str)
            df.columns = df.columns.str.lower().str.strip()

            # Find BBL column
            bbl_col = next((c for c in df.columns if "bbl" in c.lower()), df.columns[0])
            # Find unit count column — year-specific first
            unit_col = next((c for c in [f"uc{year}", f"unitcount{year}", "unitcount", "stabilized"]
                             if c in df.columns), None)
            if not unit_col:
                log.warning(f"  Cannot find unit count column. Available: {list(df.columns[:8])}")
                continue

            sub = df[[bbl_col, unit_col]].copy()
            sub.columns = ["bbl", "stabilized_units"]
            sub["year"] = year
            # Clean BBL: remove dashes/spaces, zero-pad to 10 digits
            sub["bbl"] = (sub["bbl"].astype(str).str.strip()
                              .str.replace(r"[-.\s]","",regex=True).str.zfill(10))
            sub["stabilized_units"] = pd.to_numeric(sub["stabilized_units"], errors="coerce")
            sub = sub.dropna().query("stabilized_units > 0")
            sub["stabilized_units"] = sub["stabilized_units"].astype(int)

            if borough != "ALL":
                digit = BORO_DIGIT.get(borough, "")
                if digit:
                    sub = sub[sub["bbl"].str.startswith(digit)]

            all_dfs.append(sub)
            log.info(f"  ✓ {year}: {len(sub):,} stabilized buildings")

        except Exception as e:
            log.error(f"  Error reading {path.name}: {e}")

    if missing:
        log.warning(f"\n  Missing DHCR files for years: {missing}")
        log.warning("  Download from:")
        log.warning("  https://rentguidelinesboard.cityofnewyork.us/resources/rent-stabilized-building-lists/")
        log.warning("  Save as: data/dhcr/dhcr_YYYY.xlsx  (e.g. dhcr_2019.xlsx)")

    if not all_dfs:
        log.warning("  No DHCR files loaded — skipping. Deregulation analysis will be unavailable.")
        return

    combined = pd.concat(all_dfs, ignore_index=True)
    props     = pd.read_sql("SELECT bbl, total_units FROM raw_properties", conn)
    combined  = combined.merge(props, on="bbl", how="left")
    combined["total_units"] = combined["total_units"].fillna(combined["stabilized_units"]).astype(int)
    combined[["bbl","year","stabilized_units","total_units"]].to_sql(
        "raw_rent_stabilization", conn, if_exists="replace", index=False)
    conn.commit()
    log.info(f"  ✓ {len(combined):,} records → raw_rent_stabilization")


# 
# Post-ingestion validation
# 
def validate(conn):
    log.info("\n── POST-INGESTION VALIDATION ─────────────────────────────────")
    checks = [
        ("raw_properties rows",         "SELECT COUNT(*) FROM raw_properties"),
        ("raw_violations rows",         "SELECT COUNT(*) FROM raw_violations"),
        ("raw_complaints rows",         "SELECT COUNT(*) FROM raw_complaints"),
        ("raw_rent_stabilization rows", "SELECT COUNT(*) FROM raw_rent_stabilization"),
        ("Violations — Class C",        "SELECT COUNT(*) FROM raw_violations WHERE class='C'"),
        ("Violations — Open",           "SELECT COUNT(*) FROM raw_violations WHERE status='Open'"),
        ("Distinct property owners",    "SELECT COUNT(DISTINCT owner_name) FROM raw_properties"),
        ("Buildings with violations",   "SELECT COUNT(DISTINCT bbl) FROM raw_violations"),
        ("Buildings with complaints",   "SELECT COUNT(DISTINCT bbl) FROM raw_complaints"),
        ("BBL join rate (viol→prop)",   """
            SELECT ROUND(100.0 *
                COUNT(DISTINCT CASE WHEN EXISTS(SELECT 1 FROM raw_properties p WHERE p.bbl=v.bbl)
                               THEN v.bbl END) /
                NULLIF(COUNT(DISTINCT v.bbl),0), 1) || '%'
            FROM raw_violations v
        """),
        ("Top borough by violations",   """
            SELECT p.borough || ': ' || COUNT(*) FROM raw_violations v
            JOIN raw_properties p ON p.bbl=v.bbl
            GROUP BY p.borough ORDER BY COUNT(*) DESC LIMIT 1
        """),
    ]
    for label, sql in checks:
        try:
            val = conn.execute(sql).fetchone()[0]
            log.info(f"  {label:<40} {val}")
        except Exception as e:
            log.warning(f"  {label:<40} ERROR: {e}")
    log.info("──────────────────────────────────────────────────────────────")


# 
# Argument parser
# 
def parse_args():
    p = argparse.ArgumentParser(
        description="Ingest real NYC Open Data into the housing investigation pipeline.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python python/ingest_real_data.py
  python python/ingest_real_data.py --borough BRONX --limit 10000
  python python/ingest_real_data.py --borough ALL --limit 100000 --token abc123
  python python/ingest_real_data.py --skip-dhcr
        """
    )
    p.add_argument("--borough", default="BRONX",
                   choices=["MANHATTAN","BRONX","BROOKLYN","QUEENS","STATEN ISLAND","ALL"],
                   help="Borough to filter (default: BRONX)")
    p.add_argument("--limit", type=int, default=5000,
                   help="Max rows per dataset (default 5000; use 50000+ for real analysis)")
    p.add_argument("--token", default=os.environ.get("SOCRATA_APP_TOKEN"),
                   help="Free Socrata app token — removes rate limits")
    p.add_argument("--skip-dhcr", action="store_true",
                   help="Skip DHCR ingestion (if Excel files not yet downloaded)")
    return p.parse_args()


# 
# Main
# 
def main():
    args = parse_args()
    log.info("="*62)
    log.info("NYC RENTAL HOUSING — REAL DATA INGESTION")
    log.info(f"  Borough  : {args.borough}")
    log.info(f"  Limit    : {args.limit:,} rows per dataset")
    log.info(f"  Token    : {'✓ provided (no throttle)' if args.token else '✗ none — may be throttled'}")
    log.info("="*62)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()
        log.info("  Cleared existing database for clean run.")

    conn = sqlite3.connect(DB_PATH)
    try:
        # Create tables (schema only, no seed INSERTs)
        schema = (BASE_DIR/"sql"/"01_schema_seed.sql").read_text()
        ddl = [s.strip() for s in schema.split(";")
               if s.strip() and s.lstrip("-- \n").upper().startswith(("DROP","CREATE"))]
        for stmt in ddl:
            conn.executescript(stmt + ";")

        # Create staging views
        conn.executescript((BASE_DIR/"sql"/"02_staging.sql").read_text())
        conn.commit()
        log.info("  ✓ Schema and staging views created")

        # Ingest in order (properties first — violations/complaints join to it)
        ingest_properties(conn, args.borough, args.limit, args.token)
        ingest_violations(conn, args.borough, args.limit, args.token)
        ingest_complaints(conn, args.borough, args.limit, args.token)
        if not args.skip_dhcr:
            ingest_dhcr(conn, args.borough)

        validate(conn)

        log.info("\n✅  Ingestion complete! Now run:")
        log.info("    python python/etl_pipeline.py   → analysis on real landlord data")
        log.info("    python python/analysis.py        → figures with real NYC buildings")

    except Exception as e:
        log.error(f"Pipeline failed: {e}")
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()
