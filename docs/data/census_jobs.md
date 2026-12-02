# Census employment at place of work (EMP)

- **Source:** INSEE population census, detailed employment tables and Melodi;
  configured source URLs are in `config/sources.yaml`. This is not the EMP
  2019 mobility survey. Licence: INSEE open data; check source terms.
- **Vintages:** 2021 and 2023 census reference years.
- **Local path:** `data/raw/emp/2021/` and `data/raw/emp/2023/`.
- **CRS:** none. Keys are commune codes, not coordinates.

## Files and contents

The four 2021 ZIPs each contain the identically named CSV. They are
semicolon-delimited, Windows-1252; `NB` is a fractional estimate. `NIVGEO`
is `COM` (commune) or `ARM` (municipal arrondissement). Do not add ARM rows
to their parent commune. Sizes are compressed ZIP sizes.

| ZIP | Bytes | Rows | Cross-tabulation |
|---|---:|---:|---|
| `TD_EMP1_2021_csv.zip` | 8,096,650 | 916,785 | Age `AGEQ20_65`, sex `SEXE`, status `STAT`, work time `TP` |
| `TD_EMP2_2021_csv.zip` | 7,400,554 | 786,238 | Industry `NA38`, employment status `STATR`, sex |
| `TD_EMP3_2021_csv.zip` | 10,401,520 | 1,173,227 | Occupation `CS3_29`, industry `NA5`, sex |
| `TD_EMP4_2021_csv.zip` | 3,667,609 | 353,477 | Employment form `EMPL`, sex, work time `TP` |

Common columns: `NIVGEO` (geography type), `CODGEO` (string geography
code, preserving leading zeros), `LIBGEO` (name), the tabulation columns
listed above (string codes), and `NB` (number of jobs). The four ZIPs have
respectively 910,946, 780,676, 1,164,590 and 351,903 commune rows; the
remainder are ARM rows. The tables are detailed cross-tabs, not pre-summed
commune totals.

All four 2023 files have the common columns below. Geography types observed
are `COM`, `ARM`, `EPCI`, `DEP`, `REG`, `FRANCE`, `ARR`, `UU2020`,
`BV2022`, `AAV2020` and `ZE2020`. Always filter `GEO_OBJECT` as well as `GEO`.

| Parquet file (`emp-2023-…`) | Bytes | Rows | Additional dimensions |
|---|---:|---:|---|
| `ageempform.parquet` | 65,899,418 | 13,533,156 | `SEX`, `WKTIME`, `AGE`, `EMPFORM`, `EMPSTA_ENQ` |
| `empformactivity.parquet` | 55,207,059 | 14,660,919 | `SEX`, `EMPFORM`, `EMP_ACTIVITY` (38 industries plus total), `EMPSTA_ENQ` |
| `empformwktime.parquet` | 12,032,112 | 1,503,684 | `EMPFORM`, `SEX`, `WKTIME`, `EMPSTA_ENQ` |
| `pcsactivity.parquet` | 80,145,498 | 22,555,260 | `SEX`, `EMP_ACTIVITY` (NA5 plus total), `EMPSTA_ENQ`, `PCS` |

| Common column | DuckDB type | Meaning / example |
|---|---|---|
| `GEO` | `VARCHAR` | Geography code; `33063` for Bordeaux |
| `GEO_OBJECT` | `VARCHAR` | Geography type; `COM` |
| `TIME_PERIOD` | `DATE` | Reference date; `2023-01-01` |
| `FREQ` | `VARCHAR` | Frequency; `A` |
| `RP_MEASURE` | `VARCHAR` | Measure; `NBEMP`, jobs at workplace |
| `OBS_VALUE` | `DOUBLE` | Estimated number of jobs, possibly fractional |
| `OBS_STATUS` | `VARCHAR` | Observation status; `A` in all four files |

All additional dimension columns are `VARCHAR`; `_T` is the all-category
total where present. `EMPSTA_ENQ = '1'` in these files.

`Aide_lecture_rp_emploi.pdf` (129,936 bytes) explains Melodi filtering:
distinguish place of residence (`LR`) from place of work (`LT`) and principal
from complementary census exploitation; select geography, period and every
relevant dimension before reading `OBS_VALUE`. Its examples include employed
residents in the Dijon attraction area and 94,891 jobs in the Amiens urban
unit in 2021.

Each folder also contains `Table_passage_rp_emploi.xlsx` (21,526 bytes;
identical SHA-256 in both folders). Its four sheets are
`DS_RP_EMPLOI_LR_PRINC`, `DS_RP_EMPLOI_LR_COMP`,
`DS_RP_EMPLOI_LT_PRINC`, `DS_RP_EMPLOI_LT_COMP`: dimension selectors, label
and equivalent 2021 aggregate variable where available. It is an aggregate
variable passage table, not a row-by-row 2021 detailed-table crosswalk.

## Comparable sector totals

For 2021 sum `NB` in `TD_EMP3` over all sexes and occupations by `CODGEO`,
`NA5`, selecting `NIVGEO = 'COM'`. For 2023 use `pcsactivity` with
`GEO_OBJECT = 'COM'`, `SEX = '_T'`, `PCS = '_T'`,
`EMPSTA_ENQ = '1'`, `RP_MEASURE = 'NBEMP'`; use each `EMP_ACTIVITY` sector
once, or `_T` for the total. The passage table's LT complementary sheet
confirms the same five codes and their 2021 aggregate variables:

| NA5 / `EMP_ACTIVITY` | Label | 2021 variable |
|---|---|---|
| `AZ` | Agriculture | `C21_EMPLT_AGRI` |
| `BE` | Industry | `C21_EMPLT_INDUS` |
| `FZ` | Construction | `C21_EMPLT_CONST` |
| `GU` | Commerce, transport and miscellaneous services | `C21_EMPLT_CTS` |
| `OQ` | Public administration, education, health and social work | `C21_EMPLT_APESAS` |

These are NA5 aggregates, not individual NACE sections. `OQ` is an activity
sector, not a public-ownership indicator.

### NA38 controls (step 4 J1, section 7.2)

The 2021 TD_EMP2 rows use `SEXE` and `STATR` codes `1` and `2`, not `_T`.
Sum all sexes and statuses after selecting `NIVGEO = 'COM'`. For 2023
empformactivity select `GEO_OBJECT = 'COM'`, `SEX = '_T'`, `EMPFORM = '_T'`,
`EMPSTA_ENQ = '1'`, `RP_MEASURE = 'NBEMP'`, the requested `TIME_PERIOD`
and annual `FREQ = 'A'`; exclude the total `EMP_ACTIVITY = '_T'`.
The same period/frequency selection applies to 2023 pcsactivity.

Bounded samples of both vintages contain these 38 NA38 codes. The approved
12 groups are configured in `config/jobs.yaml`:

| Group | NA38 codes |
|---|---|
| AZ | AZ |
| BE | BZ, CA, CB, CC, CD, CE, CF, CG, CH, CI, CJ, CK, CL, CM, DZ, EZ |
| FZ | FZ |
| GZ | GZ |
| HZ | HZ |
| IZ | IZ |
| JZ-NZ | JA, JB, JC, KZ, LZ, MA, MB, MC, NZ |
| OZ | OZ |
| PZ | PZ |
| QA | QA |
| QB | QB |
| RZ-UZ | RZ, SZ, TZ, UZ |

NA5 `GU` combines GZ, HZ, IZ, JZ-NZ and RZ-UZ; `OQ` combines OZ, PZ,
QA and QB. NA5 remains an independent validation source, not a second jobs
control added to the 12-group total.

### Gironde, native census commune geography

| Sector | 2021 jobs | 2023 jobs |
|---|---:|---:|
| `AZ` | 26,554.52 | 25,687.01 |
| `BE` | 64,077.39 | 67,700.37 |
| `FZ` | 51,078.42 | 53,769.02 |
| `GU` | 356,957.41 | 379,965.77 |
| `OQ` | 229,250.39 | 235,223.56 |
| Total | 727,918.13 | 762,345.73 |

The 2021 detailed table has 535 Gironde communes, 530 with positive jobs;
2023 has 534 communes, 531 with positive jobs. Fractional counts reflect
weighted census estimates, not individual integer observations. Independent
rounded sector totals may not sum exactly to the rounded total; 2023 commune
and department totals differ slightly because of source rounding.

The 2021 `NB` column contains blank values outside Gironde: 528, 456, 870,
108 respectively in EMP1–EMP4, all in three communes; the reason for the
blanks is not established, so do not equate them to zero or assert a
suppression rule. No 2021 EMP3 Gironde values are blank. In 2023 the activity
files contain no null `OBS_VALUE`; all observation statuses in all four
files are `A`. This does not establish a general confidentiality policy.

## 2026 EPCI join

`data/raw/cog/2026/epci_au_01-01-2026.zip` contains
`EPCI_au_01-01-2026.xlsx`, not a CSV. Sheet `Composition_communale` has
`CODGEO`, `LIBGEO`, `EPCI`, `LIBEPCI`, `DEP`, `REG`. Its 534 Gironde
communes all have an EPCI; there are 28 distinct EPCI. The workbook also has
`EPCI`, `Variables`, and `Documentation` sheets.

Directly joining 2021 misses former commune `33409` Saint-Genis-du-Bois
(13.58 jobs). The `COM` sheet of
`data/raw/cog/passage/table_passage_annuelle_2026.zip` maps it to `33008`
Porte-de-Benauge in 2025. Using that sheet's 2021-to-2026 mapping and
joining all 2026 member communes, the 28 full EPCI have 2021 job sums:
minimum 3,523.33 (Fronsadais), median 6,721.92 and maximum 460,138.12
(Bordeaux Métropole). Two member communes are in Dordogne, so these EPCI
totals include jobs outside Gironde; their combined sum is 728,882.58.
No relevant 2021 commune maps to multiple selected EPCI and no selected
2021 job value is blank.

## Control products

Run `python -m landgrid.jobs.controls --year 2021` or `--year 2023`.
The configured output directory is `data/interim/landgrid/`; the two Parquet
files are `jobs_controls_{year}_commune.parquet` and
`jobs_controls_{year}_epci.parquet`, with `jobs_controls_{year}_summary.json`.
Filter `classification = 'group'` for the 12-group controls. Rows with
`classification = 'NA5'` and `NA5:`-prefixed sectors are independent references;
never sum both classifications together. Commune rows also carry the 2026 EPCI.
Fractional source controls remain DOUBLE to preserve control totals.

All summary control totals use the same full selected EPCI scope; communes
outside that scope are counted separately from pilot mapping failures.
Unknown activities, missing pilot observations and passage splits touching
the pilot are errors. Unrelated passage splits do not require allocation.
The noise report includes all 12 groups, including zeros, uses half-open job
size intervals, and includes zeros in the below-five share.

Aggregation conservation uses relative tolerance `1e-9`. Independent NA5
comparisons disclose errors above the configured source rounding tolerance;
the documented two-decimal department totals use a half-cent absolute
tolerance. Neither check rescales or smooths the controls.
Completed products resume only when input and output signatures still match.
Aggregate logs and suppressed-count Markdown summaries are written under
`logs/`. Earlier controls directly under `data/interim/` are superseded and
must not be used: their 12-group mapping and scope comparison were incomplete.

## Sample

Representative public observations: Bordeaux 2023 `COM`, `PCS = '_T'`,
`SEX = '_T'`, `EMP_ACTIVITY = 'GU'`, `OBS_VALUE = 118447.78575`; the
corresponding `_T` total is `211721.3228`. Other examples and all dimension
selectors above are sufficient to avoid treating the detailed rows as totals.
