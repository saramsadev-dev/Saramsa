# Saramsa output quality — trial

| Metric | interview_docx | survey_xlsx |
|---|---|---|
| Extraction recall | 1.0 | 1.0 |
| Noise lines analysed | 13 | 0 |
| Aspect purity | 0.324 | 0.472 |
| Aspect coverage | 0.615 | 0.692 |
| Comment aspect F1 | 0.437 | 0.687 |
| Comment sentiment acc. | 0.912 | 0.938 |
| Comment sentiment macro-F1 | 0.852 | 0.848 |
| Aspect sentiment acc. | 0.847 | 0.938 |
| Overall % error (pp) | 5.8 | 9.0 |
| Feature neg% MAE (pp) | 20.2 | 8.6 |
| Work items cover top-3 pains | 0.0 | 0.333 |
| Work items complete % | 100 | 100 |
| Work item near-duplicates | 0 | 0 |
| Failed comments | 0 | 0 |
| Duration (s) | 65.3 | 78.9 |

## Notes per dataset

**interview_docx** — status SUCCESS, units 213/200, system aspects 11 vs reference 13; missed ['Automation & Workflows', 'Data Import & Export', 'Mobile App', 'Permissions & Roles', 'Reporting & Dashboards']; fragmented {'Pipeline & Deals': 2, 'Ease of Use & Admin': 3}; confusions {'neutral->negative': 9, 'neutral->positive': 2, 'positive->neutral': 2, 'negative->neutral': 1}; mixed→{'negative': 7, 'positive': 3, 'neutral': 9}; error 
**survey_xlsx** — status SUCCESS, units 200/200, system aspects 10 vs reference 13; missed ['Accessibility & Captions', 'Downloads & Offline', 'Progress Tracking', 'Search & Discovery']; fragmented {'Community & Forums': 2}; confusions {'neutral->negative': 9, 'neutral->positive': 2}; mixed→{'negative': 12, 'neutral': 11, 'positive': 1}; error 