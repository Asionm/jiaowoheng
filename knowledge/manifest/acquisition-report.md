# Health knowledge base — acquisition report (2026-11)

Generated: 2026-11-17T15:36:44Z (UTC) by the raw-acquisition pass.
Everything below is derived from the actual HTTP responses stored under `knowledge/raw/2026-11/` and the text derived from them under `knowledge/extracted/2026-11/`.
No URL listed here was written without a successful fetch, except the failed-attempt URLs, which are marked with the exact error observed.

## Totals

- manifest entries: 243  |  `status: ok`: 239  |  failed: 4
- raw files on disk: 239  |  extracted files: 239
- total raw bytes (ok entries): 26,192,695 (25.0 MiB)
- languages: en=232, zh=7
- every raw file was re-hashed from disk and matched the `sha256` recorded in the manifest

## Publisher reachability

| publisher | ok / attempted | notes |
|---|---|---|
| Chinese Nutrition Society / Dietary Guidelines for Chinese Residents (中国营养学会) (`cnsoc`) | 7 / 8 | see counts below |
| Dietary Guidelines for Americans (USDA/HHS) (`dga`) | 19 / 20 | see counts below |
| MedlinePlus / U.S. National Library of Medicine (`medlineplus`) | 90 / 90 | see counts below |
| National Heart, Lung, and Blood Institute (NHLBI) (`nhlbi`) | 2 / 2 | see counts below |
| National Institute on Aging (NIA) (`nia`) | 2 / 2 | see counts below |
| National Institute of Diabetes and Digestive and Kidney Diseases (NIDDK) (`niddk`) | 1 / 1 | see counts below |
| National Institute of Mental Health (NIMH) (`nimh`) | 19 / 19 | see counts below |
| National Institute of Neurological Disorders and Stroke (NINDS) (`ninds`) | 2 / 2 | see counts below |
| Open Food Facts (`off`) | 12 / 12 | see counts below |
| PubMed via NCBI E-utilities (`pubmed`) | 20 / 20 | see counts below |
| World Health Organization (`who`) | 65 / 67 | see counts below |

### Reachable (used in this pass)

- **WHO** — `who.int` fact sheets, health-topics hub, publications pages. All fine, no challenge pages.
- **MedlinePlus / NLM** — `medlineplus.gov` topic pages and `all_healthtopics.html` hub. Slow but reliable.
- **NIMH** — `nimh.nih.gov` health topics hub and all topic pages.
- **ODPHP / HHS** — `odphp.health.gov` (Physical Activity Guidelines pages).
- **Dietary Guidelines** — `dietaryguidelines.gov` (previous-editions pages) and `realfood.gov` + `cdn.realfood.gov` PDFs. Note: dietaryguidelines.gov now points at the 2025–2030 edition hosted on realfood.gov; deep `2020-2025/...` chapter paths return 404.
- **Other NIH institutes** — `nhlbi.nih.gov`, `ninds.nih.gov`, `nia.nih.gov`, `niddk.nih.gov` hubs reachable.
- **NCBI E-utilities** — `eutils.ncbi.nlm.nih.gov` esearch/esummary/efetch all fine.
- **Open Food Facts** — `world.openfoodfacts.org/api/v2/search` works; `/country/china.json` returned 503 repeatedly.
- **中国营养学会** — `www.cnsoc.org` and `dg.cnsoc.org` (中国居民膳食指南 site) reachable over plain HTTP/HTTPS.
- **FAO** — `fao.org` food-safety hub reachable (used for the food-safety cluster).

### Unusable in this pass (exact observed result)

- `https://www.nhc.gov.cn/` → **HTTP 412** on every attempt (JS/challenge gate). Chinese national health-commission guideline pages are therefore not in the corpus.
- `https://www.cdc.gov/...` → **HTTP 403** (bot block), so no CDC physical-activity / sleep pages.
- `https://en.wikipedia.org/...` and `wikidata.org` → **connection timeout**; nothing fetched.
- `https://thelancet.com` → **HTTP 403**; `publons`/`hpo.jax.org`/`cnsociety.cn` → 403 / DNS failure.
- `https://newsinhealth.nih.gov/2023/04/better-sleep` → **HTTP 403**.
- `https://www.nccih.nih.gov/health/topics` → **HTTP 404** (NCCIH topic URLs are not under that path).
- `https://www.unicef.org/mental-health` → **HTTP 404**; `https://www.unicef.org/topics` → **HTTP 403**; `https://www.unicef.org/nutrition` returned 200 but is a landing page whose links did not yield stable child docs.
- `https://world.openfoodfacts.org/country/china.json` → **HTTP 503** on 5 retries with backoff.
- `physicalactivityguidelines.gov` → **TLS EOF error** (`SSLEOFError`), page not usable.
- `https://www.ninds.nih.gov/health-information/public-education/brain-and-nervous-system-disorder-facts/sleep-facts` → **HTTP 404** (guessed URL, so dropped rather than recorded as a document).

## Failed attempts recorded in the manifest (honest, not substituted)

- `cnsoc_dg_20210106095908902_pdf` — `failed:too_large` — http://dg.cnsoc.org/upload/affix/20210106095908902.pdf
- `dga_previous_editions` — `failed:extraction_empty` — https://www.dietaryguidelines.gov/about-dietary-guidelines/previous-editions
- `who_fs_vaccines_and_immunization` — `failed:http_404` — https://www.who.int/news-room/fact-sheets/detail/immunization-vaccines
- `who_pub_pa_sedentary_2019` — `failed:http_404` — https://www.who.int/publications/i/item/9789241515913

Two of these are content-size/judgement failures rather than network failures: `who_fs_vaccines_and_immunization` and `dga_previous_editions` fetched but returned a page whose extracted body was empty after stripping navigation, so they are marked failed and their files were not kept; `cnsoc_dg_20210106095908902_pdf` (美国居民膳食指南 2020-2025 中文 PDF) exceeded the 15 MB limit. `who_pub_pa_sedentary_2019` was a guessed publication URL that returned 404 and is kept only as a failed record.

## Counts by publisher

- MedlinePlus / U.S. National Library of Medicine: **90**
- World Health Organization: **65**
- PubMed via NCBI E-utilities: **20**
- National Institute of Mental Health (NIMH): **19**
- Office of Disease Prevention and Health Promotion (ODPHP), HHS: **14**
- Open Food Facts: **12**
- Chinese Nutrition Society / Dietary Guidelines for Chinese Residents (中国营养学会): **7**
- Dietary Guidelines for Americans (USDA/HHS): **5**
- National Heart, Lung, and Blood Institute (NHLBI): **2**
- National Institute of Neurological Disorders and Stroke (NINDS): **2**
- National Institute on Aging (NIA): **2**
- National Institute of Diabetes and Digestive and Kidney Diseases (NIDDK): **1**

## Counts by license class

- `public-domain`: 135
- `reference-only`: 85
- `open-license`: 12
- `restricted`: 7

`public-domain` = US federal works (NLM/NIH/HHS/USDA). `reference-only` = WHO + PubMed abstracts (abstract text stays with the journal; cite, do not republish). `open-license` = Open Food Facts (ODbL). `restricted` = 中国营养学会 / dg.cnsoc.org pages, whose footer says *版权所有 All rights reserved* and which publish no reuse licence: for those seven entries the extracted text is **truncated to the first 2000 characters** and the manifest says so.

## Topic coverage (ok entries per topic tag)

- mental-health: 47
- diet: 39
- physical-activity: 30
- guidelines: 25
- students: 25
- substance-use: 20
- sexual-reproductive: 18
- nutrition: 17
- environment: 17
- sleep: 17
- reference-values: 16
- food-composition: 12
- food-safety: 9
- china: 8
- energy-balance: 7
- alcohol: 7
- injury: 7
- adolescent-health: 7
- vitamin-mineral: 7
- glucose: 6
- air-pollution: 6
- depression: 5
- stress: 5
- sugar: 4
- sodium: 4
- tobacco: 4
- blood-pressure: 4
- crisis: 4
- blood-lipids: 4
- safety: 4
- contraception: 4
- weight: 4
- fat: 3
- anxiety: 3
- cardiometabolic: 3
- iron: 3
- bmi: 2
- help-seeking: 2
- vitamin-d: 2
- sti-prevention: 2
- hpv-vaccine: 2
- water: 2
- protein: 2
- supplements: 2
- caffeine: 2
- insomnia: 2
- vaping: 2
- medication: 2
- ptsd: 2
- eating-disorder: 2
- cbt: 2
- elderly: 2
- cognition: 2
- eye: 2
- burnout: 1
- heat: 1
- sunlight: 1
- gender: 1
- menstruation: 1
- lifecycle: 1
- infection: 1
- dental: 1
- exercise: 1
- fiber: 1
- carbohydrate: 1
- vitamin-minoid: 1
- hydration: 1
- metabolic: 1
- energy: 1
- hba1c: 1
- self-harm: 1
- cannabis: 1
- sti: 1
- menstrual: 1
- vaccine: 1
- hpv: 1
- self-care: 1
- digital-cbt: 1
- portion: 1
- children: 1
- mindfulness: 1
- sedentary: 1
- chronotype: 1
- napping: 1
- fitness: 1
- screen: 1

## Target clusters: what is covered

| cluster | docs |
|---|---|
| 1 Physical activity & exercise | 34 |
| 2 Diet & nutrition | 59 |
| 3 Energy balance & weight | 10 |
| 4 Sleep | 18 |
| 5 Mental health | 47 |
| 6 Physiological reference values | 22 |
| 7 Substance use | 22 |
| 8 Sexual & reproductive health | 18 |
| 9 Food safety & composition | 21 |
| 10 Environment & exposure | 17 |

## Gaps that were NOT covered (blunt)

1. **Chinese official guidelines are thin and licence-restricted.** The 中国居民膳食指南(2022) 八准则 pages and the 平衡膳食宝塔 explainer pages were fetched, but they are `restricted` and truncated to 2000 characters, so the numeric per-100g / recommended-gram tables inside them (e.g. 谷类 200–300 g, 盐 <5 g) are only partially present. The full 2022 guideline PDF was not published on the reachable pages. `nhc.gov.cn` (412) and `chinacdc.cn` (timeouts/reset) would have been the better sources and are unreachable.
2. **No Chinese physical-activity guideline at all.** Nothing equivalent to 中国居民身体活动指南 was reachable; the physical-activity cluster rests on WHO + ODPHP + MedlinePlus English pages.
3. **Sleep-duration guidance for 18–24 year-olds is indirect.** WHO has no sleep fact sheet, CDC is 403, and NINDS sleep-facts 404s. Coverage comes from MedlinePlus sleep pages, NHLBI sleep pages and PubMed records (chronotype, napping, CBT-I, screen light). A primary 'recommended hours for young adults' official page is missing.
4. **Food-composition data is small (11 products + 1 search page).** Only a handful of Chinese-market SKUs came back with nutriments; 6 of 8 targeted product searches (instant noodle, milk tea, soy milk, cola, potato chips, energy drink) returned no nutrition-complete records. This is not enough to back diet/calorie entries for common campus foods — a follow-up pass against the OFF search API with more terms/pages, or USDA FoodData Central (untested here), is needed.
5. **Loneliness / burnout have no dedicated document.** Only proxied by WHO mental-health-at-work and MedlinePlus stress pages.
6. **Digital CBT / self-help evidence is one NIMH page plus one PubMed record** — thin for a feature that will need cited efficacy claims.
7. **Reference-value documents are disease-oriented, not range-oriented.** Blood pressure, lipids, HbA1c and anaemia pages were fetched, but no single authoritative table of 'normal ranges' (resting HR, HR zones, VO2max/MET tables, body temperature) was found on the reachable hosts; MedlinePlus lab-test pages partially cover this and NCCIH/CDC routes failed.
8. **Vaping/e-cigarettes has one MedlinePlus page, one WHO tobacco page and one PubMed record**; cannabis and energy-drink coverage is likewise 1–2 documents each.
9. **Sexual-health cluster is WHO-heavy.** Contraception, STI, HPV and menstrual pages all come from WHO; no Chinese-language equivalent and no CDC STI pages (403) were obtainable.
10. **Everything is 2026-current pages.** Some WHO fact sheets are dated 2026; if the knowledge base needs the 2020–2025 Dietary Guidelines *key recommendations* verbatim (added sugar <10 % energy, SFA <10 %, sodium limits), note that `dietaryguidelines.gov` deep links to that edition 404s, and the English text now served is the **2025–2030** edition (fetched as `dga_pdf_dga2025`). The Chinese translation of the 2020–2025 edition exists on `dg.cnsoc.org` but exceeded the size limit.

## Method notes

- Discovery was hub-driven: listing pages (WHO fact-sheets index / health-topics, MedlinePlus `all_healthtopics.html` + category pages, NIMH topics index, ODPHP nutrition-physical-activity page, dg.cnsoc.org index, cnsoc.org knowledge listing) were parsed for `<a>` targets and child pages were selected by title pattern. Titles that did not appear in a hub (e.g. `computer vision syndrome`, `sugar substitutes`, `sunlight`) were dropped instead of guessed.
- Extraction strips scripts/styles/chrome, collapses whitespace, inserts `[[SECTION:<heading>]]` before every `h1–h6` found in the page, and writes UTF-8 with LF newlines. JSON (Open Food Facts) is rendered record-by-record with the original `.json` still kept.
- Requests: ≤3 concurrent, ≥1.2 s between requests to the same host, browser User-Agent, redirect following, 40 s timeout, up to 3 retries with backoff; non-200, empty bodies, bot/challenge markers and 'page not found' titles are recorded as `failed:<reason>`.

## Next-step suggestions

- Re-run the Open Food Facts pass with `page=` pagination over `countries_tags_en=china` and a longer term list (rice, noodles, tea, soy, eggs, fruit, delivery dishes) to reach ~40 composition records.
- Look for a reachable mirror of the Chinese dietary-guideline numeric tables (e.g. 全民营养周 toolkits on cnsoc.org) and negotiate licence status, since `reference-only` is not currently provable there.
- Add USDA FoodData Central and NIH `newsinhealth` via a proxy — both would close real gaps.
- Sleep-duration, loneliness/burnout and digital-CBT clusters each need at least one more primary source.
