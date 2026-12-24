# National free-flow speed fit: 2021

Section 8.1: separate fits by network vintage; measurements from the
configured radar files, with tile-held-out validation.

## Consistent training segments by group and context

| Group | Context | Segments |
|---|---|---:|
| A | rural | 11468 |
| A | urban | 6820 |
| B50 | rural | 2605 |
| B50 | urban | 1979 |
| B70+ | rural | 244618 |
| B70+ | urban | 96157 |
| C | rural | 26559 |
| C | urban | 35746 |

## Owned and matched observations

| Department | Owned | Matched | Unmatched |
|---|---:|---:|---:|
| 01 | <50 | <50 | <50 |
| 02 | 300683 | 262924 | 37759 |
| 03 | 212 | 95 | 117 |
| 04 | <50 | 0 | <50 |
| 06 | <50 | 0 | <50 |
| 08 | 180547 | 165458 | 15089 |
| 09 | <50 | 0 | <50 |
| 10 | 405568 | 362453 | 43115 |
| 11 | <50 | <50 | <50 |
| 13 | <50 | 0 | <50 |
| 14 | 586896 | 515674 | 71222 |
| 15 | <50 | <50 | <50 |
| 16 | 249186 | 219829 | 29357 |
| 17 | 449026 | 408698 | 40328 |
| 18 | 340866 | 308409 | 32457 |
| 19 | 195585 | 159977 | 35608 |
| 21 | 251625 | 225730 | 25895 |
| 22 | 477724 | 422619 | 55105 |
| 23 | 49690 | 42282 | 7408 |
| 24 | 357928 | 303033 | 54895 |
| 25 | 285837 | 242422 | 43415 |
| 26 | <50 | 0 | <50 |
| 27 | 750331 | 668115 | 82216 |
| 28 | 399415 | 360642 | 38773 |
| 29 | 602455 | 551286 | 51169 |
| 31 | <50 | 0 | <50 |
| 32 | <50 | <50 | <50 |
| 33 | 618466 | 530270 | 88196 |
| 34 | <50 | 0 | <50 |
| 35 | 726690 | 655520 | 71170 |
| 36 | 337467 | 306022 | 31445 |
| 37 | 340813 | 308957 | 31856 |
| 39 | 237117 | 193508 | 43609 |
| 40 | 320640 | 280959 | 39681 |
| 41 | 330443 | 289616 | 40827 |
| 42 | <50 | 0 | <50 |
| 43 | <50 | <50 | <50 |
| 44 | 536020 | 502739 | 33281 |
| 45 | 272373 | 243233 | 29140 |
| 46 | 62 | <50 | 58 |
| 47 | 353354 | 314755 | 38599 |
| 48 | <50 | 0 | <50 |
| 49 | 513403 | 471545 | 41858 |
| 50 | 868750 | 744732 | 124018 |
| 51 | 318605 | 287028 | 31577 |
| 52 | 181034 | 157901 | 23133 |
| 53 | 474304 | 424874 | 49430 |
| 54 | 351711 | 315764 | 35947 |
| 55 | 238875 | 216667 | 22208 |
| 56 | 597811 | 545606 | 52205 |
| 57 | 351563 | 297909 | 53654 |
| 58 | 154667 | 130588 | 24079 |
| 59 | 815450 | 732922 | 82528 |
| 60 | 458003 | 401850 | 56153 |
| 61 | 490630 | 433071 | 57559 |
| 62 | 569429 | 496366 | 73063 |
| 63 | <50 | 0 | <50 |
| 64 | 446796 | 401892 | 44904 |
| 65 | <50 | <50 | <50 |
| 66 | <50 | <50 | <50 |
| 67 | 473391 | 410066 | 63325 |
| 68 | 227519 | 194596 | 32923 |
| 69 | <50 | <50 | <50 |
| 70 | 186118 | 173861 | 12257 |
| 71 | 315412 | 283358 | 32054 |
| 72 | 428894 | 372442 | 56452 |
| 73 | <50 | <50 | <50 |
| 76 | 833570 | 753767 | 79803 |
| 77 | <50 | 0 | <50 |
| 78 | <50 | <50 | <50 |
| 79 | 606335 | 545073 | 61262 |
| 80 | 390420 | 350349 | 40071 |
| 82 | <50 | <50 | <50 |
| 84 | <50 | <50 | <50 |
| 85 | 474238 | 446302 | 27936 |
| 86 | 242470 | 216720 | 25750 |
| 87 | 266486 | 236862 | 29624 |
| 88 | 332915 | 291613 | 41302 |
| 89 | 337658 | 294537 | 43121 |
| 90 | 86898 | 76240 | 10658 |
| 91 | <50 | 0 | <50 |
| 92 | 862 | 843 | <50 |
| 95 | 8197 | 8128 | 69 |

Duplicate source/point identifiers are rejected before fitting.

## National and Gironde fits

### A

- National: fitted; 18288 segments; recorded-limit CV 9.14%; model-limit CV 9.84%.
  Intercept 0.03696; terms: none.
- Gironde: fitted; 620 segments; recorded-limit CV 5.30%; model-limit CV 5.52%.
  Intercept 0.00490; terms: none.
- National out-of-fold on Gironde: recorded-limit 6.33% (620 segments); model-limit 6.13% (620 segments).

### B50

- National: fitted; 4584 segments; recorded-limit CV 9.65%; model-limit CV 15.23%.
  Intercept 0.01859; terms: none.
- Gironde: fitted; 358 segments; recorded-limit CV 7.58%; model-limit CV 14.42%.
  Intercept 0.07160; terms: activity_density_400m_log: -0.08092, road_class=secondary: 0.00993, road_class=tertiary: -0.12901, road_class=unclassified: -0.11821, intersection_spacing_log: 0.03645.
- National out-of-fold on Gironde: recorded-limit 12.46% (358 segments); model-limit 18.28% (3940 segments).

### B70+

- National: fitted; 340775 segments; recorded-limit CV 9.65%; model-limit CV 11.75%.
  Intercept -0.13813; terms: intersection_density_400m: -0.09754, context=urban: -0.20063.
- Gironde: fitted; 10517 segments; recorded-limit CV 9.17%; model-limit CV 9.56%.
  Intercept -0.18732; terms: intersection_density_400m: -0.16817, activity_density_4km_log: -0.02909.
- National out-of-fold on Gironde: recorded-limit 9.98% (10517 segments); model-limit 9.02% (6935 segments).

### C

- National: diagnostic_only; 62305 segments; recorded-limit CV —; model-limit CV —.
- Gironde: diagnostic_only; 2786 segments; recorded-limit CV —; model-limit CV —.
