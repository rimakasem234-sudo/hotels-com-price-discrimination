import re
import os
import sys
import json
import math
import time
import random
import argparse
import unicodedata
import urllib.request
from collections import Counter
from urllib.parse import urlparse, parse_qs
from datetime import datetime
import pandas as pd
from playwright.sync_api import sync_playwright

# never crash on a console that cannot print Hungarian / Romanian / Bulgarian letters
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except Exception:
        pass

# country key -> (country_id, richer_country) 
COUNTRIES = {
    "italy":    (1, 1),
    "france":   (2, 1),
    "germany":  (3, 1),
    "hungary":  (4, 0),
    "romania":  (5, 0),
    "bulgaria": (6, 0),
}

# Currency the site normally shows in each country. Only used to announce / pre-load the exchange rate:
# the real currency of every price is read from the page itself.
EXPECTED_CURRENCY = {
    "italy": "EUR", "france": "EUR", "germany": "EUR",
    "hungary": "HUF", "romania": "RON", "bulgaria": "EUR",   
}

SEARCH_PATH = (
    "/Hotel-Search?destination=Milano%2C+Lombardia%2C+Italia"
    "&regionId=2302&destType=MARKET&latLong=45.465424%2C9.185925"
    "&d1=2027-01-25&startDate=2027-01-25"
    "&d2=2027-02-01&endDate=2027-02-01"
    "&adults=2&rooms=1&sort=RECOMMENDED"
)


# The site's own star filter is used to fill it in.
STAR_FILTERS = [50, 40, 30, 20, 10]

MAX_KM_FROM_DUOMO = 15.0

# Reference points for the distance variables 
DUOMO = (45.4642, 9.1919)
CENTRALE = (45.4859, 9.2047)

COLS = [
    "hotel_id", "ota_id", "hotel_name", "country_id", "richer_country",
    "price", "stars", "rating", "n_reviews", "distance_center",
    "distance_station", "breakfast", "free_cancel", "platform", "extraction_time"
]



# helpers

def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def strip_accents(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


# currency conversion -> every price in the dataset is in EUR

BGN_PER_EUR = 1.95583   # official fixed peg (only relevant if a Bulgarian page still shows leva)

# EUR per 1 unit of local currency. Only used when the live rate cannot be downloaded = offline.
# HUF is the rate implied by the Hotels.com prices of 9 Dec 2026 (same hotels, HUF page vs EUR page).
FALLBACK_EUR_PER_UNIT = {"BGN": 1 / BGN_PER_EUR, "HUF": 0.002713, "RON": 0.1965}


def fetch_live_rate(cur):
    """EUR per 1 unit of `cur`: latest ECB reference rate (frankfurter), with a second provider as backup."""
    def p_frankfurter(d):
        return d["rates"]["EUR"], "ECB reference rate, " + str(d.get("date", ""))

    def p_erapi(d):
        return d["rates"]["EUR"], "open.er-api.com, " + str(d.get("time_last_update_utc", ""))[:16]

    sources = [
        (f"https://api.frankfurter.dev/v1/latest?base={cur}&symbols=EUR", p_frankfurter),
        (f"https://api.frankfurter.app/latest?from={cur}&to=EUR", p_frankfurter),
        (f"https://open.er-api.com/v6/latest/{cur}", p_erapi),
    ]
    for url, parser in sources:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as r:
                rate, src = parser(json.load(r))
            rate = float(rate)
            fb = FALLBACK_EUR_PER_UNIT.get(cur)
            if rate <= 0 or (fb and not 0.5 < rate / fb < 2):      # sanity check against garbage
                continue
            return rate, src
        except Exception:
            continue
    return None


class FxRates:
    """Rate lookup order: --fx given on the command line > fixed peg (BGN) > live ECB rate > built-in fallback."""

    def __init__(self, manual=None):
        self.manual = manual or {}
        self.cache = {}                       

    def get(self, cur):
        cur = (cur or "EUR").upper()
        if cur == "EUR":
            return 1.0
        if cur not in self.cache:
            self.cache[cur] = self._lookup(cur)
            rate, src = self.cache[cur]
            if rate:
                print(f"[FX] 1 {cur} = {rate:.6f} EUR  ({1 / rate:.2f} {cur} per EUR)  - {src}")
            else:
                print(f"[WARN] No exchange rate for {cur}. Use --fx {cur}=<EUR per 1 {cur}>. Prices left blank.")
        return self.cache[cur][0]

    def _lookup(self, cur):
        if cur in self.manual:
            return self.manual[cur], "given with --fx"
        if cur == "BGN":
            return 1 / BGN_PER_EUR, "fixed euro peg 1.95583"
        live = fetch_live_rate(cur)
        if live:
            return live
        if cur in FALLBACK_EUR_PER_UNIT:
            return FALLBACK_EUR_PER_UNIT[cur], "built-in fallback rate (live rate not reachable!)"
        return None, "unknown"

    def info_frame(self):
        rows = [{"currency": c, "eur_per_1_unit": r, "units_per_1_eur": (1 / r if r else None), "source": s}
                for c, (r, s) in self.cache.items()]
        return pd.DataFrame(rows)


def to_eur(val, cur, fx):
    """val in currency `cur` -> EUR (None if no rate is available)."""
    if cur in (None, "EUR"):
        return val
    rate = fx.get(cur)
    return None if rate is None else round(val * rate, 2)


CURRENCY_PATTERNS = [
    (re.compile(r"€|\beur\b", re.IGNORECASE), "EUR"),
    (re.compile(r"\bft\b|\bhuf\b", re.IGNORECASE), "HUF"),
    (re.compile(r"\blei\b|\bron\b", re.IGNORECASE), "RON"),
    (re.compile(r"лв\.?|\bbgn\b", re.IGNORECASE), "BGN"),
]
CURRENT_PRICE_MARKERS = ["jelenlegi ár", "prezzo attuale", "current price", "prix actuel", "aktueller preis",
                         "preț actual", "pret actual", "текуща цена", "attuale"]
NOT_TOTAL_WORDS = ["notte", "night", "nuit", "nacht", "éjszaka", "noapte", "нощ"]
OLD_PRICE_WORDS = ["sconto", "off", "era", "was", "volt", "kedvezmény", "-"]


def detect_currency(text):
    for rx, cur in CURRENCY_PATTERNS:
        if rx.search(text):
            return cur
    return None


def to_number(txt):
    """'3 013 856 Ft' -> 3013856.0 | '1.195,50 €' -> 1195.5 | '€1,195' -> 1195.0"""
    txt = txt.replace("\xa0", " ").replace(" ", " ")
    m = re.search(r"\d[\d\s.,]*\d|\d", txt)
    if not m:
        return None
    s = m.group(0).replace(" ", "")
    if "," in s and "." in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        thou = "." if dec == "," else ","
        s = s.replace(thou, "").replace(dec, ".")
    elif "," in s or "." in s:
        sep = "," if "," in s else "."
        parts = s.split(sep)
        s = "".join(parts) if (len(parts) > 2 or len(parts[-1]) == 3) else s.replace(sep, ".")
    try:
        return float(s)
    except ValueError:
        return None


def parse_price_text(lines, fx, default_cur="EUR"):
    """Fallback only (used when the card link has no top_dp): total stay price from the card text, in EUR."""
    lines = [l.replace("\xa0", " ") for l in lines]
    for line in lines:                                     
        low = line.lower()
        if any(k in low for k in CURRENT_PRICE_MARKERS) and not any(n in low for n in NOT_TOTAL_WORDS):
            val = to_number(line)
            if val:
                return to_eur(val, detect_currency(line) or default_cur, fx)
    candidates = []                                     
    for line in lines:
        low = line.lower()
        cur = detect_currency(line)
        if cur and not any(b in low for b in NOT_TOTAL_WORDS + OLD_PRICE_WORDS):
            val = to_number(line)
            eur = to_eur(val, cur, fx) if val else None
            if eur and eur > 100:
                candidates.append(eur)
    return min(candidates) if candidates else None


def price_from_href(href, fx):
    """
    FIX 2: every result card link carries the displayed total price in its query string
    (top_dp = total for the stay, top_cur = currency). It does not depend on the page language
    and does not mix up 'was' / 'per night' / member prices.
    FIX 7: if top_cur is not EUR (HUF, RON, BGN ...) the price is converted to EUR here.
    Returns (price_in_eur or None, currency or None).
    """
    q = parse_qs(urlparse(href).query)
    dp = (q.get("top_dp") or [None])[0]
    cur = ((q.get("top_cur") or [None])[0] or "").upper() or None
    if dp is None:
        return None, cur
    try:
        val = float(dp)
    except ValueError:
        return None, cur
    return to_eur(val, cur, fx), cur


# breakfast 
BF_WORDS = ["colazione", "breakfast", "buffet", "petit-déj", "petit déj", "petit-dej", "frühstück", "fruhstuck",
            "reggeli", "svédaszt", "svedaszt",          # Hungarian "Svédaszt. az árban" = buffet breakfast included
            "mic dejun", "закуск"]
INCL_WORDS = ["inclus", "gratuit", "incl", "free", "inbegriffen", "inklusive", "inkl", "kostenlos", "compris",
              "ingyenes", "tartalmaz", "az árban", "включен", "безплатн", "complimentary"]
FEE_WORDS = ["pagamento", "fee", "paid", "surcharge", "supplement", "supplemento", "payant", "kostenpflichtig",
             "gegen gebühr", "gebühr", "fizet", "díj ellenében", "ellenében", "felár", "plată", "plata", "contra cost",
             "платен", "срещу такса", "срещу заплащане", "extra charge", "for a charge"]


def detect_breakfast(text):
    """
    FIX 3: look at each short phrase on its own. A phrase counts only if it names breakfast,
    says it is included/free, and does NOT say it is paid. Catches 'Colazione a buffet inclusa',
    'Colazione continentale inclusa', 'Buffet breakfast incl.', 'Svédaszt. az árban' ... and ignores
    'Colazione a pagamento' / 'Reggeli díj ellenében'.
    FIX 8: no longer splits on '.', so the Hungarian abbreviation 'Svédaszt.' stays in one piece.
    Returns (0/1, matched phrase).
    """
    for seg in re.split(r"[\n,;()]+", text):
        low = seg.strip().lower()
        if not low or len(low) > 80:
            continue
        if any(b in low for b in BF_WORDS) and any(i in low for i in INCL_WORDS) and not any(f in low for f in FEE_WORDS):
            return 1, seg.strip()
    return 0, ""


CANCEL_KEYWORDS = [
    "completamente rimborsabile", "totalmente rimborsabile", "cancellazione gratuita", "annullamento gratuito",
    "fully refundable", "free cancellation",
    "entièrement remboursable", "annulation gratuite",
    "vollständig erstattungsfähig", "voll erstattungsfähig", "vollständig erstattbar", "voll erstattbar",
    "kostenlose stornierung", "kostenlos stornierbar",
    "teljes mértékben visszatérít", "ingyenes lemondás", "ingyenesen lemondható",   
    "complet rambursabil", "rambursabil integral", "rambursabilă integral", "rambursabila integral",
    "anulare gratuită", "anulare gratuita",
    "напълно възстановим", "напълно възстановяем", "изцяло възстановим", "безплатно анулиране",
]


def is_free_cancel(text):
    low = text.lower()
    return any(k in low for k in CANCEL_KEYWORDS)


def strip_gallery_wrapper(text):
    """Strip localized photo-gallery wrappers like 'Galleria fotografica per X' or 'A(z) X képgalériája'."""
    s = text.strip()
    patterns = [
        r"^A\(z\)\s+(.+?)\s+képgalériája$",
        r"^(?:Galleria fotografica per|Photo gallery for|Fotogalerie (?:für|von)|Galerie(?: de)? photos?(?: de l[’']hébergement| pour| de)?|Galerie foto(?: pentru| a)?|Фотогалерия (?:за|на))\s+(.+)$",
    ]
    for pat in patterns:
        m = re.match(pat, s, flags=re.IGNORECASE)
        if m:
            return m.group(1).strip(), True
    return s, False


def parse_card(card_text, amen_text, href, ota_id, fx, default_cur="EUR", h3_titles=None):
    lines = [l.strip() for l in card_text.split("\n") if l.strip()]

    # Clean Hotel Name
    skip_labels = {"annuncio", "ad", "sponsored", "sponsorizzato", "hirdetés", "anzeige", "publicité", "reclamă", "реклама"}
    hotel_name = "Unknown"
    h3_candidates = []
    for raw_h3 in (h3_titles or []):
        cleaned, was_gallery = strip_gallery_wrapper(raw_h3)
        if cleaned and len(cleaned) >= 2 and cleaned.lower() not in skip_labels:
            h3_candidates.append((was_gallery, cleaned))
    if h3_candidates:
        # Prefer direct heading
        h3_candidates.sort(key=lambda x: x[0])
        hotel_name = h3_candidates[0][1]
    else:
        for l in lines:
            cleaned, was_gallery = strip_gallery_wrapper(l)
            if was_gallery and cleaned:
                hotel_name = cleaned
                break
        if hotel_name == "Unknown":
            for l in lines:
                low = l.lower()
                if low in skip_labels or low.startswith("vip access") or len(l) < 3:
                    continue
                if not any(x in low for x in ["€", "km", "categoria", "star", "stelle", "colazione", "breakfast", "rimborsabile"]):
                    hotel_name = l
                    break

    # Stars (1 to 5)
    stars = None
    m_stars = re.search(
        r"(?:Categoria della struttura|Property class|Property Category|Catégorie d'hébergement|Unterkunftskategorie|Szálláshely kategóriája|Categoria proprietății|Категория на мястото за настаняване)\s*:\s*([1-5])",
        card_text,
        re.IGNORECASE,
    )
    if m_stars:
        stars = int(m_stars.group(1))

    # Distance shown on the card
    #    The distance variables in the dataset are computed from coordinates (get_coords).
    card_km = None
    m_km = re.search(r"(\d+[.,]\d+|\d+)\s*(?:km|км)\b", card_text, re.IGNORECASE)
    if m_km:
        card_km = float(m_km.group(1).replace(",", "."))

    # Rating (e.g. 8.6) & number of reviews
    
    rating = None
    n_reviews = None
    m_rat = re.search(r"(10(?:[.,]0)?|\d[.,]\d)\s*(?:(?:su|out of|sur|von|din|от)\s*10\b|10-ből)", card_text, re.IGNORECASE)
    if m_rat:
        val = float(m_rat.group(1).replace(",", "."))
        if 1.0 <= val <= 10.0:
            rating = val
            rest = card_text[m_rat.end():]
            m_rev = re.search(
                r"(\d[\d.,   ]*)\s*(?:(?:külső|external|esterne|externes|externe|външни)\s+)?(?:recension[ei]|reviews?|avis|Bewertung(?:en)?|értékelés|recenzi[ei]|отзив[аи]?)",
                rest,
                re.IGNORECASE,
            )
            if m_rev:
                digits = re.sub(r"[^\d]", "", m_rev.group(1))
                if digits:
                    n_reviews = int(digits)

    # Breakfast dummy (1/0)
    breakfast, bf_txt = detect_breakfast(amen_text)

    # Free cancellation dummy (1/0)
    free_cancel = 1 if is_free_cancel(card_text) else 0

    # Total price for the stay in EUR 
    price, cur = price_from_href(href, fx)
    if price is None and (cur in (None, "EUR") or "top_dp" not in href):
        price = parse_price_text(lines, fx, default_cur)  # fallback if the link has no top_dp

    return {
        "ota_id": ota_id,
        "hotel_name": hotel_name,
        "price": price,
        "stars": stars,
        "rating": rating,
        "n_reviews": n_reviews,
        "card_km": card_km,
        "breakfast": breakfast,
        "free_cancel": free_cancel,
        "_bf_txt": bf_txt,
    }



# page helpers

COORD_RES = [
    re.compile(r'latitude\\*"\s*:\s*(-?\d+\.\d+)\s*,\s*\\*"longitude\\*"\s*:\s*(-?\d+\.\d+)\s*,\s*\\*"identifier'),
    re.compile(r'markerLocation\\*"\s*:\s*\{[^}]*?latitude\\*"\s*:\s*(-?\d+\.\d+)\s*,\s*\\*"longitude\\*"\s*:\s*(-?\d+\.\d+)'),
]


def coords_from_html(html):
    for rx in COORD_RES:
        m = rx.search(html)
        if m:
            return float(m.group(1)), float(m.group(2))
    return None


def _find_lat_lon(obj, depth=0):
    """Find (lat, lon) directly attached to a property/marker dict (shallow search)."""
    if depth > 3 or not isinstance(obj, dict):
        return None
    if "latitude" in obj and "longitude" in obj:
        try:
            lat, lon = float(obj["latitude"]), float(obj["longitude"])
            if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0 and (lat != 0.0 or lon != 0.0):
                return lat, lon
        except (TypeError, ValueError):
            pass
    for key in ("latLong", "mapMarker", "markerLocation", "coordinates", "coordinate", "geo", "location"):
        sub = obj.get(key)
        if isinstance(sub, dict):
            res = _find_lat_lon(sub, depth + 1)
            if res:
                return res
    return None


def extract_coords_from_json(obj, cache):
    """Recursively harvest property_id -> (lat, lon) from Hotels.com GraphQL/JSON payloads."""
    if isinstance(obj, dict):
        pid = obj.get("id") or obj.get("propertyId") or obj.get("expediaPropertyId")
        if isinstance(pid, (str, int)):
            pid_s = str(pid).strip()
            if pid_s.isdigit():
                ll = _find_lat_lon(obj)
                if ll:
                    cache[pid_s] = ll
        for v in obj.values():
            if isinstance(v, (dict, list)):
                extract_coords_from_json(v, cache)
    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, (dict, list)):
                extract_coords_from_json(item, cache)


SSR_COORD_RES = [
    re.compile(
        r'"id"\s*:\s*"(\d+)"[^{}]{0,400}?"latitude"\s*:\s*(-?\d+\.\d+)\s*,\s*"longitude"\s*:\s*(-?\d+\.\d+)'
    ),
    re.compile(
        r'\\"id\\"\s*:\s*\\"(\d+)\\"[^{}]{0,400}?\\"latitude\\"\s*:\s*(-?\d+\.\d+)\s*,\s*\\"longitude\\"\s*:\s*(-?\d+\.\d+)'
    ),
]


def extract_coords_from_html(html, cache):
    """Harvest property_id -> (lat, lon) embedded in initial SSR search HTML."""
    for rx in SSR_COORD_RES:
        for m in rx.finditer(html):
            pid, lat, lon = m.group(1), float(m.group(2)), float(m.group(3))
            if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                cache.setdefault(pid, (lat, lon))


def expedia_id_from_href(href):
    q = parse_qs(urlparse(href).query)
    eid = (q.get("expediaPropertyId") or [None])[0]
    return eid.strip() if eid else None


def get_coords(context, url):
    """Fallback: open the hotel page in a second tab and read the hotel's own coordinates."""
    time.sleep(random.uniform(2.5, 4.5))
    tab = context.new_page()
    try:
        tab.goto(url, timeout=60000, wait_until="domcontentloaded")
        captcha_notified = False
        for _ in range(3):
            time.sleep(random.uniform(1.5, 2.5))
            title_low = tab.title().lower()
            if any(w in title_low for w in ["robot", "bot", "human", "captcha", "denied", "verify"]):
                if not captcha_notified:
                    print("[ACTION NEEDED] CAPTCHA on hotel page - please solve it in Chrome (waiting up to 120s)...")
                    captcha_notified = True
                for _ in range(60):
                    time.sleep(2)
                    title_low = tab.title().lower()
                    if not any(w in title_low for w in ["robot", "bot", "human", "captcha", "denied", "verify"]):
                        time.sleep(2)
                        break
            c = coords_from_html(tab.content())
            if c:
                return c
    except Exception as e:
        print(f"[WARN] could not read hotel page: {e}")
    finally:
        tab.close()
    return None


def collect_cards(page, seen_ids, allowed_ids=None):
    """Yield (ota_id, href, h3_titles, card_text, amenity_text, badge_texts) for result cards not seen before."""
    hrefs = page.eval_on_selector_all("a[href*='/ho']", "els => els.map(e => e.getAttribute('href') || '')")
    links = page.locator("a[href*='/ho']")
    for i, href in enumerate(hrefs):
        m = re.search(r"/ho(\d+)", href)
        if not m:
            continue
        ota_id = m.group(1)
        if ota_id in seen_ids:
            continue
        if allowed_ids is not None and ota_id not in allowed_ids:
            seen_ids.add(ota_id)
            continue

        link = links.nth(i)
        card = link.locator("xpath=ancestor::div[@data-stid='lodging-card-responsive'][1]")
        if card.count() == 0:
            card = link.locator("xpath=ancestor::div[contains(@class, 'uitk-card') or @data-stid][1]")
        if card.count() == 0:
            card = link.locator("xpath=ancestor::div[4]")

        card_text = card.inner_text().strip()
        if len(card_text) < 30:
            continue

        h3_titles = [t.strip() for t in card.locator("h3").all_inner_texts() if t.strip()]
        amen = card.locator("[data-stid='amenity-highlights-with-icons']")
        amen_text = amen.first.inner_text() if amen.count() else card_text
        badges = [b.strip() for b in card.locator("[data-testid='mojo-text']").all_inner_texts() if b.strip()]
        yield ota_id, href, h3_titles, card_text, amen_text, badges


SHOW_MORE_NAME = re.compile(
    r"mostra più strutture|show more properties|mostra altro|mostra più risultati|plus de (?:logements|propriétés)|"
    r"weitere unterkünfte|több szálláshely|mai multe|покажи още",
    re.IGNORECASE,
)


def click_show_more(page):
    """
    FIX 5: the 'load more results' button is labelled 'Mostra altro' but its accessible name is
    'Mostra più strutture', and the page also has ten other 'Mostra altro' buttons in the filter
    sidebar. The old code never matched the right one, so only the first page of results was read.
    """
    btn = page.locator("[data-stid='section-results'] section.uitk-layout-flex-justify-content-center button").last
    try:
        if btn.count() == 0:
            btn = page.get_by_role("button", name=SHOW_MORE_NAME).last
        if btn.count() and btn.is_visible():
            btn.scroll_into_view_if_needed(timeout=3000)
            btn.click(timeout=3000)
            return True
    except Exception:
        pass
    return False


def card_count(page):
    return page.locator("[data-stid='lodging-card-responsive']").count()


def listed_ota_ids(page):
    """ota_ids of all hotels currently listed on the result page (cheap: reads the links only)."""
    hrefs = page.eval_on_selector_all("a[href*='/ho']", "els => els.map(e => e.getAttribute('href') || '')")
    return {m.group(1) for m in (re.search(r"/ho(\d+)", h) for h in hrefs) if m}


def load_more(page):
    """Scroll, click the real 'load more' button and wait for new cards. True if the list grew."""
    before = card_count(page)
    page.mouse.wheel(0, 1800)
    try:
        page.evaluate("window.scrollBy(0, 2200)")
    except Exception:
        pass
    time.sleep(random.uniform(2.0, 3.0))
    if card_count(page) > before:
        return True
    if click_show_more(page):
        for _ in range(20):
            time.sleep(1)
            if card_count(page) > before:
                break
        time.sleep(random.uniform(1.5, 2.5))
    elif before < 15:
        # Initial batch may still be lazy-rendering on slower VPNs
        for _ in range(5):
            time.sleep(1)
            if card_count(page) > before:
                break
    return card_count(page) > before



# main scraper

def load_reference_hotels(ref_path):
    """Load master hotel list (ota_id -> static metadata) from a reference Excel file."""
    ref_df = pd.read_excel(ref_path)
    ref_map = {}
    for idx, row in ref_df.iterrows():
        oid = str(int(row["ota_id"])) if pd.notna(row["ota_id"]) else ""
        if not oid:
            continue
        ref_map[oid] = {
            "hotel_id": int(row["hotel_id"]) if "hotel_id" in row and pd.notna(row["hotel_id"]) else idx + 1,
            "hotel_name": str(row["hotel_name"]) if "hotel_name" in row and pd.notna(row["hotel_name"]) else "",
            "stars": int(row["stars"]) if "stars" in row and pd.notna(row["stars"]) else None,
            "distance_center": float(row["distance_center"]) if "distance_center" in row and pd.notna(row["distance_center"]) else None,
            "distance_station": float(row["distance_station"]) if "distance_station" in row and pd.notna(row["distance_station"]) else None,
        }
    return ref_map


def run_search_scraper(country, target_hotels, fx, debug, ref_path=None, max_cards=1000):
    """Collect hotels from the country's normal search page (optionally matching a --ref master list of ota_ids)."""
    country_id, richer_country = COUNTRIES[country]
    out_file = f"milan_{country}.xlsx"
    default_cur = EXPECTED_CURRENCY[country]

    ref_map = load_reference_hotels(ref_path) if ref_path else None
    if ref_map is not None:
        target_hotels = len(ref_map)
        print(f"[INFO] Reference mode: matching {target_hotels} hotels from {ref_path} (scanning up to {max_cards} search cards)")

    if default_cur != "EUR":
        fx.get(default_cur)          # announce the exchange rate up front

    debug_f = open(f"cards_{country}.txt", "w", encoding="utf-8") if debug else None
    hotels = []
    badge_counter = Counter()

    with sync_playwright() as p:
        # separate browser profile per country = fresh private session for each VPN location
        context = p.chromium.launch_persistent_context(
            user_data_dir=f"./chrome_profile_{country}",
            channel="chrome",
            headless=False,
            viewport={"width": 1366, "height": 900},
            args=["--disable-blink-features=AutomationControlled"]
        )
        page = context.pages[0] if context.pages else context.new_page()

        # Passively harvest hotel coordinates from Hotels.com's own search/GraphQL responses
        # so we rarely or never need to open 100 individual hotel tabs.
        coords_cache = {}
        def _on_response(resp):
            try:
                if "graphql" in resp.url or "Hotel-Search" in resp.url:
                    ct = resp.headers.get("content-type", "")
                    if "json" in ct:
                        extract_coords_from_json(resp.json(), coords_cache)
            except Exception:
                pass
        page.on("response", _on_response)

        print(f"[INFO] Opening Hotels.com from {country.capitalize()} (VPN must be ON for this country)...")
        page.goto("https://www.hotels.com/", timeout=90000, wait_until="commit")
        time.sleep(5)

        parsed = urlparse(page.url)
        base_domain = f"{parsed.scheme}://{parsed.netloc}" if parsed.netloc else "https://www.hotels.com"
        print(f"[INFO] Site domain served: {base_domain}")

        for btn_text in ["Accept", "Accept all", "Accetta", "Accetta tutto", "Elfogadom", "Összes elfogadása"]:
            try:
                page.get_by_role("button", name=btn_text).click(timeout=2000)
                break
            except Exception:
                pass

        def load_results(extra=""):
            url = base_domain + SEARCH_PATH + extra
            print(f"[INFO] Loading Milan search results (25 Jan 2027 - 1 Feb 2027){' ' + extra if extra else ''} ...")
            page.goto(url, timeout=90000, wait_until="commit")
            time.sleep(8)

            title = page.title()
            print(f"[INFO] Page Title: {title}")
            t = strip_accents(title).lower()
            if "milan" not in t and "mailand" not in t and "милан" not in t:      # Milan / Milano / Mailand / Milánó / Милано
                print("[WARN] The page title does not mention Milan - check that the search really is for Milan!")

            for _ in range(60):
                title_low = page.title().lower()
                if any(w in title_low for w in ["robot", "bot", "human", "captcha", "denied", "verify"]):
                    print("[ACTION NEEDED] Please solve the CAPTCHA check in Chrome! Waiting...")
                    time.sleep(2)
                else:
                    break
            try:
                extract_coords_from_html(page.content(), coords_cache)
            except Exception:
                pass

        # pass 1: collect the hotel list
        load_results()
        seen_ids = set()
        no_growth = 0
        allowed_ids = set(ref_map) if ref_map is not None else None
        max_rounds = 120 if ref_map is not None else 60

        for scroll_round in range(max_rounds):
            for ota_id, href, h3_titles, card_text, amen_text, badges in collect_cards(page, seen_ids, allowed_ids=allowed_ids):
                if len(hotels) >= target_hotels:
                    break
                seen_ids.add(ota_id)

                if debug_f:
                    debug_f.write(
                        f"===== {ota_id}\n--- H3: {h3_titles}\n--- HREF: {href}\n"
                        f"{card_text}\n--- AMENITIES: {amen_text}\n--- BADGES: {badges}\n\n"
                    )
                    debug_f.flush()

                data = parse_card(card_text, amen_text, href, ota_id, fx, default_cur, h3_titles=h3_titles)
                ref_row = ref_map.get(ota_id) if ref_map is not None else None

                # quick pre-filter with the km printed on some cards
                if ref_row is None and data["card_km"] is not None and data["card_km"] > MAX_KM_FROM_DUOMO:
                    continue
                
                
                expedia_id = expedia_id_from_href(href)
                coords = coords_cache.get(ota_id) or (coords_cache.get(expedia_id) if expedia_id else None)
                if not coords:
                    try:
                        extract_coords_from_html(page.content(), coords_cache)
                        coords = coords_cache.get(ota_id) or (coords_cache.get(expedia_id) if expedia_id else None)
                    except Exception:
                        pass
                data["distance_center"] = data["distance_station"] = None
                if coords:
                    data["distance_center"] = round(haversine_km(*coords, *DUOMO), 2)
                    data["distance_station"] = round(haversine_km(*coords, *CENTRALE), 2)
                    if ref_row is None and data["distance_center"] > MAX_KM_FROM_DUOMO:
                        continue
                elif ref_row is not None and ref_row["distance_center"] is not None:
                    data["distance_center"] = ref_row["distance_center"]
                    data["distance_station"] = ref_row["distance_station"]
                else:
                    full_url = href if href.startswith("http") else base_domain + href
                    coords = get_coords(context, full_url)
                    if coords:
                        coords_cache[ota_id] = coords
                        if expedia_id:
                            coords_cache[expedia_id] = coords
                        data["distance_center"] = round(haversine_km(*coords, *DUOMO), 2)
                        data["distance_station"] = round(haversine_km(*coords, *CENTRALE), 2)
                        if ref_row is None and data["distance_center"] > MAX_KM_FROM_DUOMO:
                            continue

                if ref_row is not None:
                    if data["stars"] is None and ref_row["stars"] is not None:
                        data["stars"] = ref_row["stars"]
                    data["hotel_id"] = ref_row["hotel_id"]
                else:
                    data["hotel_id"] = len(hotels) + 1
                data["country_id"] = country_id
                data["richer_country"] = richer_country
                data["platform"] = "Hotels.com"
                data["extraction_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                hotels.append(data)
                badge_counter.update(badges)

                print(
                    f"[{data['hotel_id']}] {data['hotel_name']} | €{data['price']} | "
                    f"Stars:{data['stars']} | Rating:{data['rating']} ({data['n_reviews']} rev) | "
                    f"Dist:{data['distance_center']}km | Stn:{data['distance_station']}km | "
                    f"Bfast:{data['breakfast']}{' [' + data['_bf_txt'] + ']' if data['breakfast'] else ''} | "
                    f"Cancel:{data['free_cancel']}"
                )

            if ref_map is not None:
                print(f"[REF] Matched {len(hotels)}/{target_hotels} reference hotels (scanned {len(seen_ids)} unique cards)")

            if len(hotels) >= target_hotels:
                break
            if ref_map is not None and len(seen_ids) >= max_cards:
                print(f"[INFO] Reached --max-cards limit ({max_cards}) - stopping.")
                break

            # load more results: scroll, click the real "load more" button, wait until new cards appear
            if load_more(page):
                no_growth = 0
            else:
                no_growth += 1
                if no_growth >= 4:
                    print("[INFO] No more results are loading - stopping.")
                    break

        # stars missing on the cards -> take them from the site's star filter
        need = {h["ota_id"]: h for h in hotels if h["stars"] is None}
        if need:
            print(f"[INFO] {len(need)} hotel(s) have no star category on the card - reading it from the star filter ...")
            matched = 0
            for star in STAR_FILTERS:
                if not need:
                    break
                load_results(f"&star={star}")
                seen, no_growth = set(), 0
                for _ in range(60):
                    ids = listed_ota_ids(page)
                    new = ids - seen
                    seen |= ids
                    for oid in [o for o in new if o in need]:
                        need.pop(oid)["stars"] = star // 10
                        matched += 1
                    if not need:
                        break
                    if load_more(page):
                        no_growth = 0
                    else:
                        no_growth += 1
                        if no_growth >= 3:
                            break
                print(f"[INFO] star filter {star // 10}*: {len(seen)} hotels listed, {matched} of ours matched so far")
            if matched == 0:
                print("[WARN] The star filter did not work - 'stars' left blank. Check the filter by hand on the site.")

        context.close()

    if debug_f:
        debug_f.close()

    df = pd.DataFrame(hotels)[COLS] if hotels else pd.DataFrame(columns=COLS)
    if ref_map is not None and not df.empty:
        df = df.sort_values("hotel_id").reset_index(drop=True)
    fx_info = fx.info_frame()
    with pd.ExcelWriter(out_file) as xw:
        df.to_excel(xw, index=False, sheet_name="hotels")
        if not fx_info.empty:                      # exchange rate(s) used, for documentation
            fx_info.to_excel(xw, index=False, sheet_name="fx_info")
    print(f"\n[SUCCESS] Saved {len(df)} Milan hotels ({country.capitalize()}) to {out_file}!")
    if ref_map is not None:
        found_ids = set(df["ota_id"].astype(str)) if not df.empty else set()
        missing_ref = [ref_map[oid] for oid in ref_map if oid not in found_ids]
        print(f"          reference matched: {len(found_ids)} / {len(ref_map)} (missing: {len(missing_ref)})")
        if missing_ref and len(missing_ref) <= 20:
            print("          missing ref hotels: " + ", ".join(f"[{r['hotel_id']}] {r['hotel_name']}" for r in missing_ref))
    print(f"          price missing: {int(df['price'].isna().sum())} | stars missing: {int(df['stars'].isna().sum())} | "
          f"rating missing: {int(df['rating'].isna().sum())} | distance missing: {int(df['distance_center'].isna().sum())}")
    print(f"          breakfast=1: {int((df['breakfast'] == 1).sum())} | free_cancel=1: {int((df['free_cancel'] == 1).sum())}")
    if not fx_info.empty:
        print("          prices converted to EUR with: " +
              "; ".join(f"1 {r.currency} = {r.eur_per_1_unit:.6f} EUR" for r in fx_info.itertuples() if r.eur_per_1_unit))

    # help to check the free-cancellation wording of a new language
    if badge_counter:
        print("\n[CHECK] Badge texts shown on the cards ([x] = counted as free cancellation). "
              "If a 'fully refundable' badge shows [ ] add its wording to CANCEL_KEYWORDS:")
        for text, n in badge_counter.most_common(12):
            print(f"   [{'x' if is_free_cancel(text) else ' '}] {n:>4} x {text}")


def parse_fx(items):
    fx = {}
    for it in items or []:
        cur, _, rate = it.partition("=")
        fx[cur.strip().upper()] = float(rate)
    return fx


def main():
    ap = argparse.ArgumentParser(description="Hotels.com Milan scraper (one independent run per VPN country)")
    ap.add_argument("-c", "--country", required=True, type=str.lower, choices=list(COUNTRIES),
                    help="VPN country you are currently connected to")
    ap.add_argument("-n", "--hotels", type=int, default=100,
                    help="number of hotels to collect (default 100)")
    ap.add_argument("--fx", nargs="*", metavar="CUR=RATE",
                    help="OPTIONAL manual exchange rate (EUR per 1 unit), e.g. --fx HUF=0.0027 RON=0.20. "
                         "Without it the live ECB rate is downloaded automatically (built-in fallback if offline)")
    ap.add_argument("--ref", metavar="XLSX",
                    help="OPTIONAL reference Excel file (e.g. milan_italy.xlsx): scroll normal search results and "
                         "collect only those exact ota_ids, preserving their hotel_id (and filling static stars/"
                         "distances if absent on the card).")
    ap.add_argument("--max-cards", type=int, default=1000,
                    help="with --ref, max unique search cards to scan before stopping (default 1000)")
    ap.add_argument("--debug", action="store_true", help="save the raw text of every card to cards_<country>.txt")
    args = ap.parse_args()

    run_search_scraper(args.country, args.hotels, FxRates(parse_fx(args.fx)), args.debug,
                       ref_path=args.ref, max_cards=args.max_cards)


if __name__ == "__main__":
    main()