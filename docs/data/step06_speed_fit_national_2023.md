# National free-flow speed fit: 2023

Section 8.1: separate fits by network vintage; measurements from the
configured radar files, with tile-held-out validation.

## Consistent training segments by group and context

| Group | Context | Segments |
|---|---|---:|
| A | rural | 11375 |
| A | urban | 7362 |
| B50 | rural | 2619 |
| B50 | urban | 2298 |
| B70+ | rural | 249800 |
| B70+ | urban | 109843 |
| C | rural | 27979 |
| C | urban | 40507 |

## Owned and matched observations

| Department | Owned | Matched | Unmatched |
|---|---:|---:|---:|
| 01 | <50 | <50 | <50 |
| 02 | 300683 | 262953 | 37730 |
| 03 | 212 | 95 | 117 |
| 04 | <50 | 0 | <50 |
| 06 | <50 | 0 | <50 |
| 08 | 180547 | 165528 | 15019 |
| 09 | <50 | 0 | <50 |
| 10 | 405568 | 362745 | 42823 |
| 11 | <50 | <50 | <50 |
| 13 | <50 | 0 | <50 |
| 14 | 586896 | 517247 | 69649 |
| 15 | <50 | <50 | <50 |
| 16 | 249186 | 220000 | 29186 |
| 17 | 449026 | 408807 | 40219 |
| 18 | 340866 | 308596 | 32270 |
| 19 | 195585 | 160206 | 35379 |
| 21 | 251625 | 225786 | 25839 |
| 22 | 477724 | 423073 | 54651 |
| 23 | 49690 | 42356 | 7334 |
| 24 | 357928 | 303239 | 54689 |
| 25 | 285837 | 242327 | 43510 |
| 26 | <50 | 0 | <50 |
| 27 | 750331 | 668390 | 81941 |
| 28 | 399415 | 360967 | 38448 |
| 29 | 602455 | 551686 | 50769 |
| 31 | <50 | 0 | <50 |
| 32 | <50 | <50 | <50 |
| 33 | 618466 | 532475 | 85991 |
| 34 | <50 | 0 | <50 |
| 35 | 726690 | 654021 | 72669 |
| 36 | 337467 | 306090 | 31377 |
| 37 | 340813 | 309181 | 31632 |
| 39 | 237117 | 193789 | 43328 |
| 40 | 320640 | 281238 | 39402 |
| 41 | 330443 | 290481 | 39962 |
| 42 | <50 | 0 | <50 |
| 43 | <50 | <50 | <50 |
| 44 | 536020 | 502957 | 33063 |
| 45 | 272373 | 243339 | 29034 |
| 46 | 62 | <50 | 58 |
| 47 | 353354 | 315362 | 37992 |
| 48 | <50 | 0 | <50 |
| 49 | 513403 | 471769 | 41634 |
| 50 | 868750 | 745603 | 123147 |
| 51 | 318605 | 286966 | 31639 |
| 52 | 181034 | 157996 | 23038 |
| 53 | 474304 | 425174 | 49130 |
| 54 | 351711 | 315901 | 35810 |
| 55 | 238875 | 216818 | 22057 |
| 56 | 597811 | 545885 | 51926 |
| 57 | 351563 | 298377 | 53186 |
| 58 | 154667 | 130602 | 24065 |
| 59 | 815450 | 733863 | 81587 |
| 60 | 458003 | 402225 | 55778 |
| 61 | 490630 | 433399 | 57231 |
| 62 | 569429 | 496813 | 72616 |
| 63 | <50 | 0 | <50 |
| 64 | 446796 | 402244 | 44552 |
| 65 | <50 | <50 | <50 |
| 66 | <50 | <50 | <50 |
| 67 | 473391 | 410433 | 62958 |
| 68 | 227519 | 194974 | 32545 |
| 69 | <50 | <50 | <50 |
| 70 | 186118 | 173883 | 12235 |
| 71 | 315412 | 283380 | 32032 |
| 72 | 428894 | 372817 | 56077 |
| 73 | <50 | <50 | <50 |
| 76 | 833570 | 754173 | 79397 |
| 77 | <50 | 0 | <50 |
| 78 | <50 | <50 | <50 |
| 79 | 606335 | 545224 | 61111 |
| 80 | 390420 | 350790 | 39630 |
| 82 | <50 | <50 | <50 |
| 84 | <50 | <50 | <50 |
| 85 | 474238 | 446988 | 27250 |
| 86 | 242470 | 216732 | 25738 |
| 87 | 266486 | 236906 | 29580 |
| 88 | 332915 | 291753 | 41162 |
| 89 | 337658 | 295950 | 41708 |
| 90 | 86898 | 76257 | 10641 |
| 91 | <50 | 0 | <50 |
| 92 | 862 | 842 | <50 |
| 95 | 8197 | 8132 | 65 |

Duplicate source/point identifiers are rejected before fitting.

## National and Gironde fits

### A

- National: fitted; 18737 segments; recorded-limit CV 9.05%; model-limit CV 9.96%.
  Intercept 0.03123; terms: none.
- Gironde: fitted; 647 segments; recorded-limit CV 5.54%; model-limit CV 5.47%.
  Intercept 0.00028; terms: none.
- National out-of-fold on Gironde: recorded-limit 6.85% (647 segments); model-limit 6.85% (647 segments).

### B50

- National: fitted; 4917 segments; recorded-limit CV 9.49%; model-limit CV 13.19%.
  Intercept 0.02076; terms: activity_density_400m_log: -0.04752.
- Gironde: fitted; 394 segments; recorded-limit CV 8.38%; model-limit CV 12.84%.
  Intercept 0.06196; terms: activity_density_400m_log: -0.07372, intersection_spacing_log: 0.03436.
- National out-of-fold on Gironde: recorded-limit 12.02% (394 segments); model-limit 16.08% (4826 segments).

### B70+

- National: fitted; 359643 segments; recorded-limit CV 9.39%; model-limit CV 11.03%.
  Intercept -0.13304; terms: intersection_density_400m: -0.09406, context=urban: -0.20938.
- Gironde: fitted; 11418 segments; recorded-limit CV 9.00%; model-limit CV 9.62%.
  Intercept -0.18690; terms: intersection_density_400m: -0.17072, activity_density_4km_log: -0.02748.
- National out-of-fold on Gironde: recorded-limit 9.56% (11418 segments); model-limit 8.74% (6986 segments).

### C

- National: diagnostic_only; 68486 segments; recorded-limit CV —; model-limit CV —.
- Gironde: diagnostic_only; 3019 segments; recorded-limit CV —; model-limit CV —.
