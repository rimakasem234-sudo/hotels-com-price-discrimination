# Digital Markets & Price Discrimination Analysis — Hotels.com (Milan)

![Python](https://img.shields.io/badge/Python-3.x-3776AB?logo=python&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-Chromium-2EAD33?logo=playwright&logoColor=white)
![Stata](https://img.shields.io/badge/StataNow-19.5_SE-1A5F7A)
![Dataset](https://img.shields.io/badge/Panel_Data-130_Hotels_%C3%97_6_EU_Markets-0284C7)
![Status](https://img.shields.io/badge/Status-Completed_Dec_2026-10B981)

An empirical digital economics study testing whether **Hotels.com** displays different prices for the **exact same Milan hotels** depending on the visitor's geographic location (VPN IP address). Built with an automated multi-country **Python + Playwright** scraper and analyzed in **StataNow 19.5 SE** using unpaired vs. paired *t*-tests and hotel-clustered OLS regressions.

---

## Architecture & Empirical Summary

![Hotels.com Price Discrimination Pipeline and Findings](docs/hotels-milan-overview.png)

---

## Experimental Design

- **Target Scenario:** 7-night stay (**Mon 25 Jan – Mon 1 Feb 2027**), 2 adults, 1 room, lowest total price available (taxes and fees included).
- **6 EU VPN Locations:**
  - **Western EU (`richer_country = 1`):** Italy, France, Germany
  - **Eastern EU (`richer_country = 0`):** Hungary, Romania, Bulgaria
- **Session Isolation:** Dedicated persistent Chromium profile per country (`--ref` matching exact `ota_id` across all 6 countries) to eliminate cross-country cookie leakage.
- **Controlled Timing Window:** All 6 extractions completed in a single **33-minute session** on **9 December 2026** (`15:59:53` – `16:32:55`), controlling for inter-day dynamic pricing.
- **Currency Standardization (ECB, 9 Dec 2026):** Prices displayed in HUF and RON were converted to EUR using official ECB reference rates stored in the `fx_info` sheet (`368.08 HUF/EUR`, `5.3490 RON/EUR`).
- **Quality Assertions:** Balanced panel of **780 rows** (130 hotels × 6 countries), **0 duplicate `(hotel_id, country_id)` pairs**, **0 missing prices**, and **12 unreviewed properties** (72 rows) yielding **708 rated observations across 118 hotel clusters** for OLS regressions. During scraping, `hotel_id = 14` gained 1 review (`1018 → 1019`) and was standardized to `1019` across all 6 rows.

---

## Key Empirical Results

### 1. Sample Summary & Country Prices (N = 780)

| Country / Region | Group | Obs. | Mean (€) | SD (€) | Median (€) | Gap vs. BG |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **Italy** | Western EU | 130 | 1,180.23 | 1,034.37 | 986.00 | **+€15.30** |
| **France** | Western EU | 130 | 1,167.94 | 1,037.44 | 970.50 | +€3.01 |
| **Germany** | Western EU | 130 | 1,167.69 | 1,037.50 | 970.50 | +€2.76 |
| **Hungary** | Eastern EU | 130 | 1,165.67 | 1,038.15 | 976.67 | +€0.73 |
| **Romania** | Eastern EU | 130 | 1,164.93 | 1,037.65 | 964.50 | €0.00 |
| **Bulgaria** | Eastern EU | 130 | 1,164.93 | 1,037.65 | 964.50 | €0.00 |
| **Western EU Total** | `richer_country = 1` | 390 | 1,171.95 | 1,033.78 | — | +€6.78 vs. East |
| **Eastern EU Total** | `richer_country = 0` | 390 | 1,165.18 | 1,035.15 | — | — |

- Overall price range: **€527.00 – €8,355.49** (mean **€1,168.56**, median **€972.00**).
- Hotel star mix (130 unique hotels): 2★ `21` (16.2%), 3★ `61` (46.9%), 4★ `42` (32.3%), 5★ `6` (4.6%).
- Three ultra-luxury 5-star properties exceed €5,000 (*Armani Hotel Milano*, *Park Hyatt Milano*, *Grand Hotel et de Milan*), tested separately in the outlier robustness check.

### 2. Significance Testing (*t*-Tests)

| Comparison | Test Type | Obs. | Mean Gap | Std. Err. | *t*-stat | *p*-value |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| Western vs. Eastern EU (€) | Unpaired | 780 | +€6.78 | €74.08 | -0.0915* | 0.9271 |
| **Western − Eastern within hotel (€)** | **Paired** | **130** | **+€6.78** | **€1.72** | **3.9322** | **0.0001** |
| 4–5★ vs. 2–3★ (Italy only) | Unpaired | 130 | +€732.44 | €177.26 | -4.1319* | 0.0001 |
| Free Cancellation: Yes vs. No | Unpaired | 780 | +€349.92 | €89.03 | -3.9304* | 0.0001 |
| Breakfast Included: Yes vs. No | Unpaired | 780 | −€40.90 | €148.48 | 0.2755 | 0.7830 |

*Stata computes group differences as `mean(0) − mean(1)` on two-sample `ttest` calls.*

> **Why Pairing Matters:** Both tests measure the exact same **+€6.78** mean gap, but pooling 390 Western and 390 Eastern rows mixes 2-star hotels with €8,000+ luxury suites (`SE = €74.08`). Subtracting each hotel from itself removes between-hotel variance and shrinks the standard error **43×** (`€74.08 → €1.72`), making the gap statistically significant at the 1% level (`p = 0.0001`).

### 3. OLS Regressions (`ln_price`, N = 708, 118 Hotel Clusters)

| Variable | (1) Baseline (No Cluster) | (2) Baseline (Clustered) | (3) Extended (Clustered) | (4) Country Breakdown (vs. BG) | (5) Outlier `< €5k` (N = 690) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `richer_country` (West EU) | 0.0067 (p = 0.762) | **0.0067\*\*\*** (+0.68%) | **0.0071\*\*** (+0.71%) | — | **0.0048\*\*** (+0.49%) |
| `Italy` (vs. BG) | — | — | — | **0.0151\*\*\*** (+1.52%) | — |
| `France` (vs. BG) | — | — | — | 0.0026 (p = 0.695) | — |
| `Germany` (vs. BG) | — | — | — | 0.0028 (p = 0.178) | — |
| `Hungary` (vs. BG) | — | — | — | −0.0007 (p = 0.858) | — |
| `Romania` (vs. BG) | — | — | — | 0.0000 (p = 1.000) | — |
| `stars` (2–5) | **0.2752\*\*\*** | **0.2752\*\*\*** (+31.68%) | **0.2650\*\*\*** (+30.35%) | **0.2650\*\*\*** | **0.1638\*\*\*** (+17.79%) |
| `rating` (0–10) | **0.0676\*\*\*** | **0.0676\*\*\*** (+6.99%) | **0.0667\*\*\*** (+6.89%) | **0.0666\*\*\*** | **0.0550\*\*\*** (+5.65%) |
| `distance_center` (km) | **−0.1416\*\*\*** | **−0.1416\*\*\*** (−13.20%) | **−0.1372\*\*\*** (−12.82%) | **−0.1372\*\*\*** | **−0.1083\*\*\*** (−10.26%) |
| `free_cancel` (0/1) | — | — | **0.1824\*\*** (+20.01%) | **0.1822\*\*** | 0.0795\* (p = 0.057) |
| `ln_reviews` | — | — | 0.0221 (p = 0.126) | 0.0221 (p = 0.127) | **0.0318\*\*\*** (p = 0.010) |
| `distance_station` (km) | — | — | 0.0225 (p = 0.119) | 0.0225 (p = 0.120) | 0.0124 (p = 0.311) |
| `breakfast` (0/1) | — | — | 0.0056 (p = 0.937) | 0.0066 (p = 0.926) | 0.0794\* (p = 0.071) |
| **R²** | 0.5582 | 0.5582 | **0.5974** | **0.5974** | **0.6033** |

*Significance: `\*\*\* p < 0.01`, `\*\* p < 0.05`, `\* p < 0.10`. Percentages shown are exact semi-elasticities `100 × (exp(β) − 1)`.*

### 4. What Actually Drives the Gap?

- **Uniform Pricing Dominates:** **98 of 130 hotels (75.4%)** quote identical EUR prices across all 5 EUR-denominated markets (Italy, France, Germany, Romania, Bulgaria).
- **Italy Drives the Premium:** Neither France (`p = 0.695`) nor Germany (`p = 0.178`) differs significantly from Bulgaria. On **28 hotels**, Bulgarian IPs saw lower rates than Italian IPs (`0.12%`–`16.41%` lower, median `8.54%`, gap €1–€176).
- **Minor FX & Room-Bundle Differences:** In Hungary, `125/130` hotels appear slightly higher than Bulgaria (median `+€1.51`, mean `+€0.73`) due to internal HUF→EUR conversion differences relative to the daily ECB rate. Ten listings in France included breakfast and one in Hungary included free cancellation in the cheapest available tariff; both dummies are controlled for in the extended OLS model.
- **Limitations:** Covers one off-peak winter week in anonymous desktop browser sessions; logged-in loyalty tiers (*One Key*), mobile-app-only discounts, and dynamic pricing closer to check-in are not observed.

---

## Visual Analysis (Stata 19.5 Outputs)

| Price Histogram & Kernel Density | Log-Price Overlap (West vs. East EU) |
| :---: | :---: |
| <img src="docs/charts/graph1_histogram.png" width="430" alt="Price Histogram with Kernel Density"/> | <img src="docs/charts/graph2_kdensity.png" width="430" alt="Log Price Kernel Densities Western vs Eastern EU"/> |

| Mean Within-Hotel Price Difference by Country | Structural & Room-Condition Determinants |
| :---: | :---: |
| <img src="docs/charts/graph3_country_gaps.png" width="430" alt="Mean Within-Hotel Price Gap by VPN Country"/> | <img src="docs/charts/graph4_determinants.png" width="430" alt="Structural and Room-Condition Determinants"/> |

---

## Repository Structure

```text
hotels-com-price-discrimination/
├── README.md
├── .gitignore
├── requirements.txt
├── scraper.py                              # Multi-VPN Playwright scraper (EUR FX + Haversine distances)
├── data/
│   └── milan_all_countries_matched.xlsx    # Balanced panel (780 rows × 16 cols) + ECB fx_info sheet
├── analysis/
│   ├── Hotels_com_full_analysis.do         # Reproducible Stata script (checks, plots, t-tests, OLS)
│   └── Hotels_com_full_analysis.log        # Archived StataNow 19.5 SE execution log (sanitized)
└── docs/
    ├── hotels-milan-overview.png           # Pipeline & empirical findings summary graphic
    ├── Hotels_com_Presentation.pptx        # 19-slide presentation deck
    └── charts/
        ├── graph1_histogram.png
        ├── graph2_kdensity.png
        ├── graph3_country_gaps.png
        └── graph4_determinants.png
```

---

## Reproducibility

### Python Scraper

```bash
pip install -r requirements.txt
playwright install chromium

# Step 1: Collect master hotel list from Italy (VPN connected to Italy)
python scraper.py -c italy -n 130

# Step 2: Match the exact same ota_id basket from each remaining VPN country
python scraper.py -c france --ref milan_italy.xlsx
python scraper.py -c germany --ref milan_italy.xlsx
python scraper.py -c hungary --ref milan_italy.xlsx
python scraper.py -c romania --ref milan_italy.xlsx
python scraper.py -c bulgaria --ref milan_italy.xlsx
```

Optional flags: `--fx CUR=RATE` (manual exchange rate override), `--max-cards N`, and `--debug`.

### Stata Econometrics

Open `analysis/Hotels_com_full_analysis.do` in Stata 18/19 with `analysis/` as the working directory and run the full script. It reads `../data/milan_all_countries_matched.xlsx`, runs all dataset assertions, exports the four charts, and writes `Hotels_com_full_results.log`.

---

## Academic Context

Completed for the **Digital Economics** course at **Università della Calabria (DIMES)**, December 2026.  
*Author:* **Rima Kasem**
