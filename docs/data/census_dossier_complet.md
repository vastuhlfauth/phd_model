# Census dossier complet

- **Source:** INSEE census dossier complet, vintages 2021 and 2023.
- **2021 file:** `data/raw/census/2021/dossier_complet_31_12_2024.zip`,
  member `dossier_complet.csv`; 34,993 data rows. `CODGEO` is the commune
  code; the four housing columns below use this same source row count. The CSV
  header has no declared types.
- **2023 file:** `data/raw/census/2023/dossier_complet.parquet`;
  92,615,762 rows. `GEO` (`VARCHAR`) is the geography code and
  `GEO_OBJECT` (`VARCHAR`) identifies its type.

## Housing comparison fields and selectors

| Census year | Field or selector | Type | Meaning |
|---|---|---|---|
| 2021 | `CODGEO` | CSV type not declared | Commune code |
| 2021 | `P21_LOG` | CSV type not declared | Dwellings |
| 2021 | `P21_RP` | CSV type not declared | Main residences |
| 2021 | `P21_RSECOCC` | CSV type not declared | Second homes and occasional dwellings |
| 2021 | `P21_LOGVAC` | CSV type not declared | Vacant dwellings |
| 2023 | `GEO` | `VARCHAR` | Commune code when `GEO_OBJECT=COM` |
| 2023 | `GEO_OBJECT` | `VARCHAR` | Geography type |
| 2023 | `GEO_OBJECT=COM`, `TIME_PERIOD=2023`, `ID_TAB=LOG_T1`, `DS=DS_RP_SERIE_HISTORIQUE` | `VARCHAR` selectors | Commune historical housing table and reference period |
| 2023 | `TAB_MEASURE=DWELLINGS` | `OBS_VALUE` is `DOUBLE` | Dwellings (`P21_LOG` comparison) |
| 2023 | `TAB_MEASURE=DWELLINGS_OCS_DW_MAIN` | `OBS_VALUE` is `DOUBLE` | Main residences (`P21_RP` comparison) |
| 2023 | `TAB_MEASURE=DWELLINGS_OCS_DW_SEC_DW_OCC` | `OBS_VALUE` is `DOUBLE` | Second homes and occasional dwellings (`P21_RSECOCC` comparison) |
| 2023 | `TAB_MEASURE=DWELLINGS_OCS_DW_VAC` | `OBS_VALUE` is `DOUBLE` | Vacant dwellings (`P21_LOGVAC` comparison) |

The 2023 Parquet has no direct `P23_LOG`, `P23_RP`, `P23_RSECOCC`, or
`P23_LOGVAC` columns. Their equivalents are the four `TAB_MEASURE` selectors
above, with values in `OBS_VALUE`. The selector mapping is stored in
`config/origins.yaml`. For department 33, the selected 2023 observations
contain 534 communes per measure (2,136 records); the 2021 file has 535
commune rows for that department.

`LOG_T1` is the guide's historical "evolution of housing by category" table.
The same totals were returned by `LOG_T2` / `DS_RP_LOGEMENT_PRINC`; `LOG_T1`
is used because it is the documented historical series. Earlier periods for
these measures are 1968, 1975, 1982, 1990, 1999, 2007, 2012, and 2017.

## Temporal growth inputs

The 2021 CSV also supplies the 2015 and 2021 commune measures used to estimate
2019-to-2021 growth. For a measure `P`, the two-year factor is
`(P21 / P15)^(1/3)`, the geometric annual growth over the six years from 2015
to 2021 applied for two years.

| Measure | 2015 column | 2021 column | Use |
|---|---|---|---|
| Households | `P15_MEN` | `P21_MEN` | Household variables |
| Population in households | `P15_PMEN` | `P21_PMEN` | Individuals and fallback |
| Ages 25-39 | `P15_POP2539` | `P21_POP2539` | `ind_25_39` |
| Ages 40-54 | `P15_POP4054` | `P21_POP4054` | `ind_40_54` |
| Ages 55-64 | `P15_POP5564` | `P21_POP5564` | `ind_55_64` |
| Ages 65-79 | `P15_POP6579` | `P21_POP6579` | `ind_65_79` |
| Ages 80 and over | `P15_POP80P` | `P21_POP80P` | `ind_80p` |
| Ages 18-24 | `P15_POP1824` | `P21_POP1824` | `ind_18_24` |
| Ages 6-10 | `P15_POP0610` | `P21_POP0610` | `ind_6_10` |
| Ages 11-14 | `P15_POP1114` | `P21_POP1114` | Component of `ind_11_17` and under-6 |
| Ages 15-17 | `P15_POP1517` | `P21_POP1517` | Component of `ind_11_17` |
| Ages under 15 | `P15_POP0014` | `P21_POP0014` | Component for ages 0-5 |

For `ind_11_17`, sum ages 11-14 and 15-17 before calculating growth. Derive
ages 0-5 as under-15 minus ages 6-10 minus ages 11-14; this factor applies to
both `ind_0_3` and `ind_4_5`. As an approved exception pending the section 6.3
specification update, a stable unit uses its own measure only if both derived
counts meet `min_growth_count` in `config/origins.yaml` (default 50). Otherwise
use the growth of the same measure summed across the département's census
communes, and only if that is unavailable use the unit's individual growth.
For 2021-to-2023 growth, use the matching 2021 and 2023 census measures
directly; variables without a census counterpart use their denominator.
Department totals require non-missing values for the measure in the available
commune records. The 2023 census/grid check weights each stable unit's census
counts by its share of located 2022 FF main residences in the run's cells.
Unit counts and their full 2021 main-residence population are reported for
each département fallback; missing population and residence shares are disclosed.
For natural-cell allocation, département factors use the national census inputs,
including neighbouring départements outside the area's growth-unit mapping.
When those factors are unavailable, use national metropolitan census growth
for the same measure. For each measure, sum only comparable stable units
with non-missing values in both years; all-null census records are excluded
before aggregating units. This avoids nullifying national growth because the
2021 source includes 16 metropolitan commune rows with all measures missing.
Invalid growth raises and logs the variable, failure category and count.
The summary counts national-fallback units and natural cells separately.

The corresponding 2023 census selectors are:

| Measure | `ID_TAB` / `DS` | `TAB_MEASURE` |
|---|---|---|
| Population in main residences (individuals) | `LOG_T4` / `DS_RP_SERIE_HISTORIQUE` | `DWELLINGS_POPSIZE_OCS_DW_MAIN` |
| Ages under 15 | `POP_T1` / `DS_RP_POPULATION_PRINC` | `POP_AGE_Y_LT15` |
| Ages 25-39 | `POP_T1` / `DS_RP_POPULATION_PRINC` | `POP_AGE_Y25T39` |
| Ages 40-54 | `POP_T1` / `DS_RP_POPULATION_PRINC` | `POP_AGE_Y40T54` |
| Ages 55-64 | `POP_T1` / `DS_RP_POPULATION_PRINC` | `POP_AGE_Y55T64` |
| Ages 65-79 | `POP_T1` / `DS_RP_POPULATION_PRINC` | `POP_AGE_Y65T79` |
| Ages 80 and over | `POP_T1` / `DS_RP_POPULATION_PRINC` | `POP_AGE_Y_GE80` |
| Ages 6-10 | `FOR_T1` / `DS_RP_EDUCATION_PRINC` | `POP_AGE_Y6T10` |
| Ages 11-14 | `FOR_T1` / `DS_RP_EDUCATION_PRINC` | `POP_AGE_Y11T14` |
| Ages 15-17 | `FOR_T1` / `DS_RP_EDUCATION_PRINC` | `POP_AGE_Y15T17` |
| Ages 18-24 | `FOR_T1` / `DS_RP_EDUCATION_PRINC` | `POP_AGE_Y18T24` |

The 2023 series is filtered to `GEO_OBJECT=COM` and `TIME_PERIOD=2023`; values
are in `OBS_VALUE`. `DWELLINGS_POPSIZE_OCS_DW_MAIN` measures the population
living in main residences and is the 2023 counterpart to `P21_PMEN`.
`POP` is total population, not population in main residences, so it is not used
for individuals growth. Household growth uses the main-residence count
`DWELLINGS_OCS_DW_MAIN` from the housing selectors above.

## Metadata dimensions

The 2023 file has 25,453 distinct five-dimension combinations. The distinct
values and row counts for `GEO_OBJECT`, `TIME_PERIOD`, `ID_TAB`, `DS`, and
`TAB_MEASURE` are in [census_dossier_complet_dimensions.csv](./census_dossier_complet_dimensions.csv);
each dimension's counts reconcile to the 92,615,762 source rows.

## Department-33 selector check

For the 534 communes common to both releases, 2023 totals compared with the
2021 totals as follows:

| Measure | 2021 | 2023 | Change |
|---|---:|---:|---:|
| Dwellings | 913,405.85 | 944,356.43 | +3.39% |
| Main residences | 775,300.55 | 800,830.41 | +3.29% |
| Second homes and occasional dwellings | 81,657.32 | 86,844.69 | +6.35% |
| Vacant dwellings | 56,447.98 | 56,681.32 | +0.41% |

Three measures are within 3.4%; second homes are +6.35%, above a 5% check
threshold, and should be interpreted as a notable change rather than described
as within a few percent. The comparison uses the common-commune set; 2021 has
one additional department-33 commune row.
