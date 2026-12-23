*------------------------------------------------------------------------------
* COURSE PROJECT: DIGITAL MARKETS & PRICE DISCRIMINATION
* Author: Rima Kasem - Platform: Hotels.com (Milan)
*------------------------------------------------------------------------------

clear all
set more off
capture log close
log using "Hotels_com_full_results.log", text replace

* =============================================================================
* PART 1: LOAD DATA, PHASE II CHECKS & VARIABLES
* =============================================================================

import excel "../data/milan_all_countries_matched.xlsx", sheet("hotels") firstrow clear

* Inspect the structure of the dataset and look at the first 12 rows (2 hotels)
describe
sort hotel_id country_id
list hotel_id country stars price breakfast free_cancel in 1/12

* --- Phase II Dataset Checks ---
* 1. Every hotel appears 6 times (130 hotels x 6 countries = 780 observations)
bysort hotel_id: assert _N == 6

* 2. No duplicated (hotel_id, country_id) rows
duplicates report hotel_id country_id
assert r(N) == r(unique_value)

* 3. Check missing values: price has 0 missing values (all 130 hotels can be
*    used in the paired t-test). 12 apartments/new hotels have no reviews yet,
*    so rating and n_reviews have 72 missing rows (leaving 708 rows = 118 hotels).
count if missing(price)
misstable summarize price stars rating n_reviews distance_center distance_station breakfast free_cancel

* 4. Check that hotel characteristics are constant across the 6 rows of each hotel
bysort hotel_id: assert stars == stars[1]
bysort hotel_id: assert rating == rating[1]
bysort hotel_id: assert abs(distance_center - distance_center[1]) < 1e-6
bysort hotel_id: assert abs(distance_station - distance_station[1]) < 1e-6

* Note: for 1 hotel (hotel_id 14), 1 new guest review appeared during the 33-min
* scraping session (1018 -> 1019). We set it to the max so it is constant:
bysort hotel_id: egen max_rev = max(n_reviews)
replace n_reviews = max_rev
drop max_rev

* --- Generate Variables Needed for the Analysis ---
* 1. Log of Price
gen ln_price = log(price)
label variable ln_price "Log of Total Price (EUR)"

* 2. Log of Number of Reviews
gen ln_reviews = log(n_reviews)
label variable ln_reviews "Log of Number of Reviews"

* 3. Dummy for high hotel category (1 if 4 or 5 stars, 0 if 2 or 3 stars)
gen high_category = 0
replace high_category = 1 if stars >= 4
label variable high_category "1 if 4-5 Stars, 0 if 2-3 Stars"

* Clean labels for tables and plots
label variable price            "Total 7-Night Price (EUR)"
label variable richer_country   "1 = Western EU, 0 = Eastern EU"
label variable stars            "Number of Stars (2 to 5)"
label variable rating           "Average Review Score (0-10)"
label variable n_reviews        "Total Number of Reviews"
label variable distance_center  "Distance from Duomo (km)"
label variable distance_station "Distance from Milano Centrale (km)"
label variable breakfast        "1 = Breakfast Included"
label variable free_cancel      "1 = Free Cancellation"

label define region_lbl 0 "Eastern EU" 1 "Western EU"
label values richer_country region_lbl

label define country_lbl 1 "Italy" 2 "France" 3 "Germany" 4 "Hungary" 5 "Romania" 6 "Bulgaria"
label values country_id country_lbl

label define cat_lbl 0 "2-3 Stars" 1 "4-5 Stars"
label values high_category cat_lbl

label define yesno_lbl 0 "No" 1 "Yes"
label values breakfast yesno_lbl
label values free_cancel yesno_lbl


* =============================================================================
* PART 2: DESCRIPTIVE ANALYSIS & PLOTS
* =============================================================================

* Summary statistics of all variables (check min and max for bad outliers!)
* Min price is 527 EUR (no negative or zero errors); Max is 8,355.49 EUR
* (real 5-star luxury suites in Milan for a 7-night stay).
summarize price ln_price stars rating n_reviews ln_reviews ///
          distance_center distance_station breakfast free_cancel
summarize price, detail

* Separate price averages for poorer (Eastern) vs richer (Western) countries
* and for each of the 6 individual countries:
bysort richer_country: summarize price
tabstat price breakfast free_cancel, by(country_id) statistics(n mean sd p50 min max)

* Distribution by stars (only country_id == 1 so each of the 130 hotels counts ONCE)
tab stars if country_id == 1
tab high_category if country_id == 1

* GRAPH 1: Histogram of Price with Continuous Kernel Density Line
histogram price, frequency kdensity ///
    fcolor(eltblue) lcolor(navy) kdenopts(lcolor(cranberry) lwidth(medthick)) ///
    title("Price Distribution with Kernel Density Line (Hotels.com)") ///
    subtitle("Milan, 7-Night Stay for 2 Adults (N = 780 observations)") ///
    xtitle("Total Price for 7 Nights (EUR)") ///
    ytitle("Frequency (Number of Observations)") ///
    graphregion(color(white)) ///
    name(g1_hist, replace)
graph export "graph1_histogram.png", width(2400) replace

* GRAPH 2: Overlapping Distributions of Log Price (Western vs Eastern EU)
twoway ///
    (kdensity ln_price if richer_country == 1, recast(area) fcolor(blue%25) lcolor(blue) lwidth(medthick)) ///
    (kdensity ln_price if richer_country == 0, recast(area) fcolor(red%25) lcolor(red) lwidth(medthick)), ///
    legend(order(1 "Western EU (IT, FR, DE)" 2 "Eastern EU (HU, RO, BG)") pos(6) rows(1)) ///
    title("Log Price Distributions: Western vs. Eastern EU") ///
    subtitle("Overlapping Kernel Densities for Identical Basket of 130 Milan Hotels") ///
    xtitle("Log of Total Price (ln EUR)") ///
    ytitle("Probability Density") ///
    graphregion(color(white)) ///
    name(g2_kdensity, replace)
graph export "graph2_kdensity.png", width(2400) replace


* =============================================================================
* PART 3: SIGNIFICANCE TESTING (T-TESTS)
* =============================================================================
* Descriptive stats only show a gap IN OUR SAMPLE (1171.95 vs 1165.18 EUR).
* To infer whether a difference exists in the POPULATION (with a 5% margin of
* error, alpha = 0.05), we run t-tests under H0: difference = 0.
* Rule: if p-value < 0.05 (|t| > 1.96), we reject H0.

* -----------------------------------------------------------------------------
* TEST A: UNPAIRED t-test (the "two boxes" test)
* Puts 390 Western prices in one box and 390 Eastern prices in another box.
* Mixing 2-star and 5-star hotels creates huge noise (Std. Err. = 74.08 EUR).
* Note: Stata computes diff = mean(0) - mean(1) = -6.78 EUR.
* -----------------------------------------------------------------------------
ttest price, by(richer_country)

* -----------------------------------------------------------------------------
* TEST B: PAIRED t-test (comparing each hotel with ITSELF)
* 1. Average the 3 Western prices and 3 Eastern prices for each hotel
* 2. Compute diff = price_west - price_east for each of the 130 hotels
* 3. Test H0: mean(diff) == 0
* -----------------------------------------------------------------------------
preserve

keep hotel_id richer_country price
collapse (mean) price, by(hotel_id richer_country)
reshape wide price, i(hotel_id) j(richer_country)
rename price1 price_west
rename price0 price_east

gen diff = price_west - price_east
list hotel_id price_west price_east diff in 1/5
summarize diff, detail

ttest diff == 0
save "hotels_wide.dta", replace

restore

* GRAPH 3: Mean Within-Hotel Price Difference by Country (vs Bulgaria/Romania)
* Helps us see WHERE the +6.78 EUR Western gap actually comes from!
preserve
bysort hotel_id (country_id): gen base_price_bg = price[6]
gen premium_eur = price - base_price_bg

collapse (mean) mean_prem=premium_eur (sd) sd_prem=premium_eur (count) n=premium_eur, by(country_id)
gen hi_prem = mean_prem + invttail(n-1, 0.025) * (sd_prem / sqrt(n))
gen lo_prem = mean_prem - invttail(n-1, 0.025) * (sd_prem / sqrt(n))

twoway ///
    (bar mean_prem country_id if country_id <= 3, barwidth(0.55) fcolor(navy%75) lcolor(navy)) ///
    (bar mean_prem country_id if country_id >= 4, barwidth(0.55) fcolor(cranberry%75) lcolor(cranberry)) ///
    (rcap hi_prem lo_prem country_id, lcolor(gs4) lwidth(medthick)), ///
    yline(0, lcolor(gs8) lpattern(dash)) ///
    xlabel(1 "Italy" 2 "France" 3 "Germany" 4 "Hungary" 5 "Romania" 6 "Bulgaria") ///
    legend(order(1 "Western EU" 2 "Eastern EU" 3 "95% Confidence Interval") pos(6) rows(1)) ///
    title("Mean Within-Hotel Price Difference by VPN Country") ///
    subtitle("EUR Difference Relative to Eastern EUR Baseline (Bulgaria/Romania), N = 130 Hotels") ///
    xtitle("VPN Connection Country") ///
    ytitle("Mean Price Difference per 7-Night Stay (EUR)") ///
    graphregion(color(white)) ///
    name(g3_country_prem, replace)
graph export "graph3_country_gaps.png", width(2400) replace
restore

* -----------------------------------------------------------------------------
* TEST C: HOTEL CATEGORIES (2-3 stars vs 4-5 stars) -> UNPAIRED t-test
* Unpaired is required because a hotel cannot be both 2-3 stars and 4-5 stars
* (the two groups contain different hotels).
* We check both the full panel (N=780) and 1 row per hotel (Italy, N=130).
* -----------------------------------------------------------------------------
ttest price, by(high_category)
ttest price if country_id == 1, by(high_category)

* t-tests on our extra room-condition dummies:
ttest price, by(free_cancel)
ttest price, by(breakfast)

* GRAPH 4: Overview of Main Hotel & Room Characteristics 
graph box ln_price, over(stars) ///
    box(1, fcolor(eltblue) lcolor(navy)) ///
    title("A. By Star Category", size(medsmall)) ytitle("Log Price") ///
    graphregion(color(white)) name(p4_a, replace)

twoway ///
    (scatter ln_price distance_center if country_id == 1, mcolor(navy%45) msize(small)) ///
    (lfitci ln_price distance_center if country_id == 1, clcolor(navy) acolor(eltblue%35)), ///
    legend(off) title("B. Distance from Duomo (km)", size(medsmall)) ///
    xtitle("Distance to Duomo (km)") ytitle("Log Price") ///
    graphregion(color(white)) name(p4_b, replace)

twoway ///
    (scatter ln_price ln_reviews if country_id == 1, mcolor(teal%45) msize(small)) ///
    (lfitci ln_price ln_reviews if country_id == 1, clcolor(teal) acolor(eltgreen%35)), ///
    legend(off) title("C. Review Volume (ln Reviews)", size(medsmall)) ///
    xtitle("Log Number of Reviews") ytitle("Log Price") ///
    graphregion(color(white)) name(p4_c, replace)

graph bar (mean) price, over(free_cancel, relabel(1 "No Free Cancel" 2 "Free Cancel")) ///
    over(breakfast, relabel(1 "No Breakfast" 2 "Breakfast Incl.")) asyvars ///
    bar(1, fcolor(navy%75)) bar(2, fcolor(cranberry%75)) ///
    legend(pos(6) rows(1) size(small)) ///
    title("D. Mean Price by Room Conditions", size(medsmall)) ytitle("Mean Price (EUR)") ///
    graphregion(color(white)) name(p4_d, replace)

graph combine p4_a p4_b p4_c p4_d, rows(2) cols(2) ///
    title("Structural & Room-Condition Determinants of Hotel Prices") ///
    subtitle("Hotels.com Milan Dataset (Baseline & Extra Project Variables)") ///
    graphregion(color(white)) name(g4_combined, replace)
graph export "graph4_determinants.png", width(2600) replace


* =============================================================================
* PART 4: ECONOMETRIC REGRESSION (OLS)
* =============================================================================
* Lecture reminder:
* 1. Always check p-value < 0.05 FIRST before commenting on the sign of a coeff!

* Correlation check across explanatory variables
corr richer_country stars rating ln_reviews distance_center distance_station breakfast free_cancel

* REGRESSION 1: Simple regression with only richer_country (matches Test A)
regress price richer_country

* REGRESSION 2: baseline model WITHOUT clustered standard errors
regress ln_price richer_country stars rating distance_center

* REGRESSION 3: baseline model WITH clustered standard errors
* vce(cluster hotel_id) tells Stata the 6 rows of each hotel belong to the same
* group/cluster (coefficients stay the same, standard errors become reliable).
regress ln_price richer_country stars rating distance_center, vce(cluster hotel_id)

* REGRESSION 4: Extended model adding ALL DATASET COLUMNS (Clustered SEs)
* Extra controls: ln_reviews, distance_station, breakfast, free_cancel
regress ln_price richer_country stars rating ln_reviews ///
        distance_center distance_station breakfast free_cancel, vce(cluster hotel_id)

* Display exact percentage effects for the significant variables (p < 0.05):
foreach v in richer_country stars rating distance_center free_cancel {
    display "`v': approx % = " %6.2f 100*_b[`v'] "% | exact % = " %6.2f 100*(exp(_b[`v'])-1) "%"
}

* REGRESSION 5: Country-by-country check (Base = Bulgaria) + Extra controls
* Shows which country drives the Western EU gap (Italy!).
regress ln_price ib6.country_id stars rating ln_reviews ///
        distance_center distance_station breakfast free_cancel, vce(cluster hotel_id)

* ROBUSTNESS CHECK FOR EXTREME VALUES (dropping the 3 luxury hotels > 5,000 EUR)
regress ln_price richer_country stars rating ln_reviews ///
        distance_center distance_station breakfast free_cancel ///
        if price < 5000, vce(cluster hotel_id)

log close
