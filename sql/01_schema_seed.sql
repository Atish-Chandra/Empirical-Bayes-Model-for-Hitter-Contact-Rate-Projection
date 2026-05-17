-- 
-- FILE: 01_schema_seed.sql
-- PURPOSE: Define raw table schema and load synthetic seed data modeled
--          after NYC Open Data sources:
--            - NYC HPD Building Violations
--            - DHCR Rent Stabilization Unit Counts
--            - NYC 311 Service Requests
--            - NYC ACRIS / MapPLUTO (property/owner info)
--
-- NOTE: Seed data is synthetic but structurally mirrors real NYC datasets.
--       The pipeline is designed to swap in real CSV exports from:
--       https://data.cityofnewyork.us
-- 

-- 
-- DROP existing tables (safe re-run)
-- 
DROP TABLE IF EXISTS raw_complaints;
DROP TABLE IF EXISTS raw_rent_stabilization;
DROP TABLE IF EXISTS raw_violations;
DROP TABLE IF EXISTS raw_properties;

-- 
-- TABLE: raw_properties
-- Source analog: NYC MapPLUTO + ACRIS owner data
-- BBL = Borough-Block-Lot (NYC's unique property identifier)
-- 
CREATE TABLE raw_properties (
    bbl          TEXT PRIMARY KEY,  -- e.g. '2001001' (Borough=2/Bronx, Block=001, Lot=001)
    address      TEXT,
    borough      TEXT,
    zip          TEXT,
    owner_name   TEXT,
    building_class TEXT,            -- D=elevator apt, C=walk-up apt, etc.
    year_built   INTEGER,
    total_units  INTEGER
);

-- 
-- TABLE: raw_violations
-- Source analog: NYC HPD Building Violations
-- Class: A=non-hazardous, B=hazardous, C=immediately hazardous
-- 
CREATE TABLE raw_violations (
    violation_id   TEXT PRIMARY KEY,
    bbl            TEXT,
    open_date      TEXT,
    close_date     TEXT,            -- NULL if still open
    class          TEXT,            -- A, B, C
    category       TEXT,            -- HEAT, MOLD, ELEVATOR, STRUCTURAL, PESTS, PLUMBING
    description    TEXT,
    status         TEXT             -- 'Open', 'Close'
);


-- TABLE: raw_rent_stabilization
-- Source analog: DHCR Annual Rent Stabilization Unit Counts
-- Tracks number of stabilized units per building per year
-- 
CREATE TABLE raw_rent_stabilization (
    bbl              TEXT,
    year             INTEGER,
    stabilized_units INTEGER,
    total_units      INTEGER,
    PRIMARY KEY (bbl, year)
)

-- 
-- TABLE: raw_complaints
-- Source analog: NYC 311 Service Requests (housing complaint types)
-- 
CREATE TABLE raw_complaints (
    complaint_id   TEXT PRIMARY KEY,
    bbl            TEXT,
    complaint_date TEXT,
    complaint_type TEXT,
    status         TEXT,            -- 'Open', 'Closed'
    borough        TEXT,
    zip            TEXT
);


-- 
-- SEED DATA
-- Investigation narrative:
--   Apex Holdings LLC (Bronx) emerges as a suspected bad actor with:
--     - Rapid, suspicious decline in rent-stabilized units (possible illegal deregulation)
--     - High volume of Class C (immediately hazardous) unresolved violations
--     - Concentrated 311 complaints in ZIP 10456
--   Rivera Realty (Bronx) shows borderline patterns worth monitoring.
--   Brooklyn and Manhattan landlords show mostly compliant profiles.
-- 

-- 
-- SEED: raw_properties (15 buildings across 5 boroughs)
-- 
INSERT INTO raw_properties VALUES
-- Manhattan
('1001001','123 W 110th St','Manhattan','10026','Midtown Assets LLC','D4',1962,24),
('1001002','456 W 145th St','Manhattan','10031','Midtown Assets LLC','C1',1948,18),
('1001003','789 Riverside Dr','Manhattan','10032','West Side Holdings','D1',1929,32),
-- Bronx (primary investigation targets)
('2001001','100 E 170th St','Bronx','10456','Apex Holdings LLC','C2',1955,20),
('2001002','200 Grand Concourse','Bronx','10456','Apex Holdings LLC','D4',1938,28),
('2001003','300 Tremont Ave','Bronx','10457','Apex Holdings LLC','C1',1961,15),
('2001004','400 Southern Blvd','Bronx','10455','Rivera Realty Inc','C2',1952,22),
('2001005','500 Boston Rd','Bronx','10460','Rivera Realty Inc','C1',1949,19),
-- Brooklyn
('3001001','600 Atlantic Ave','Brooklyn','11217','BK Real Estate Group','D1',1935,30),
('3001002','700 Flatbush Ave','Brooklyn','11225','BK Real Estate Group','C2',1944,25),
('3001003','800 Myrtle Ave','Brooklyn','11221','Greenpoint Partners','C1',1958,20),
('3001004','900 Knickerbocker Ave','Brooklyn','11221','Greenpoint Partners','C2',1963,16),
-- Queens
('4001001','1000 Jamaica Ave','Queens','11432','Queens Property Group','C1',1950,22),
('4001002','1100 Hillside Ave','Queens','11433','Queens Property Group','C2',1956,18),
-- Staten Island
('5001001','1200 Victory Blvd','Staten Island','10301','SI Housing LLC','C1',1967,14);


-- 
-- SEED: raw_violations (~70 rows)
-- Apex Holdings: heavy Class C, largely Open (unresolved)
-- Rivera Realty: moderate B/C, mixed resolution
-- Others: lighter load, mostly resolved
-- 
INSERT INTO raw_violations VALUES
-- Apex 2001001 — 100 E 170th St (worst building)
('V0001','2001001','2020-02-10',NULL,'C','HEAT','No heat or hot water supplied','Open'),
('V0002','2001001','2020-06-15','2020-09-01','B','MOLD','Mold in bathroom walls','Close'),
('V0003','2001001','2021-01-08',NULL,'C','HEAT','Heat below 68 degrees during day','Open'),
('V0004','2001001','2021-03-22',NULL,'C','STRUCTURAL','Ceiling collapse risk in unit 3B','Open'),
('V0005','2001001','2021-07-14',NULL,'B','PESTS','Roach infestation reported','Open'),
('V0006','2001001','2022-01-05',NULL,'C','HEAT','No heat – multiple units','Open'),
('V0007','2001001','2022-04-18',NULL,'C','MOLD','Extensive mold growth stairwell','Open'),
('V0008','2001001','2022-09-30',NULL,'B','PLUMBING','Sewage backup in basement','Open'),
('V0009','2001001','2023-02-11',NULL,'C','STRUCTURAL','Broken fire escape – unit 5A','Open'),
('V0010','2001001','2023-06-20',NULL,'C','ELEVATOR','Elevator out of service 6+ weeks','Open'),
('V0011','2001001','2024-01-15',NULL,'C','HEAT','No heat January – full building','Open'),
('V0012','2001001','2024-03-09',NULL,'B','PESTS','Rat infestation building-wide','Open'),

-- Apex 2001002 — 200 Grand Concourse
('V0013','2001002','2020-05-01',NULL,'C','HEAT','Boiler failure – no hot water','Open'),
('V0014','2001002','2020-11-10','2021-02-01','B','PLUMBING','Leaking pipes units 2A-2C','Close'),
('V0015','2001002','2021-04-22',NULL,'C','MOLD','Black mold 3rd floor hallway','Open'),
('V0016','2001002','2021-08-15',NULL,'B','PESTS','Cockroach infestation','Open'),
('V0017','2001002','2022-02-01',NULL,'C','HEAT','No heat Feb 1–Feb 28','Open'),
('V0018','2001002','2022-07-11',NULL,'C','STRUCTURAL','Unstable balcony railing 4B','Open'),
('V0019','2001002','2023-01-30',NULL,'C','ELEVATOR','Elevator cert expired – unsafe','Open'),
('V0020','2001002','2023-09-14',NULL,'B','MOLD','Mold units 1A through 1D','Open'),
('V0021','2001002','2024-02-03',NULL,'C','HEAT','No heat second winter in a row','Open'),

-- Apex 2001003 — 300 Tremont Ave
('V0022','2001003','2021-03-15',NULL,'C','HEAT','No heat or hot water','Open'),
('V0023','2001003','2021-06-01','2021-08-15','A','PAINT/PLASTER','Peeling paint unit 2A','Close'),
('V0024','2001003','2022-01-12',NULL,'C','HEAT','Heat failure full building','Open'),
('V0025','2001003','2022-08-20',NULL,'B','PESTS','Mice infestation basement','Open'),
('V0026','2001003','2023-04-05',NULL,'C','STRUCTURAL','Broken steps fire exit','Open'),
('V0027','2001003','2024-01-08',NULL,'C','HEAT','No heat January again','Open'),

-- Rivera Realty 2001004 — 400 Southern Blvd
('V0028','2001004','2020-09-01','2020-11-01','B','PLUMBING','Drain backup unit 4C','Close'),
('V0029','2001004','2021-02-10',NULL,'C','HEAT','Heat intermittent Jan–Feb','Open'),
('V0030','2001004','2021-07-22','2021-09-15','A','PAINT/PLASTER','Lead paint chips unit 1B','Close'),
('V0031','2001004','2022-03-18',NULL,'B','MOLD','Mold bathroom units 2A,2B','Open'),
('V0032','2001004','2022-11-05','2023-01-20','C','HEAT','No heat 3 weeks November','Close'),
('V0033','2001004','2023-05-14',NULL,'B','PESTS','Roach complaint unit 3D','Open'),
('V0034','2001004','2024-02-28',NULL,'C','HEAT','Insufficient heat February','Open'),

-- Rivera Realty 2001005 — 500 Boston Rd
('V0035','2001005','2020-12-01','2021-01-15','C','HEAT','No heat December','Close'),
('V0036','2001005','2021-05-20','2021-07-01','B','PLUMBING','Pipe leak 2nd floor','Close'),
('V0037','2001005','2022-02-14',NULL,'C','HEAT','Heat outage Feb 14–28','Open'),
('V0038','2001005','2022-09-10','2022-10-05','A','PAINT/PLASTER','Peeling ceiling 3C','Close'),
('V0039','2001005','2023-06-01',NULL,'B','MOLD','Mold around windows unit 1A','Open'),
('V0040','2001005','2024-01-22',NULL,'B','PESTS','Rodent activity basement','Open'),

-- BK Real Estate 3001001 — 600 Atlantic Ave
('V0041','3001001','2020-04-10','2020-06-15','B','PLUMBING','Sewer backup unit 2B','Close'),
('V0042','3001001','2021-01-15','2021-03-01','C','HEAT','No heat Jan 15–Feb 10','Close'),
('V0043','3001001','2022-06-20','2022-08-01','A','PAINT/PLASTER','Paint peeling stairwell','Close'),
('V0044','3001001','2023-03-12',NULL,'B','MOLD','Mold unit 4A','Open'),
('V0045','3001001','2024-01-09','2024-03-01','C','HEAT','Heat below minimum Jan','Close'),

-- BK Real Estate 3001002 — 700 Flatbush Ave
('V0046','3001002','2020-07-01','2020-09-10','B','PESTS','Cockroach infestation unit 1C','Close'),
('V0047','3001002','2021-11-15','2022-01-20','C','HEAT','Boiler issue Nov–Jan','Close'),
('V0048','3001002','2022-04-22','2022-06-15','A','PAINT/PLASTER','Chipping paint unit 3B','Close'),
('V0049','3001002','2023-08-11',NULL,'B','PLUMBING','Leak from unit 5A to 4A','Open'),

-- Greenpoint Partners 3001003 — 800 Myrtle Ave
('V0050','3001003','2021-02-01','2021-04-01','B','HEAT','Heat low Jan–Mar','Close'),
('V0051','3001003','2022-05-15','2022-07-01','A','PAINT/PLASTER','Peeling paint hallway','Close'),
('V0052','3001003','2023-09-20','2023-11-01','A','PESTS','Single unit pest complaint','Close'),

-- Greenpoint Partners 3001004 — 900 Knickerbocker Ave
('V0053','3001004','2021-08-10','2021-10-01','B','PLUMBING','Drain clog unit 2C','Close'),
('V0054','3001004','2022-12-01','2023-01-15','B','HEAT','Heat issues December','Close'),

-- Midtown Assets 1001001 — 123 W 110th St
('V0055','1001001','2020-03-01','2020-05-15','B','PLUMBING','Water pressure issue 3rd fl','Close'),
('V0056','1001001','2021-10-20','2021-12-01','A','PAINT/PLASTER','Paint hallway 2nd floor','Close'),
('V0057','1001001','2023-02-14','2023-04-01','C','HEAT','Heat below 68° Jan–Feb','Close'),
('V0058','1001001','2024-04-10',NULL,'B','MOLD','Mold unit 1B bathroom','Open'),

-- Midtown Assets 1001002 — 456 W 145th St
('V0059','1001002','2021-05-05','2021-07-01','B','PESTS','Roaches units 4A,4B','Close'),
('V0060','1001002','2022-11-18','2023-01-05','C','HEAT','No heat November','Close'),

-- West Side Holdings 1001003
('V0061','1001003','2020-08-01','2020-10-01','A','PAINT/PLASTER','Lead paint unit 1A','Close'),
('V0062','1001003','2022-03-01','2022-05-10','B','PLUMBING','Pipe burst 4th floor','Close'),

-- Queens Property Group
('V0063','4001001','2021-06-10','2021-08-01','B','PESTS','Mice unit 2B','Close'),
('V0064','4001001','2022-09-15','2022-11-01','C','HEAT','Heat outage 2 weeks','Close'),
('V0065','4001001','2023-12-01',NULL,'B','MOLD','Mold units 3A,3B','Open'),
('V0066','4001002','2021-03-20','2021-05-15','A','PAINT/PLASTER','Paint chips unit 1C','Close'),
('V0067','4001002','2023-07-14','2023-09-01','B','PLUMBING','Sewage smell 2nd floor','Close'),

-- SI Housing
('V0068','5001001','2021-09-01','2021-11-01','B','PLUMBING','Drain backup unit 3A','Close'),
('V0069','5001001','2023-01-10','2023-03-01','C','HEAT','No heat January','Close'),
('V0070','5001001','2024-05-01',NULL,'A','PAINT/PLASTER','Peeling paint lobby','Open');


-- 
-- SEED: raw_rent_stabilization (15 buildings × 6 years = 90 rows)
-- Apex Holdings shows dramatic, suspicious decline in stabilized units
-- 
INSERT INTO raw_rent_stabilization VALUES
-- Apex 2001001: 18→12→10→8→6→6 (-67% cumulative)
('2001001',2019,18,20),('2001001',2020,12,20),('2001001',2021,10,20),
('2001001',2022,8,20), ('2001001',2023,6,20), ('2001001',2024,6,20),
-- Apex 2001002: 26→22→17→13→9→8 (-69% cumulative)
('2001002',2019,26,28),('2001002',2020,22,28),('2001002',2021,17,28),
('2001002',2022,13,28),('2001002',2023,9,28), ('2001002',2024,8,28),
-- Apex 2001003: 14→13→10→8→6→5 (-64% cumulative)
('2001003',2019,14,15),('2001003',2020,13,15),('2001003',2021,10,15),
('2001003',2022,8,15), ('2001003',2023,6,15), ('2001003',2024,5,15),
-- Rivera 2001004: 20→19→18→17→16→15 (-25%, borderline)
('2001004',2019,20,22),('2001004',2020,19,22),('2001004',2021,18,22),
('2001004',2022,17,22),('2001004',2023,16,22),('2001004',2024,15,22),
-- Rivera 2001005: 17→16→15→15→14→13 (-24%)
('2001005',2019,17,19),('2001005',2020,16,19),('2001005',2021,15,19),
('2001005',2022,15,19),('2001005',2023,14,19),('2001005',2024,13,19),
-- Midtown 1001001: stable natural attrition
('1001001',2019,20,24),('1001001',2020,20,24),('1001001',2021,19,24),
('1001001',2022,18,24),('1001001',2023,18,24),('1001001',2024,17,24),
-- Midtown 1001002: stable
('1001002',2019,15,18),('1001002',2020,15,18),('1001002',2021,14,18),
('1001002',2022,14,18),('1001002',2023,13,18),('1001002',2024,13,18),
-- West Side 1001003: stable
('1001003',2019,28,32),('1001003',2020,27,32),('1001003',2021,27,32),
('1001003',2022,26,32),('1001003',2023,26,32),('1001003',2024,25,32),
-- BK 3001001: stable
('3001001',2019,26,30),('3001001',2020,26,30),('3001001',2021,25,30),
('3001001',2022,25,30),('3001001',2023,24,30),('3001001',2024,24,30),
-- BK 3001002: stable
('3001002',2019,22,25),('3001002',2020,22,25),('3001002',2021,21,25),
('3001002',2022,21,25),('3001002',2023,20,25),('3001002',2024,20,25),
-- Greenpoint 3001003: stable
('3001003',2019,18,20),('3001003',2020,18,20),('3001003',2021,18,20),
('3001003',2022,17,20),('3001003',2023,17,20),('3001003',2024,17,20),
-- Greenpoint 3001004: stable
('3001004',2019,14,16),('3001004',2020,14,16),('3001004',2021,14,16),
('3001004',2022,13,16),('3001004',2023,13,16),('3001004',2024,13,16),
-- Queens 4001001: slight decline
('4001001',2019,19,22),('4001001',2020,18,22),('4001001',2021,18,22),
('4001001',2022,17,22),('4001001',2023,17,22),('4001001',2024,16,22),
-- Queens 4001002: stable
('4001002',2019,15,18),('4001002',2020,15,18),('4001002',2021,15,18),
('4001002',2022,14,18),('4001002',2023,14,18),('4001002',2024,14,18),
-- SI 5001001: stable
('5001001',2019,11,14),('5001001',2020,11,14),('5001001',2021,10,14),
('5001001',2022,10,14),('5001001',2023,10,14),('5001001',2024,10,14);


-- 
-- SEED: raw_complaints (~75 rows)
-- Bronx ZIP 10456 (Apex buildings) has highest complaint density
-- 
INSERT INTO raw_complaints VALUES
-- Apex 2001001 complaints (heavy)
('C001','2001001','2020-02-12','HEAT/HOT WATER','Closed','Bronx','10456'),
('C002','2001001','2020-09-14','PESTS','Closed','Bronx','10456'),
('C003','2001001','2021-01-10','HEAT/HOT WATER','Open','Bronx','10456'),
('C004','2001001','2021-03-25','PAINT/PLASTER','Closed','Bronx','10456'),
('C005','2001001','2021-07-16','PESTS','Open','Bronx','10456'),
('C006','2001001','2022-01-07','HEAT/HOT WATER','Open','Bronx','10456'),
('C007','2001001','2022-04-20','MOLD','Open','Bronx','10456'),
('C008','2001001','2022-10-03','PLUMBING','Open','Bronx','10456'),
('C009','2001001','2023-02-14','ELEVATOR','Open','Bronx','10456'),
('C010','2001001','2023-07-01','NOISE','Closed','Bronx','10456'),
('C011','2001001','2024-01-18','HEAT/HOT WATER','Open','Bronx','10456'),
('C012','2001001','2024-03-12','PESTS','Open','Bronx','10456'),

-- Apex 2001002 complaints
('C013','2001002','2020-05-03','HEAT/HOT WATER','Closed','Bronx','10456'),
('C014','2001002','2020-11-12','PLUMBING','Closed','Bronx','10456'),
('C015','2001002','2021-04-25','MOLD','Open','Bronx','10456'),
('C016','2001002','2021-08-18','PESTS','Open','Bronx','10456'),
('C017','2001002','2022-02-03','HEAT/HOT WATER','Open','Bronx','10456'),
('C018','2001002','2022-07-14','ELEVATOR','Open','Bronx','10456'),
('C019','2001002','2023-02-01','ELEVATOR','Open','Bronx','10456'),
('C020','2001002','2023-09-18','MOLD','Open','Bronx','10456'),
('C021','2001002','2024-02-05','HEAT/HOT WATER','Open','Bronx','10456'),

-- Apex 2001003 complaints
('C022','2001003','2021-03-17','HEAT/HOT WATER','Closed','Bronx','10457'),
('C023','2001003','2021-06-03','PAINT/PLASTER','Closed','Bronx','10457'),
('C024','2001003','2022-01-15','HEAT/HOT WATER','Open','Bronx','10457'),
('C025','2001003','2022-08-22','PESTS','Open','Bronx','10457'),
('C026','2001003','2023-04-08','PLUMBING','Open','Bronx','10457'),
('C027','2001003','2024-01-10','HEAT/HOT WATER','Open','Bronx','10457'),

-- Rivera 2001004 complaints
('C028','2001004','2020-09-03','PLUMBING','Closed','Bronx','10455'),
('C029','2001004','2021-02-12','HEAT/HOT WATER','Closed','Bronx','10455'),
('C030','2001004','2021-07-25','PAINT/PLASTER','Closed','Bronx','10455'),
('C031','2001004','2022-03-20','MOLD','Open','Bronx','10455'),
('C032','2001004','2022-11-07','HEAT/HOT WATER','Closed','Bronx','10455'),
('C033','2001004','2023-05-17','PESTS','Open','Bronx','10455'),
('C034','2001004','2024-03-02','HEAT/HOT WATER','Open','Bronx','10455'),

-- Rivera 2001005 complaints
('C035','2001005','2020-12-03','HEAT/HOT WATER','Closed','Bronx','10460'),
('C036','2001005','2021-05-22','PLUMBING','Closed','Bronx','10460'),
('C037','2001005','2022-02-16','HEAT/HOT WATER','Open','Bronx','10460'),
('C038','2001005','2022-09-12','PAINT/PLASTER','Closed','Bronx','10460'),
('C039','2001005','2023-06-03','MOLD','Open','Bronx','10460'),
('C040','2001005','2024-01-25','PESTS','Open','Bronx','10460'),

-- BK 3001001 complaints
('C041','3001001','2020-04-12','PLUMBING','Closed','Brooklyn','11217'),
('C042','3001001','2021-01-18','HEAT/HOT WATER','Closed','Brooklyn','11217'),
('C043','3001001','2022-06-22','PAINT/PLASTER','Closed','Brooklyn','11217'),
('C044','3001001','2023-03-15','MOLD','Open','Brooklyn','11217'),
('C045','3001001','2024-01-11','HEAT/HOT WATER','Closed','Brooklyn','11217'),

-- BK 3001002 complaints
('C046','3001002','2020-07-03','PESTS','Closed','Brooklyn','11225'),
('C047','3001002','2021-11-18','HEAT/HOT WATER','Closed','Brooklyn','11225'),
('C048','3001002','2022-04-25','PAINT/PLASTER','Closed','Brooklyn','11225'),
('C049','3001002','2023-08-14','PLUMBING','Open','Brooklyn','11225'),

-- Greenpoint 3001003 complaints
('C050','3001003','2021-02-03','HEAT/HOT WATER','Closed','Brooklyn','11221'),
('C051','3001003','2022-05-18','PAINT/PLASTER','Closed','Brooklyn','11221'),
('C052','3001003','2023-09-22','PESTS','Closed','Brooklyn','11221'),

-- Greenpoint 3001004 complaints
('C053','3001004','2021-08-12','PLUMBING','Closed','Brooklyn','11221'),
('C054','3001004','2022-12-03','HEAT/HOT WATER','Closed','Brooklyn','11221'),
('C055','3001004','2024-02-14','MOLD','Open','Brooklyn','11221'),

-- Midtown 1001001 complaints
('C056','1001001','2020-03-03','PLUMBING','Closed','Manhattan','10026'),
('C057','1001001','2021-10-22','PAINT/PLASTER','Closed','Manhattan','10026'),
('C058','1001001','2023-02-16','HEAT/HOT WATER','Closed','Manhattan','10026'),
('C059','1001001','2024-04-12','MOLD','Open','Manhattan','10026'),

-- Midtown 1001002 complaints
('C060','1001002','2021-05-07','PESTS','Closed','Manhattan','10031'),
('C061','1001002','2022-11-20','HEAT/HOT WATER','Closed','Manhattan','10031'),

-- West Side 1001003 complaints
('C062','1001003','2020-08-03','PAINT/PLASTER','Closed','Manhattan','10032'),
('C063','1001003','2022-03-03','PLUMBING','Closed','Manhattan','10032'),

-- Queens 4001001 complaints
('C064','4001001','2021-06-12','PESTS','Closed','Queens','11432'),
('C065','4001001','2022-09-17','HEAT/HOT WATER','Closed','Queens','11432'),
('C066','4001001','2023-12-03','MOLD','Open','Queens','11432'),

-- Queens 4001002 complaints
('C067','4001002','2021-03-22','PAINT/PLASTER','Closed','Queens','11433'),
('C068','4001002','2023-07-16','PLUMBING','Closed','Queens','11433'),

-- SI 5001001 complaints
('C069','5001001','2021-09-03','PLUMBING','Closed','Staten Island','10301'),
('C070','5001001','2023-01-12','HEAT/HOT WATER','Closed','Staten Island','10301'),
('C071','5001001','2024-05-03','PAINT/PLASTER','Open','Staten Island','10301');
