# Base permanente des équipements (BPE)

Services share a selected-input Parquet between areas under
`data/interim/landgrid/shared`; its identity includes the actual vintage-specific
`TYPEQU` set as well as source/configuration fingerprints, and an interprocess
lock serializes its creation. Each area still performs its own placement and
aggregation. The selected Parquet is read lazily; each area materializes only
its core BPE records and records with source coordinates or commune locations
in its halo before placement. Coordinate bounds use plain comparisons;
core and halo-commune records and non-2154 coordinates are retained as
exceptions for relocation and reconciliation. Point membership uses one
DuckDB spatial join over tiled halo and core polygons.

On the completed d33 2021 inputs, placement took 9.32 s with two DuckDB
threads and a 2 GB memory limit (setup excluded). Its point and both
aggregated-cell tables matched the completed outputs exactly, ignoring row
order. This is one measurement, not a national runtime estimate.

- **Source:** INSEE, [BPE 2025](https://www.insee.fr/fr/statistiques/8217525) and its
  [variable dictionary](https://www.insee.fr/fr/metadonnees/source/fichier/BPE25_anonymisee_varmod.csv);
  open data, subject to INSEE's terms.
- **Vintages:** BPE 2021 and 2025, referenced to 1 January of their respective
  years. The specification uses BPE 2025 for the model's 2023 state; it is a
  two-year-later source snapshot, not an observation dated 2023.
- **Local path:** `data/raw/bpe/INSEE_bpe21-ensemble-xy-csv/`,
  `data/raw/bpe/nomenclature/` and `data/raw/bpe/2025/`.
- **Files:** 2021 equipment CSV (275,700,723 bytes; 2,399,536 rows), 2021
  `Varmod` CSV (10,282,135 bytes), 2021 hierarchical equipment-list PDF
  (184,350 bytes); 2025 Parquet (171,840,369 bytes; 2,921,770 rows),
  `BPE25_anonymisee_varmod.csv` (54,616 bytes) and `TYPEQU_2025.csv`
  (120,919 bytes).
- **CRS:** 2021 `LAMBERT_X`, `LAMBERT_Y` are metres in Lambert-93
  (EPSG:2154) in metropolitan France. BPE 2021 has no per-row EPSG field.
  BPE 2025 has Lambert coordinates and a per-row `EPSG`; all Gironde rows use
  EPSG:2154. It also supplies longitude/latitude in decimal degrees.
- **Keys and joins:** `TYPEQU` is the equipment type; `DEPCOM` is the
  department+commune code and `DEP` is the department. Join `DEPCOM` to
  commune-contour `code`, not to a cell id. `AN` gives the BPE vintage.

The INSEE online database describes BPE counts as at 1 January. That agrees
with `AN` in both files. The specification's 2025-for-2023 choice must
therefore be treated as an explicit proxy.

## Files and schema

The main files contain one row per equipment. DuckDB infers 24 columns in
2021 (21 `VARCHAR`, `AN` `BIGINT`, and two `DOUBLE`) and 95 in 2025 (80
`VARCHAR` and 15 `DOUBLE`). BPE has no universal unit for every equipment
attribute: classification/address fields are codes or text; capacity and
equipment counts retain the source's variable-specific units. The source
`Varmod` files define each variable and its modalities. Exact 20-row samples,
including examples for every column, are in `bpe/sample_2021.csv` and
`bpe/sample_2025.csv`; `bpe/schema_columns.csv` carries every column's
DuckDB type, source definition, unit interpretation and sample value.

### BPE 2021

| Columns | DuckDB type | Unit | Meaning / example |
|---|---|---|---|
| `AN` | `BIGINT` | year | Database vintage; `2021`. |
| `DEP`, `DEPCOM`, `REG`, `EPCI`, `DCIRIS` | `VARCHAR` | code | Department, commune, region, EPCI and IRIS of the equipment; e.g. `DEPCOM=95607`. Keep codes as strings to preserve leading zeroes. |
| `DOM`, `SDOM`, `TYPEQU` | `VARCHAR` | code | Equipment domain, subdomain and type; e.g. `D`, `D4`, `D401`. Type labels are in `Varmod` and the equipment-list PDF. |
| `LAMBERT_X`, `LAMBERT_Y` | `DOUBLE` | metres | Equipment coordinates; e.g. `643379.5`, `6880776`. |
| `QUALITE_XY` | `VARCHAR` | category | Coordinate-attribution quality: `Bonne`, `Acceptable`, `Mauvaise`, `Non géolocalisé`. |
| `QUALI_IRIS`, `QUALI_QP`, `QUALI_QVA`, `QUALI_ZFU`, `QUALI_ZUS` | `VARCHAR` | category | Quality of the associated IRIS, priority-neighbourhood, active-watch-neighbourhood, ZFU and ZUS assignments; e.g. `2`, `X`. |
| `QP`, `QVA`, `ZFU`, `ZUS` | `VARCHAR` | code | Priority neighbourhood, active-watch neighbourhood, urban enterprise zone and sensitive urban zone codes; e.g. `HZ`, `CSZ`. |
| `AAV2020`, `BV2012`, `UU2020` | `VARCHAR` | code | Attraction-area, living-area and urban-unit zoning codes; e.g. `001`, `75056`, `00851`. |

### BPE 2025

| Columns | DuckDB type | Unit | Meaning / example |
|---|---|---|---|
| `AN`, `APET`, `NOMRS`, `CNOMRS`, `NUMVOIE`, `INDREP`, `TYPVOIE`, `LIBVOIE`, `CADR`, `CODPOS`, `DEPCOM`, `DEP`, `REG`, `LIBCOM`, `DOM`, `SDOM`, `TYPEQU`, `SIRET`, `STATUT_DIFFUSION` | `VARCHAR` | year, code or text | Vintage; activity and equipment type; establishment/name and postal-address fields; commune/geography codes; SIRET and diffusion status. Examples: `AN=2025`, `TYPEQU=A104`, `DEPCOM=97101`. |
| `CANTINE`, `INTERNAT`, `RPI`, `EP`, `CL_PGE`, `SECT`, `SECTEUR`, `ACCES_AIRE_PRATIQUE`, `ACCES_LIBRE`, `ACCES_SANITAIRE`, `ACCES_VESTIAIRE`, `CAPACITE_D_ACCUEIL`, `PRES_DOUCHE`, `PRES_SANITAIRE`, `SAISONNIER`, `COUVERT`, `ECLAIRE`, `CATEGORIE`, `MULTIPLEXE`, `STRUCTURE_EXERCICE`, `SPECIALITE`, `ACCUEIL`, `ITINERANCE`, `MODE_GESTION`, `SSTYPHEB`, `TYPE`, `TYPERESTO`, `IMPLANTATION_STATION`, `GPL` | `VARCHAR` | category / code | Equipment-specific attributes: presence, access, service, category, management and facility-type modalities. `_Z` means not applicable in the applicable dictionaries; examples are in the sample. |
| `CAPACITE`, `NBEQUIDENT`, `NBSALLES`, `NBLIEUX`, `NB_PDC`, `NB_PDC_PA`, `NB_PDC_ACCELEREE`, `NB_PDC_LENTE`, `NB_PDC_RAPIDE`, `NB_PDC_ULTRARAPIDE`, `NB_JOURS_OUVERT` | `DOUBLE` | source-specific | Capacity and equipment counts (including charging points and opening days); units differ by field and equipment type. |
| `INDIC_CAPA`, `INDIC_NBEQUIDENT`, `INDIC_NBSALLES`, `INDIC_NBLIEUX`, `INDIC_NB_PDC`, `INDIC_NB_PDC_PA`, `INDIC_NB_PDC_ACCELEREE`, `INDIC_NB_PDC_LENTE`, `INDIC_NB_PDC_RAPIDE`, `INDIC_NB_PDC_ULTRARAPIDE`, `INDIC_NB_JOURS_OUVERT` | `VARCHAR` | category | Whether the corresponding numeric value is applicable/available; e.g. `0`. Interpret with the corresponding value and the `Varmod` dictionary. |
| `LAMBERT_X`, `LAMBERT_Y` | `DOUBLE` | metres | Projected coordinates; Gironde uses EPSG:2154. |
| `LONGITUDE`, `LATITUDE` | `DOUBLE` | decimal degrees | GPS longitude and latitude; e.g. `-61.50315`, `16.26876`. |
| `QUALITE_XY`, `EPSG`, `QUALITE_GEOLOC`, `TR_DIST_PRECISION` | `VARCHAR` | category / EPSG code | Coordinate quality, coordinate reference system, address-geocoding precision and maximum positioning-error class; e.g. `B`, `2154`, `11`, `< 100`. |
| `DCIRIS`, `QUALI_IRIS`, `IRISEE`, `QP2024`, `QUALI_QP2024`, `QP2015`, `QUALI_QP2015`, `QVA`, `QUALI_QVA`, `ZUS`, `QUALI_ZUS` | `VARCHAR` | code / category | IRIS and neighbourhood assignments and their geocoding-quality indicators. |
| `EPCI`, `UU2020`, `BV2022`, `AAV2020`, `DENS3`, `DENS7` | `VARCHAR` | code / category | EPCI, urban-unit, living-area, attraction-area and commune-density classifications. |

For the annual files, the source dictionary—not a guessed cast—defines
special values and field meanings. The `TYPEQU_2025.csv` file specifically
provides `TYPEQU`, `LIB`, `DESCRIPTION`, `SDOM` and `ANNEE`; its labels are
used below.

## Coordinate checks

Run `python -m docs.data.bpe_check --pilot-only` for the quality-modality,
count, sample, schema and coordinate-sharing files, and
`python -m docs.data.bpe_check --commune-only` for the point-in-commune check.
The pilot check completed within the project run-time limit. The nationwide
point-in-commune check completed previously, but a subsequent refresh exceeded
the two-minute limit; rerun that mode locally if its output needs refreshing.
The pilot area is the union of Gironde commune
contours, buffered by `config/pilot.yaml`'s 50 km in EPSG:3035. `halo_50km`
includes Gironde; it counts only records with coordinates. The Gironde column
uses the source `DEP`/`DEPCOM` attribution and can therefore include records
without coordinates. National quality totals include all BPE territories;
the point-in-commune CRS check is metropolitan France, where EPSG:2154 is
shared by the input coordinates and the corresponding commune polygons.

| Vintage / scope | Equipment | Without coordinates | Share |
|---|---:|---:|---:|
| 2021, all BPE, national | 2,399,536 | 4,870 (`Non géolocalisé`) | 0.20% |
| 2021, all BPE, Gironde | 63,519 | 0 | 0.00% |
| 2021, section 7.3 types, national | 520,184 | 809 | 0.16% |
| 2021, section 7.3 types, Gironde | 13,137 | 0 | 0.00% |
| 2025, all BPE, national | 2,921,770 | 123,603 | 4.23% |
| 2025, all BPE, Gironde | 80,111 | 3,631 | 4.53% |
| 2025, section 7.3 types, national | 554,584 | 8,568 | 1.55% |
| 2025, section 7.3 types, Gironde | 14,523 | 259 | 1.78% |

In 2021, `QUALITE_XY` counts nationally are 2,124,536 `Bonne`, 103,798
`Acceptable`, 166,332 `Mauvaise` and 4,870 `Non géolocalisé`. Gironde has
58,163 `Bonne`, 1,985 `Acceptable` and 3,371 `Mauvaise`, with no unlocated
equipment. In 2025, the national `QUALITE_XY` counts are 2,314,594 `B`
(`Bonne`), 90,450 `A` (`Acceptable`), 179,344 `M` (`Mauvaise`), 326,830
`_U` (indeterminate) and 10,552 `_Z` (not applicable). Missing coordinates
are all 113,051 `_U` rows without coordinates plus all 10,552 `_Z` rows.
Gironde has 66,931 `B`, 1,642 `A`, 4,334 `M`, 7,042 `_U` and 162 `_Z`;
3,469 `_U` and all 162 `_Z` rows lack coordinates.

For 2025, `QUALITE_GEOLOC` modalities are `11` (certain street, number
found), `12` (certain street, position randomized within street), `21`
(probable street, number found), `22` (probable street, position randomized
within street), `33` (unknown street, randomized within commune), `_U`
(indeterminate) and `_Z` (not applicable). `TR_DIST_PRECISION` is `< 100`,
`[100 - 500[`, `>= 500`, `_U` or `_Z`; the complete national and Gironde
counts by modality are in `bpe/coordinate_quality.csv`.

| Vintage | Scope | Coordinates checked | Outside stated commune | Share |
|---|---|---:|---:|---:|
| 2021 | Metropolitan France | 2,326,287 | 2,731 | 0.117% |
| 2021 | Gironde | 63,519 | 88 | 0.139% |
| 2025 | Metropolitan France | 2,715,649 | 3,741 | 0.138% |
| 2025 | Gironde | 76,480 | 115 | 0.150% |

All eligible equipment commune codes matched a polygon in the applicable
boundary set (2021 contours for BPE 2021; project 2026 contours for BPE 2025).
The 2025 `DEPCOM` codes therefore all match the project's 2026 commune codes;
this is a code-presence check, not a reconstruction of 2025 commune geometry.
The small outside shares are a spatial plausibility check, not an estimate of
coordinate error: points near commune boundaries can fall outside their
stated commune. The 2025 `EPSG` values are 2154 (2,829,155 rows), 2972 (8,697),
2975 (36,821), 4471 (7,081) and 5490 (40,016); do not treat all national
coordinates as EPSG:2154.

**Specification caveat (section 7.3):** the claim that location errors are
below 100 m is not true for every selected equipment. Among the selected 2025
types, `TR_DIST_PRECISION` is `>= 500` for 20,207 records nationally and 498
in Gironde; 25,729 nationally and 445 in Gironde are in `[100 - 500[`.
For 2021 the file has only the qualitative `QUALITE_XY` field; 34,402
selected equipment nationally and 602 in Gironde are `Mauvaise`, so a
sub-100 m assertion cannot be checked from that vintage's schema. Revisit
section 7.3's blanket quality statement before using it as a filter or
acceptance threshold.

## Section 7.3 codes and labels

All 36 selected codes in each vintage are present in its published
nomenclature. The 2021 labels come from `Varmod_bpe21_ensemble_xy.csv`; the
2025 labels come from `TYPEQU_2025.csv`. Labels below are source labels.

| Group | BPE 2021 codes and labels | BPE 2025 codes and labels |
|---|---|---|
| Primary school | `C101` ÉCOLE MATERNELLE; `C102` ÉCOLE MATERNELLE DE REGROUPEMENT PÉDAGOGIQUE INTERCOMMUNAL (RPI) DISPERSÉ; `C104` ÉCOLE ÉLÉMENTAIRE; `C105` ÉCOLE ÉLÉMENTAIRE DE REGROUPEMENT PÉDAGOGIQUE INTERCOMMUNAL (RPI) DISPERSÉ | `C107` ÉCOLE MATERNELLE; `C108` ÉCOLE PRIMAIRE; `C109` ÉCOLE ÉLÉMENTAIRE |
| Lower secondary | `C201` COLLÈGE | `C201` COLLÈGE |
| Upper secondary | `C301` LYCÉE D’ENSEIGNEMENT GÉNÉRAL ET/OU TECHNOLOGIQUE; `C302` LYCÉE D’ENSEIGNEMENT PROFESSIONNEL; `C303` LYCÉE D’ENSEIGNEMENT TECHNIQUE ET/OU PROFESSIONNEL AGRICOLE | `C301` LYCÉE D’ENSEIGNEMENT GÉNÉRAL ET/OU TECHNOLOGIQUE; `C302` LYCÉE D’ENSEIGNEMENT PROFESSIONNEL; `C303` LYCÉE D’ENSEIGNEMENT TECHNIQUE ET/OU PROFESSIONNEL AGRICOLE |
| University | `C501` UFR; `C502` INSTITUT UNIVERSITAIRE; `C503` ÉCOLE D’INGÉNIEURS; `C504` ENSEIGNEMENT GÉNÉRAL SUPÉRIEUR PRIVÉ; `C505` ÉCOLE D’ENSEIGNEMENT SUPÉRIEUR AGRICOLE; `C509` AUTRE ENSEIGNEMENT SUPÉRIEUR | `C501` UFR; `C502` INSTITUT UNIVERSITAIRE; `C503` ÉCOLE D’INGÉNIEURS; `C504` ENSEIGNEMENT GÉNÉRAL SUPÉRIEUR PRIVÉ; `C505` ÉCOLE D’ENSEIGNEMENT SUPÉRIEUR AGRICOLE; `C509` AUTRE ENSEIGNEMENT SUPÉRIEUR |
| Childcare | `D502` ÉTABLISSEMENT D’ACCUEIL DU JEUNE ENFANT (EAJE) | `D502` ÉTABLISSEMENT D’ACCUEIL DU JEUNE ENFANT; `D509` MICRO-CRECHE |
| Large food stores | `B101` HYPERMARCHÉ; `B102` SUPERMARCHÉ | `B104` HYPERMARCHÉ ET GRAND MAGASIN; `B105` SUPERMARCHÉ ET MAGASIN MULTI-COMMERCE |
| Convenience stores | `B201` SUPÉRETTE | `B201` SUPÉRETTE |
| Employment and public-service desks | `A122` RÉSEAU DE PROXIMITÉ PÔLE EMPLOI; `A128` IMPLANTATIONS FRANCE SERVICES (IFS) | `A122` RÉSEAU DE PROXIMITÉ FRANCE TRAVAIL; `A128` FRANCE SERVICES |
| Town hall | `A129` MAIRIE | `A129` MAIRIE |
| Bank | `A203` BANQUE, CAISSE D’ÉPARGNE | `A203` BANQUE, CAISSE D’ÉPARGNE |
| Post office | `A206` BUREAU DE POSTE; `A208` AGENCE POSTALE | `A206` BUREAU DE POSTE; `A208` AGENCE POSTALE |
| Hospital | `D101` ÉTABLISSEMENT SANTÉ COURT SÉJOUR; `D102` ÉTABLISSEMENT SANTÉ MOYEN SÉJOUR; `D103` ÉTABLISSEMENT SANTÉ LONG SÉJOUR; `D106` URGENCES | `D101` ÉTABLISSEMENT DE SOINS DE COURTE DURÉE; `D102` ÉTABLISSEMENT DE SOINS DE SUITE ET DE RÉADAPTATION; `D103` ÉTABLISSEMENT DE SOINS DE LONGUE DURÉE; `D106` URGENCES |
| General practitioner | `D201` MÉDECIN GÉNÉRALISTE | `D265` MÉDECIN GÉNÉRALISTE |
| Ophthalmologist | `D208` SPÉCIALISTE EN OPHTALMOLOGIE | `D270` SPÉCIALISTE EN OPHTALMOLOGIE |
| Dentist | `D221` CHIRURGIEN DENTISTE | `D277` CHIRURGIEN DENTISTE |
| Sports | `F101` BASSIN DE NATATION; `F103` TENNIS; `F107` ATHLÉTISME; `F109` PARCOURS SPORTIF/SANTÉ | `F101` BASSIN DE NATATION; `F103` TENNIS; `F107` ATHLÉTISME; `F109` PARCOURS SPORTIF/SANTÉ |
| Restaurants | `A504` RESTAURANT- RESTAURATION RAPIDE | `A504` RESTAURANT- RESTAURATION RAPIDE |

The 2021 `Varmod` has no cross-vintage mapping columns. The 2025 `Varmod`
contains `NOMENCLATURE` and `COMMENTAIRES` metadata but no 2021 code
correspondence for these types, and `TYPEQU_2025.csv` is the 2025 code/label
list, not a crosswalk. No INSEE-published one-to-one code correspondence was
found in these files. In particular, 2021 has no `D509`: its `D502` is the
EAJE category; the 2025 list retains `D502` and adds separately labelled
`D509 MICRO-CRECHE`. The section 7.3 grouping is therefore a conceptual
back-test mapping, not a published code crosswalk.

## Gironde and 50 km pilot-halo counts

Counts are equipment records, not restricted data; no `<50` suppression
applies. `halo_50km` includes Gironde and nearby communes beyond the
department border. Counts use coordinate geometry in the halo; unlocated
records are excluded there. Gironde counts use the source department code.
Ratios are 2025 / 2021.

| Group | Gironde 2021 | Gironde 2025 | Ratio | Halo 2021 | Halo 2025 | Ratio |
|---|---:|---:|---:|---:|---:|---:|
| Primary school | 1,001 | 1,003 | 1.002 | 2,040 | 2,007 | 0.984 |
| Lower secondary | 144 | 161 | 1.118 | 275 | 302 | 1.098 |
| Upper secondary | 113 | 113 | 1.000 | 203 | 202 | 0.995 |
| University | 62 | 67 | 1.081 | 70 | 76 | 1.086 |
| Childcare | 330 | 519 | 1.573 | 477 | 691 | 1.449 |
| Large food stores | 326 | 394 | 1.209 | 587 | 677 | 1.153 |
| Convenience stores | 101 | 104 | 1.030 | 197 | 210 | 1.066 |
| Employment and public-service desks | 50 | 67 | 1.340 | 107 | 163 | 1.523 |
| Town hall | 535 | 534 | 0.998 | 1,622 | 1,617 | 0.997 |
| Bank | 569 | 619 | 1.088 | 890 | 1,066 | 1.198 |
| Post office | 310 | 293 | 0.945 | 748 | 727 | 0.972 |
| Hospital | 87 | 91 | 1.046 | 181 | 187 | 1.033 |
| General practitioner | 1,987 | 2,232 | 1.123 | 2,894 | 3,128 | 1.081 |
| Ophthalmologist | 176 | 209 | 1.188 | 246 | 286 | 1.163 |
| Dentist | 1,158 | 1,221 | 1.054 | 1,717 | 1,786 | 1.040 |
| Sports | 538 | 621 | 1.154 | 1,311 | 1,400 | 1.068 |
| Restaurants | 5,650 | 6,275 | 1.111 | 9,048 | 9,660 | 1.068 |

The code-level counts (all 36 codes per vintage and both areas) are in
`bpe/counts_by_code.csv`. The large-food-store increase is partly explained
by the broader 2025 `B104`/`B105` definitions. Childcare adds 180 Gironde
`D509` micro-crèches in 2025; the 2021 nomenclature had no separate `D509`.
The 2025 GP code is `D265` rather than `D201`, but no crosswalk establishes
how much of its 12.3% Gironde increase is recoding versus openings/closures.
`F107 ATHLÉTISME` is the same code in both lists yet grows from 74 to 171 in
Gironde; the nomenclature does not explain that change. These counts alone do
not distinguish real openings/closures from coverage updates.

Restaurants (`A504`) rise from 5,650 to 6,275 in Gironde (ratio 1.111) and
from 9,048 to 9,660 in the halo (1.068). Convenience stores (`B201`) rise
from 101 to 104 (1.030) and 197 to 210 (1.066). Their published labels are
unchanged, with no evidence in the checked nomenclatures of a scope change.

## Equipment sharing exact coordinates

For each group and area, the percentage is the number of geolocated equipment
rows whose exact `LAMBERT_X`, `LAMBERT_Y` pair is shared by at least one other
row in that same group, divided by geolocated rows. This is a point-level
duplicate measure; shared points necessarily fall in the same grid cell.
Numerators and denominators for both areas/vintages are in
`bpe/coordinate_sharing.csv`.

| Group | Gironde 2021 | Gironde 2025 | Halo 2021 | Halo 2025 |
|---|---:|---:|---:|---:|
| Primary school | 0.0% | 4.9% | 0.3% | 4.2% |
| Lower secondary | 0.0% | 0.0% | 0.0% | 0.0% |
| Upper secondary | 0.0% | 14.2% | 0.0% | 11.9% |
| University | 0.0% | 52.2% | 0.0% | 48.7% |
| Childcare | 14.8% | 7.1% | 12.8% | 6.8% |
| Large food stores | 7.7% | 5.9% | 7.0% | 5.5% |
| Convenience stores | 11.9% | 14.6% | 13.2% | 10.5% |
| Employment and public-service desks | 4.0% | 3.0% | 3.7% | 2.5% |
| Town hall | 0.0% | 0.0% | 0.0% | 0.0% |
| Bank | 5.6% | 19.1% | 8.8% | 22.5% |
| Post office | 0.0% | 0.0% | 0.0% | 0.0% |
| Hospital | 67.8% | 62.6% | 61.3% | 58.8% |
| General practitioner | 70.2% | 76.0% | 68.0% | 74.1% |
| Ophthalmologist | 67.6% | 74.6% | 61.4% | 69.6% |
| Dentist | 74.2% | 78.0% | 70.5% | 74.9% |
| Sports | 0.0% | 0.3% | 0.6% | 0.7% |
| Restaurants | 21.4% | 23.2% | 19.4% | 20.9% |
