"""Build individual.csv and small_group.csv from public DFS rate filings.

The steps are to download the sources, match renewing plans, check their prices,
combine versions of each basic plan, and attach verified requested changes.
Each final row is one basic plan in one insurer, market, region and year.

DFS files use several layouts. The separate reading functions below handle
those layouts. Source-specific checks are explained in the README.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from io import BytesIO, TextIOWrapper
from pathlib import Path
from urllib.parse import unquote, urlsplit, urljoin
from urllib.request import urlopen
from zipfile import ZipFile
from csv import DictReader
import re
import time
import warnings

import openpyxl
import pandas as pd
import xlrd
from lxml import html
from pypdf import PdfReader

# Save the finished CSVs in the repository's data folder.
ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
# Change DOWNLOAD_DIR to choose where the reusable source downloads are stored.
DOWNLOAD_DIR = ROOT.parent / "ams595_downloads"
REGIONS = {1: "Albany", 2: "Buffalo", 3: "Mid-Hudson", 4: "New York",
           5: "Rochester", 6: "Syracuse", 7: "Utica", 8: "Long Island"}
RENEWAL_STATUSES = {"no change", "uniform mod", "uniform modification"}
CENT = Decimal("0.01")


# 1. Download files and read common cell formats.
def download(url):
    """Save each download once, then reuse it when the program runs again."""
    parts = urlsplit(url).path.split("/")
    path = DOWNLOAD_DIR / parts[-2] / unquote(parts[-1])
    if path.exists():
        return path.read_bytes()
    path.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(3):
        try:
            with urlopen(url, timeout=90) as response:
                content = response.read()
            path.write_bytes(content)
            return content
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2)


def clean(value):
    """Use an empty string for blank cells and remove extra spaces."""
    if value is None:
        return ""
    return " ".join(str(value).split())


def number(value):
    """Read a number, keeping missing values separate from zero."""
    try:
        amount = Decimal(clean(value).replace(",", "").replace("$", ""))
        if amount.is_finite():
            return amount
    except InvalidOperation:
        pass
    return None


def money(value):
    """Round positive premiums to cents, with half a cent rounded upward."""
    amount = number(value)
    if amount is not None and amount > 0:
        return amount.quantize(CENT, rounding=ROUND_HALF_UP)
    return None


def column(headers, pattern):
    """Find the one heading that matches the text pattern; stop if it is ambiguous."""
    matches = []
    for index, heading in enumerate(headers):
        if re.search(pattern, heading, re.I):
            matches.append(index)
    if len(matches) != 1:
        raise ValueError("Check the worksheet heading: " + pattern)
    return matches[0]



# 2. Find the official sources.
def discover_sources(years):
    """Find final exhibits, proposed rates, approved rates and application links."""
    portal = "https://myportal.dfs.ny.gov/web/prior-approval/"
    markets = {"IND": "individual", "SG": "small_group"}
    sources = []
    for year in years:
        exhibits_page = portal + f"{year}-final-exhibits"
        rates_page = portal + f"ind-and-sg-medical/additional-information-{year}"

        # Each row on the rates page describes one filing. Save its document links
        # and the published lowest and highest approved percentage changes.
        rate_tables = {}
        if year >= 2024:
            for row in html.fromstring(download(rates_page)).xpath("//tr"):
                cells = [" ".join(cell.text_content().split()) for cell in row.xpath("./td|./th")]
                if len(cells) < 11 or not re.fullmatch(r"[A-Z]{4}-\d{9}", cells[2]):
                    continue
                links = {}
                for link in row.xpath(".//a[@href]"):
                    label = link.text_content().strip().lower()
                    links[label] = urljoin(rates_page, link.get("href")).replace(" ", "%20")
                rate_tables[cells[2]] = {
                    "approved_url": links["approved rates"],
                    "proposed_url": links["proposed rates"],
                    "application_url": links["rate application"],
                    "approved_lowest_pct": float(cells[8].strip("%+")),
                    "approved_highest_pct": float(cells[9].strip("%+")),
                }
        # The final exhibits page gives the company, market and Excel archive.
        for row in html.fromstring(download(exhibits_page)).xpath("//tr"):
            cells = row.xpath("./td|./th")
            if len(cells) < 5:
                continue
            insurer, market, requested, approved = (" ".join(c.text_content().split()) for c in cells[:4])
            if market not in markets:
                continue
            href = cells[4].xpath(".//a/@href")[0]
            url = urljoin(exhibits_page, href).replace(" ", "%20")
            filing_id = re.search(r"[A-Z]{4}-\d{9}", url).group()
            source = {
                "year": year, "market": markets[market], "insurer": insurer,
                "filing_id": filing_id, "source_url": url,
                "requested_filing_change_pct": float(requested.strip("%+")),
                "approved_filing_change_pct": float(approved.strip("%+")),
            }
            if year >= 2024:
                source.update(rate_tables[filing_id])
            sources.append(source)
    return sources


def index_exhibit_prices(history, plans):
    """Store the distinct reported prices for each basic plan, region and year."""
    for plan in plans:
        for region, _, current, _ in plan["regions"]:
            if current is not None and current > 0:
                key = (plan["year"], plan["market"], plan["insurer_naic"], plan["plan_id"][:14], region)
                history[key].add(current)


def baseline_2023(sources, exhibit_history):
    """Store 2023 adult premiums to check the previous price for 2024 renewals."""
    prices = defaultdict(dict)
    for source in sources:
        source = dict(source, year=2023)
        plans = read_exhibit23(source, download(source["source_url"]))
        index_exhibit_prices(exhibit_history, plans)
        for plan in plans:
            for region, _, current, _ in plan["regions"]:
                if current is not None and current > 0:
                    key = (2023, source["market"], plan["plan_id"][:14], region)
                    premium = current.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    prices[key].setdefault(source["filing_id"], set()).add(premium)
    return prices


# 3. Read plan types and renewal status.
def anthem_plan_types(pdf_bytes):
    # Anthem's final 2027 small-group Exhibit 18 workbook is encrypted. The same
    # table is printed in its public application (PDF pages 2198 through 2315).
    # Read network type and renewal status from the PDF and prices from the rate file.
    pdf = PdfReader(BytesIO(pdf_bytes))
    plans = {}
    for page_number in range(2198, 2316):
        text = pdf.pages[page_number - 1].extract_text()
        # Each page lists the products, plan IDs and renewal statuses in plan order.
        types = re.findall(r"\b(EPO|HMO|PPO|POS)\s+(?:On|Off)\s+Exchange\b", text)
        ids = re.findall(r"\b\d{5}NY\d{7}\b", text)
        statuses = re.findall(r"Uniform\s+Mod|New\s+Plan|No\s+Change|Not\s+Offered", text)
        if not ids or len(types) != len(ids) or len(statuses) != len(ids):
            raise ValueError(f"Check the plan columns on Anthem application page {page_number}.")
        for plan_id, network, status in zip(ids, types, statuses):
            plans[plan_id] = {"product_type": network, "plan_status": " ".join(status.split())}
    if len(plans) != 2463:
        raise ValueError("Expected 2,463 distinct plans in Anthem's printed Exhibit 18.")
    return plans


def read_plan_types(source, zip_bytes):
    """Find each basic plan's network type and renewal status in Exhibit 18."""
    if source["filing_id"] == "AWLP-134943106":
        return anthem_plan_types(download(source["application_url"]))

    with ZipFile(BytesIO(zip_bytes)) as archive:
        files = [name for name in archive.namelist()
                 if re.search(r"(?<!\d)18(?!\d)", name.split("/")[-1])
                 and name.lower().endswith((".xlsm", ".xlsx"))
                 and not name.startswith("__MACOSX/")]
        if len(files) != 1:
            raise ValueError(f"Cannot identify Exhibit 18 in {source['filing_id']}.")
        sheet = pd.read_excel(BytesIO(archive.read(files[0])), sheet_name="18",
                              header=None, nrows=35, dtype=str, keep_default_na=False,
                              engine="openpyxl")

    # Each plan occupies one column. Field names are in column C (Python index 2).
    # Select the three rows we need, then organize them as one record per plan.
    fields = {}
    for _, row in sheet.iterrows():
        label = row.iloc[2].strip(" *").lower()
        if label.startswith("hios plan id"):
            fields["plan_id"] = row.iloc[4:]
        elif label == "plan type":
            fields["product_type"] = row.iloc[4:]
        elif label.startswith(f"{source['year']} plan status"):
            fields["plan_status"] = row.iloc[4:]
    table = pd.DataFrame(fields)
    for column in ["plan_id", "product_type", "plan_status"]:
        table[column] = table[column].str.strip()

    # Some filings include the two-character version suffix here. Remove it
    # to get the 14-character basic plan ID. Remove the QHDHP prefix from
    # network names so that QHDHP EPO is recorded as EPO, for example.
    table["plan_id"] = table["plan_id"].str.upper()
    table = table[table["plan_id"].str.fullmatch(r"\d{5}NY\d{7}(?:-?\d{2})?")].copy()
    table["plan_id"] = table["plan_id"].str[:14]
    table["product_type"] = table["product_type"].str.upper().str.removeprefix("QHDHP ")
    table["product_type"] = table["product_type"].replace("0", "")

    plans = {}
    for plan_id, group in table.groupby("plan_id"):
        # Leave a field blank if the filing gives conflicting values for one ID.
        values = {}
        for column in ["product_type", "plan_status"]:
            reported = group.loc[group[column] != "", column].unique()
            values[column] = reported[0] if len(reported) == 1 else ""
        plans[plan_id] = values
    return plans


# Read plan characteristics, regional premiums and March enrollment from Exhibit 23.


HIOS_PLAN = re.compile(r'\d{5}NY\d{7}(?:\d{2})?')
EXCHANGE_NAMES = {'on': 'On', 'off': 'Off', 'limited cost sharing': 'Limited Cost Sharing',
                  'zero cost sharing': 'Zero Cost Sharing'}


def read_exhibit23(source, zip_bytes):
    """Read every adult plan, including plans that enter or leave during the year."""
    year = int(source['year'])
    plans = []
    with ZipFile(BytesIO(zip_bytes)) as archive:
        names = [name for name in sorted(archive.namelist())
                 if name.lower().endswith(('.xlsm', '.xlsx'))
                 and re.search(r'(?<!\d)23(?!\d)', Path(name).name)]
        if not names:
            raise ValueError(f"Missing Exhibit 23 in {source['filing_id']}")
        for name in names:
            book = openpyxl.load_workbook(BytesIO(archive.read(name)), read_only=True, data_only=True)
            try:
                plans.extend(read_plan_sheet(source, year, name, book['23']))
            finally:
                book.close()
    return plans


def read_plan_sheet(source, year, name, sheet):
    """Read one Exhibit 23 sheet and keep its adult-plan rows."""
    rows = iter(sheet.values)
    next(rows)  # DFS uses row 2 for group titles and row 3 for column names.
    groups = [clean(value) for value in next(rows)]
    headers = [clean(value) for value in next(rows)]
    current_id = column(headers, 'Current HIOS')
    old_id = column(headers, 'Previous HIOS')
    metal = column(headers, 'Metal Level')
    exchange = column(headers, r'^\d+\.\s*Exchange')
    design = column(headers, 'Plan Type.*Standard')
    child_only = column(headers, 'Child.?Only Plan')
    naic = column(headers, 'NAIC Code')
    market = column(headers, r'^\d+\.\s*Market$')
    first_region = column(headers, rf'Region\s+1\s*[-–]\s*{year-3}\s+Rate\b')

    # Each of these blocks has eight columns, one per DFS rating region.
    # The survey counts everyone enrolled in March, including those who later leave.
    prior_rates = groups.index(f'{year-1} PREMIUM RATES')
    new_rates = groups.index(f'{year} PREMIUM RATES')
    enrollment = groups.index(f'{year-1} MEMBERS (per DFS Membership Survey)')
    for start in [prior_rates, new_rates, enrollment]:
        for region in REGIONS:
            if not re.match(rf'Region\s+{region}\b', headers[start + region - 1], re.I):
                raise ValueError(f'Unexpected region headings in {name}')

    plans = []
    for line, row in enumerate(rows, start=4):
        plan_id = clean(row[current_id]).upper().replace('-', '').replace(' ', '')
        if not HIOS_PLAN.fullmatch(plan_id) or clean(row[child_only]).lower() != 'no':
            continue
        reported_market = clean(row[market]).lower().replace(' ', '_')
        if reported_market and reported_market != source['market']:
            raise ValueError(f'Unexpected market in {name}, row {line}')
        regions = []
        for region in REGIONS:
            offset = region - 1
            regions.append((region, money(row[prior_rates + offset]),
                            money(row[new_rates + offset]), row[enrollment + offset]))
        traits = tuple(clean(value).lower() for value in row[metal:first_region])
        plans.append(dict(year=year, market=source['market'], insurer=source.get('insurer', ''),
                          filing_id=source['filing_id'], insurer_naic=clean(row[naic]), plan_id=plan_id,
                          previous_plan_id=clean(row[old_id]).upper().replace('-', '').replace(' ', ''),
                          metal_level=clean(row[metal]), plan_design=clean(row[design]),
                          exchange_csr=clean(row[exchange]), traits=traits, regions=regions,
                          source_workbook=name, source_row=line))
    return plans


def plan_history(plans):
    """Index the plan IDs, characteristics and premiums published in each year."""
    previous_ids = defaultdict(set)
    next_ids = defaultdict(set)
    offerings = set()
    history = defaultdict(set)
    for plan in plans:
        new_id, old_id = plan['plan_id'], plan['previous_plan_id']
        filing = plan['filing_id']
        if HIOS_PLAN.fullmatch(old_id):
            previous_ids[filing, new_id].add(old_id)
            next_ids[filing, old_id].add(new_id)
        for region, _, premium, _ in plan['regions']:
            if premium is not None:
                key = (plan['year'], plan['market'], plan['insurer_naic'], new_id, region)
                offerings.add(key)
                history[key + (plan['traits'],)].add((old_id, premium))
    return previous_ids, next_ids, offerings, history


def renewal_candidates(plans, types_by_filing):
    """Match a plan to its prior premium in the same region and coverage tier."""
    previous_ids, next_ids, offerings, history = plan_history(plans)
    candidates = []
    last_year = max(plan['year'] for plan in plans)
    for plan in plans:
        year, market, filing = plan['year'], plan['market'], plan['filing_id']
        current, previous = plan['plan_id'], plan['previous_plan_id']
        types = types_by_filing[filing]
        info = types.get(current[:14], {})  # Exhibit 18 uses the 14-character base ID.
        status = clean(info.get('plan_status')).lower()
        if status in {'new', 'new plan', 'not offered'}:
            continue
        if previous != current and status not in RENEWAL_STATUSES:
            continue
        changed = bool(previous and previous != current)
        if changed:
            paired = (len(previous_ids[filing, current]) == 1 and len(next_ids[filing, previous]) == 1)
            if not HIOS_PLAN.fullmatch(previous) or not paired:
                continue
            same_product = previous[:10] == current[:10]
            old_status = clean(types.get(previous[:14], {}).get('plan_status')).lower()

        # Keep the full set of reported characteristics while checking the source
        # records. Basic-plan versions are combined after the price checks.
        variant = plan['traits']
        for region, prior, new, members in plan['regions']:
            if prior is None or new is None:
                continue
            effective_previous, stale_id = previous, ''
            if changed:
                prefix = (year - 1, market, plan['insurer_naic'])
                old_offering = prefix + (previous, region)
                same_plan = prefix + (current, region, plan['traits'])
                # Some filings repeat an old previous-plan ID. Accept the current ID
                # as the predecessor only when last year's characteristics,
                # price and reported previous ID all confirm the match.
                if old_offering not in offerings and history.get(same_plan) == {(previous, prior)}:
                    effective_previous, stale_id = current, previous
                elif not same_product or old_status == 'not offered':
                    continue
            count = number(members)
            if count is None or count < 0 or count != int(count):
                count = ''  # A negative, fractional or missing count is unknown.
            else:
                count = int(count)
            exchange = plan['exchange_csr']
            candidates.append(dict(
                benefit_year=year, market=market, insurer=plan['insurer'], insurer_naic=plan['insurer_naic'],
                filing_id=filing, product_id=current[:10], plan_id=current, previous_plan_id=effective_previous,
                stale_reported_previous_id=stale_id, variant=variant, region_id=region, rating_region=REGIONS[region],
                metal_level=plan['metal_level'], product_type=info.get('product_type', ''), plan_status=status.title(),
                plan_design=plan['plan_design'], exchange_csr=EXCHANGE_NAMES.get(exchange.lower(), exchange),
                prior_members=count, prior_premium=str(prior), approved_premium=str(new),
                rate_change_pct=f'{100 * (new / prior - 1):.6f}', split='test' if year == last_year else 'train',
                source_workbook=plan['source_workbook'], source_row=plan['source_row']))
    return candidates


def build_candidates(plans, types_by_filing):
    """Remove repeated rows and exclude rows that disagree for the same plan key."""
    data = pd.DataFrame(renewal_candidates(plans, types_by_filing))
    values = [name for name in data.columns if name not in ['source_workbook', 'source_row']]
    data = data.drop_duplicates(subset=values)
    key = ['market', 'benefit_year', 'plan_id', 'region_id', 'variant']
    data = data.drop_duplicates(subset=key, keep=False).sort_values(key)
    return data.to_dict('records')


# 4. Check previous and approved premiums against separate price documents.
# A few DFS documents disagree. The named cases below need extra evidence
# for the same plan, region, single-adult coverage and January effective date.
FIDELIS_2026 = "CECO-134513476"
FIDELIS_2027 = "CECO-134948674"
METROPLUS_2026 = "MPHP-134514244"
CHECK_2027 = {"MPHP-134940701", "UHLC-134947087", "UHLC-134947070"}
CMS_2026 = "https://www.cms.gov/files/zip/newyorksbepuf2026.zip"




def read_price_sheet(rows, year, excel_date_system, prices, check_issuer=False, issuer_aliases=None):
    """Read January single-adult prices and check the insurer when requested."""
    january = date(year, 1, 1)
    effective = method = issuer = None
    columns = {}
    for row in rows:
        if not row:
            continue
        first = str(row[0]).strip()
        label = first.lower().rstrip("*")
        if label == "hios issuer id":
            issuer = clean(row[1] if len(row) > 1 else None).removesuffix(".0")
        elif label == "rate effective date":
            # Older .xls workbooks store the date as a number.
            value = row[1] if len(row) > 1 else None
            if value is None or value == "":
                break
            if isinstance(value, (int, float)):
                value = xlrd.xldate_as_datetime(value, excel_date_system)
            effective = pd.to_datetime(value, errors="coerce").date()
            if effective != january:
                break
        elif label == "rating method":
            method = clean(row[1] if len(row) > 1 else None).lower()
        elif label == "plan id":
            columns = {str(name).strip().lower().rstrip("*"): i for i, name in enumerate(row)}
        elif columns and effective == january and re.fullmatch(r"\d{5}NY\d{7}", first):
            allowed = {issuer} | set((issuer_aliases or {}).get(issuer, []))
            if check_issuer and first[:5] not in allowed:
                continue
            age = str(row[columns["age"]]).strip()
            if method != "family-tier rates" and not (method == "age-based rates" and age in ("40", "40.0")):
                continue
            if len(row) <= columns["individual rate"]:
                continue
            region = re.fullmatch(r"(?:rating\s*area\s*)?([1-8])", str(row[columns["rating area id"]]).strip(), re.I)
            price = money(row[columns["individual rate"]])
            if region and price is not None:
                prices[first, int(region[1])].add(price)


def read_rate_template(content, year, check_issuer=False, issuer_aliases=None):
    """Read one DFS Approved Rates or Proposed Rates file, including zipped workbooks."""
    prices = defaultdict(set)
    if content.startswith(bytes.fromhex("D0CF11E0A1B11AE1")):  # Excel .xls
        workbook = xlrd.open_workbook(file_contents=content, on_demand=True, ragged_rows=True)
        for title in workbook.sheet_names():
            if check_issuer or "rate table" in title.lower():
                sheet = workbook.sheet_by_name(title)
                rows = (sheet.row_values(i, 0, 15) for i in range(sheet.nrows))
                read_price_sheet(rows, year, workbook.datemode, prices, check_issuer, issuer_aliases)
                workbook.unload_sheet(title)
        workbook.release_resources()
    else:
        with ZipFile(BytesIO(content)) as archive:
            if "xl/workbook.xml" in archive.namelist():  # Excel .xlsx or .xlsm
                workbook = openpyxl.load_workbook(BytesIO(content), read_only=True, data_only=True)
                for title in workbook.sheetnames:
                    if check_issuer or "rate table" in title.lower():
                        rows = workbook[title].iter_rows(values_only=True, max_col=15)
                        read_price_sheet(rows, year, int(workbook.epoch.year == 1904), prices, check_issuer, issuer_aliases)
                workbook.close()
            else:  # DFS sometimes bundles several workbooks in a single download.
                for name in archive.namelist():
                    if (name.lower().endswith((".xls", ".xlsx", ".xlsm", ".zip"))
                            and "__MACOSX/" not in name and not name.split("/")[-1].startswith((".", "~"))):
                        for key, amounts in read_rate_template(archive.read(name), year, check_issuer, issuer_aliases).items():
                            prices[key].update(amounts)
    return prices


def cms_confirmation_prices():
    """Read the published 2026 New York rates for Fidelis and MetroPlus."""
    prices = defaultdict(set)
    with ZipFile(BytesIO(download(CMS_2026))) as archive:
        filename = next(n for n in archive.namelist() if re.fullmatch(r"NYRates\d+\.csv", n))
        with archive.open(filename) as raw:
            for row in DictReader(TextIOWrapper(raw, encoding="utf-8-sig")):
                if (row["BUSINESS YEAR"] != "2026" or row["STATE CODE"] != "NY"
                        or row["ISSUER ID"] not in {"25303", "11177"} or row["AGE"] not in ("", "40")
                        or row["RATE EFFECTIVE DATE"] != "2026-01-01" or row["RATE EXPIRATION"] != "2026-12-31"):
                    continue
                region = re.fullmatch(r"Rating Area ([1-8])", row["RATING AREA ID"])
                price = money(row["INDIVIDUAL RATE"])
                if region and price is not None:
                    prices[row["PLAN ID"], int(region[1])].add(price)
    return prices


def only_price(amounts):
    """Return the price only when the set contains exactly one distinct amount."""
    return next(iter(amounts)) if len(amounts) == 1 else None


def prices_agree(a, b):
    """Allow a one-cent rounding difference when comparing two reported prices."""
    return a is not None and b is not None and abs(a - b) <= CENT


def verify_renewals(rows, sources, prior_prices):
    """Verify the previous and approved premiums used in each renewal change."""
    approved, proposed, ranges = {}, {}, {}
    for source in sources:
        year, market, filing = int(source["year"]), source["market"], source["filing_id"]
        content = download(source["approved_url"])
        approved[filing] = read_rate_template(content, year)
        for (plan, region), amounts in approved[filing].items():
            prior_prices.setdefault((year, market, plan, region), {})[filing] = amounts
        if filing == FIDELIS_2026 or filing in CHECK_2027:
            request = download(source["proposed_url"])
            proposed[filing] = read_rate_template(request, year)
            if filing == FIDELIS_2026 and content != request:
                raise ValueError("Recheck the 2026 Fidelis correction: the DFS downloads have changed.")
        if filing in CHECK_2027:
            ranges[filing] = (Decimal(str(source["approved_lowest_pct"])), Decimal(str(source["approved_highest_pct"])))
    cms = cms_confirmation_prices()

    # Compare prices reported in neighboring years. A later training year can
    # confirm an earlier price. The 2027 test records are excluded from that
    # later-year check when deciding which training records to keep.
    current_by_year, previous_in_training, variants = defaultdict(set), defaultdict(set), defaultdict(set)
    for row in rows:
        year, market, region = int(row["benefit_year"]), row["market"], int(row["region_id"])
        plan = row["plan_id"]
        previous_plan = row["previous_plan_id"] or plan
        price = money(row["approved_premium"])
        current_by_year[year, market, plan, region].add(price)
        variants[row["filing_id"], plan[:14], region].add(price)
        if row["split"] == "train":
            previous_in_training[year-1, market, previous_plan, region].add(money(row["prior_premium"]))

    verified = []
    for row in rows:
        year, market, region = int(row["benefit_year"]), row["market"], int(row["region_id"])
        filing, plan = row["filing_id"], row["plan_id"]
        current_key = (plan[:14], region)
        previous_key = ((row["previous_plan_id"] or plan)[:14], region)
        old_filings = prior_prices.get((year-1, market, *previous_key), {})
        old = only_price({price for amounts in old_filings.values() for price in amounts})
        new = only_price(approved[filing].get(current_key, set()))
        if old is None or new is None:
            continue
        old_filing = "|".join(sorted(old_filings))
        exhibit_old, exhibit_new = money(row["prior_premium"]), money(row["approved_premium"])
        old_matches, new_matches = prices_agree(old, exhibit_old), prices_agree(new, exhibit_new)
        evidence = "prior_final_exhibit_and_current_template" if year == 2024 else "both_templates"
        stable = row["previous_plan_id"] in ("", plan)

        # The two 2026 Fidelis downloads have identical bytes despite a lower
        # approved increase. Use the final exhibit amount when CMS confirms it.
        if (filing == FIDELIS_2026 and old_matches and not new_matches
                and cms.get(current_key) == {exhibit_new} and proposed[filing].get(current_key) == {new}):
            new, new_matches, evidence = exhibit_new, True, "cms_verified_current"
        elif (filing == FIDELIS_2027 and new_matches and not old_matches and old_filing == FIDELIS_2026
                and cms.get(previous_key) == {exhibit_old} and proposed[old_filing].get(previous_key) == {old}):
            old, old_matches, evidence = exhibit_old, True, "cms_verified_prior"
        elif filing == METROPLUS_2026 and old_matches and not new_matches and cms.get(current_key) == {new}:
            new_matches, evidence = True, "both_templates_cms_confirmed_current"
        elif filing in CHECK_2027 and old_matches and not new_matches:
            # For these three filings, accept the approved rate file when the
            # plan continues, all its versions agree, and the change falls
            # within the range published by DFS.
            requested = only_price(proposed[filing].get(current_key, set()))
            continuing = row["plan_status"].lower().strip() in ("no change", "uniform mod", "uniform modification")
            low, high = ranges[filing]
            change = 100 * (new / old - 1)
            if (plan == row["previous_plan_id"] and continuing and requested is not None and requested != new
                    and variants[filing, *current_key] == {exhibit_new}
                    and low - Decimal("0.05") <= change <= high + Decimal("0.05")):
                new_matches, evidence = True, "both_templates_filing_confirmed_current"
        elif stable and new_matches and not old_matches:
            earlier = only_price(current_by_year.get((year-1, market, plan, region), set()))
            if prices_agree(earlier, old):
                old_matches, evidence = True, evidence + "_corrected_prior"
        elif stable and old_matches and not new_matches and row["split"] == "train":
            later = only_price(previous_in_training.get((year, market, plan, region), set()))
            if prices_agree(later, new):
                new_matches, evidence = True, evidence + "_corrected_current"

        if old_matches and new_matches:
            verified.append(dict(row, prior_premium=str(old), approved_premium=str(new),
                                 rate_change_pct=f"{100 * (new / old - 1):.6f}",
                                 prior_rate_filing_id=old_filing, rate_validation=evidence))
    return verified


# 5. Combine versions after checking their premiums individually.
def merge_plan_versions(data):
    """Keep one row per basic plan, insurer, market, region and benefit year."""
    data = data.copy()
    version_key = ["market", "insurer_naic", "plan_id", "rating_region", "benefit_year"]
    assert not data.duplicated(version_key).any(), "A version would be counted twice."
    assert data["plan_id"].str.fullmatch(r"\d{5}NY\d{9}").all()
    data["plan_id"] = data["plan_id"].str[:14]
    for column in ["prior_members", "prior_premium", "approved_premium", "rate_change_pct"]:
        data[column] = pd.to_numeric(data[column], errors="coerce")

    key = ["market", "insurer_naic", "plan_id", "rating_region", "benefit_year"]
    shared = ["filing_id", "insurer", "metal_level", "product_type", "plan_design",
              "prior_premium", "approved_premium", "rate_change_pct"]
    combined = []
    conflicts = 0
    for group_key, versions in data.groupby(key, sort=True, dropna=False):
        row = dict(zip(key, group_key))
        # Sum enrollment only when every version has a reported count.
        # Otherwise leave the total missing. Reported zeros stay zero.
        members = versions["prior_members"]
        row["prior_members"] = members.sum() if members.notna().all() else float("nan")

        for column in shared:
            values = versions[column].replace("", pd.NA).dropna().unique()
            if len(values) == 1:
                row[column] = values[0]  # The only distinct reported value.
            else:
                row[column] = float("nan")
                if len(values) > 1:
                    conflicts += 1
                    print("Conflicting", column, "left missing:", group_key, list(values))
        combined.append(row)

    result = pd.DataFrame(combined)
    # Nullable integers write known counts as integers and unknown counts as blanks.
    result["prior_members"] = result["prior_members"].astype("Int64")
    assert not result.duplicated(key).any()
    print("Combined", len(data), "version rows into", len(result), "basic-plan observations.")
    print("Shared-field conflicts left missing:", conflicts)
    return result


# 6. Match the insurer's proposed premiums before exporting either market.
def fidelis_requested_confirmation(application_content):
    """Confirm the Fidelis 2026 proposed prices using its original application."""
    pdf = PdfReader(BytesIO(application_content))
    if len(pdf.pages) < 171:
        return {}
    cover = pdf.pages[0].extract_text()
    company = pdf.pages[1].extract_text()
    submitted = re.search(r"Date Submitted:\s*(\d{2})/(\d{2})/(\d{4})", cover)
    generated = re.search(r"Generated\s+(\d{2})/(\d{2})/(\d{4})", cover)
    if not submitted or not generated:
        return {}
    submitted_date = date(int(submitted[3]), int(submitted[1]), int(submitted[2]))
    generated_date = date(int(generated[3]), int(generated[1]), int(generated[2]))
    # Check the dates and status printed on the application itself. They show
    # that the document was submitted and generated before DFS announced
    # the 2026 decisions on August 29, 2025.
    if not (submitted_date == date(2025, 5, 15)
            and generated_date == date(2025, 5, 28)
            and submitted_date <= generated_date < date(2025, 8, 29)
            and "CECO-134513476" in cover
            and "SERFF Status: Assigned" in cover
            and "Individual Exchange - 2026 Rate Filing" in cover
            and "CoCode: 16352" in company
            and "Market Type: Individual" in company):
        return {}

    prices = defaultdict(set)
    # PDF page 43 contains the original family-tier table. Page 171 repeats it.
    # Both include the 14-character plan ID, numeric rating area and Individual Rate.
    for page_number in [43, 171]:
        text = pdf.pages[page_number - 1].extract_text()
        if not all(label in text for label in [
            "HIOS Issuer ID* 25303", "Rate Effective Date* 1/1/2026",
            "Rate Expiration Date* 12/31/2026", "Rating Method* Family-Tier Rates",
            "Plan ID* Rating Area ID* Individual Rate*"
        ]):
            return {}
        rows = re.findall(
            r"(?m)^(25303NY\d{7})\s+Rating Area ([1-8])\s+([\d,]+\.\d{2})"
            r"(?:\s+[\d,]+\.\d{2}){7}\s*$", text
        )
        if len(rows) != 124:
            return {}
        for plan, region, value in rows:
            price = Decimal(value.replace(",", ""))
            if price <= 0:
                return {}
            prices[plan, int(region)].add(price)
    return prices


def cdphp_2024_requested_prices(pdf_bytes):
    """Use the CDPHP application to identify first-quarter proposed prices."""
    pdf = PdfReader(BytesIO(pdf_bytes))
    if len(pdf.pages) < 152:
        return {}
    cover = " ".join(pdf.pages[0].extract_text().split())
    required = ["SERFF Tr Num: CAPD-133641927", "Date Submitted: 05/10/2023",
                "SERFF Status: Pending State Action", "Generated 05/22/2023",
                "Effective Date Requested: 01/01/2024"]
    if not all(value in cover for value in required):
        return {}
    instructions = " ".join(pdf.pages[112].extract_text().split())
    required = ["SUMMARY OF REQUESTED 2024 PREMIUM RATES", "NAIC Code: 95491",
                "Market Segment: Small Group",
                "First Quarter 2021 - 2024 for Small Group (Employee only)"]
    if (not all(value in instructions for value in required)
            or "Single Quarter 1 rate" not in clean(pdf.pages[151].extract_text())):
        return {}

    prices = defaultdict(set)
    # Plan IDs and prices are printed on different pages of Exhibit 23.
    # Match their vertical page positions so blank rows keep their place.
    for id_page, rate_page, expected_ids in [(114, 122, 113), (115, 123, 23)]:
        ids = {}

        # pypdf calls these functions for each piece of text on the page.
        # position[4] and position[5] give its horizontal and vertical locations.
        def read_id(text, matrix, position, font, size):
            value = text.strip()
            if 149 < position[4] < 178 and re.fullmatch(r"94788NY\d{9}", value):
                ids[round(position[5], 2)] = value[:14]

        pdf.pages[id_page - 1].extract_text(visitor_text=read_id)
        if len(ids) != expected_ids:
            return {}

        def read_price(text, matrix, position, font, size):
            value = text.strip()
            y = round(position[5], 2)
            if y not in ids or not re.fullmatch(r"\d+\.\d{2}", value):
                return
            for region, left, right in [(1, 50, 75), (3, 100, 125),
                                        (6, 175, 200), (7, 200, 225)]:
                if left < position[4] < right:
                    prices[ids[y], region].add(Decimal(value))

        pdf.pages[rate_page - 1].extract_text(visitor_text=read_price)

    if len(prices) != 256 or not all(len(values) == 1 for values in prices.values()):
        return {}
    return prices


def highmark_2024_issuer_aliases(application_content):
    """Check the insurer and HIOS codes in Highmark's original application."""
    pdf = PdfReader(BytesIO(application_content))
    if len(pdf.pages) < 88:
        return {}
    cover = clean(pdf.pages[0].extract_text())
    if not all(value in cover for value in [
        "SERFF Tr Num: HLTH-133667407", "Date Submitted: 05/10/2023",
        "SERFF Status: Pending Industry Response", "Generated 05/22/2023",
        "Effective Date Requested: 01/01/2024", "Small Group 2024 ACA"
    ]):
        return {}
    if ("CoCode: 55204" in clean(pdf.pages[1].extract_text())
            and "Issuer HIOS ID: 49526" in clean(pdf.pages[75].extract_text())
            and "Issuer HIOS ID: 36346" in clean(pdf.pages[87].extract_text())):
        return {"55204": {"36346", "49526"}}
    return {}


def filing_requests(sources, naics_by_filing, exhibit_history):
    """Read proposed rates and calculate the request average for each filing."""
    prices = {}
    statuses = {}
    filing_means = {}
    for source in sources:
        filing, year, market = source["filing_id"], source["year"], source["market"]
        # Exhibit 23 supplies the legal insurer code for this filing.
        # Require exactly one code and a proposed-rate link for this filing ID.
        naics = naics_by_filing[filing]
        if len(naics) != 1 or filing not in source["proposed_url"]:
            print("Unverified proposed-rate filing identity:", filing)
            continue
        naic = next(iter(naics))
        prefix = (filing, market, naic, year)
        print("Reading proposed rates:", year, market, filing)
        content = download(source["proposed_url"])
        aliases = {}
        if filing == "HLTH-133667407" and market == "small_group" and year == 2024 and naic == "55204":
            aliases = highmark_2024_issuer_aliases(download(source["application_url"]))
        proposed = read_rate_template(content, year, check_issuer=True, issuer_aliases=aliases)

        confirmation = None
        if filing == FIDELIS_2026:
            confirmation = fidelis_requested_confirmation(download(source["application_url"]))
        elif filing == "CAPD-133641927" and market == "small_group" and year == 2024 and naic == "95491":
            confirmation = cdphp_2024_requested_prices(download(source["application_url"]))

        changes = []
        for (plan, region), amounts in proposed.items():
            key = prefix + (plan, region)
            price = only_price(amounts)
            if confirmation is not None:
                # For the named source problems, require a single price confirmed
                # by the original application and present in the proposed workbook.
                price = only_price(confirmation.get((plan, region), set()))
                if price is None or price not in amounts:
                    statuses[key] = "unverified"
                    continue
            if price is None:
                statuses[key] = "conflicting"
            else:
                prices[key] = price
                statuses[key] = "verified"
                # Add one requested change per basic plan and region. Use a single
                # matching price from last year's final Exhibit 23 as the denominator.
                old_key = (year - 1, market, naic, plan, region)
                previous = only_price(exhibit_history.get(old_key, set()))
                if previous is not None:
                    changes.append(100 * (price / previous - 1))

        if changes:
            filing_means[prefix] = float(sum(changes) / len(changes))
        else:
            # If no prior prices match, use the filing's published requested
            # percentage for this filing average. It does not fill a missing
            # plan-level request. No retained filing currently needs this option.
            filing_means[prefix] = source["requested_filing_change_pct"]
            print("No same-ID prior prices; using the filing's requested action:", filing)
    return prices, statuses, filing_means


def add_requested_changes(data, prices, statuses, filing_means, sources):
    """Attach the verified plan request and its filing's request average."""
    # Check whether DFS posted the same file for different requested and
    # approved actions. Such a file needs separate evidence of the request.
    # The filing means were calculated earlier from proposed and prior prices.
    unverified_filings = set()
    for source in sources:
        filing = source["filing_id"]
        if (filing != FIDELIS_2026
                and source["requested_filing_change_pct"] != source["approved_filing_change_pct"]
                and download(source["proposed_url"]) == download(source["approved_url"])):
            print("Unverified identical proposed/approved downloads:", filing)
            unverified_filings.add(filing)

    regions = {name: number for number, name in REGIONS.items()}
    records = []
    for row in data.to_dict("records"):
        key = (row["filing_id"], row["market"], str(row["insurer_naic"]),
               row["benefit_year"], row["plan_id"], regions[row["rating_region"]])
        proposed = prices.get(key)
        prior = money(row["prior_premium"])
        row["requested_status"] = statuses.get(key, "missing_or_unverified")
        row["proposed_premium"] = float("nan")
        row["requested_rate_change_pct"] = float("nan")
        row["filing_mean_requested_pct"] = filing_means.get(key[:4], float("nan"))
        if row["filing_id"] in unverified_filings:
            row["requested_status"] = "unverified"
        elif proposed is not None and prior is not None:
            row["proposed_premium"] = float(proposed)
            row["requested_rate_change_pct"] = float(f"{100 * (proposed / prior - 1):.6f}")
        records.append(row)
    return pd.DataFrame(records)


# 7. Run the steps and save one table for each market.
def main():
    # These formatting warnings do not affect the cell values read below.
    warnings.filterwarnings(
        "ignore", message=".*(Conditional Formatting|Data Validation) extension is not supported.*",
        module="openpyxl"
    )
    sources = discover_sources(range(2024, 2028))
    print("Found", len(sources), "final rate filings for 2024–2027.")

    # Find 2023 premiums on the DFS website to check 2024 renewal prices.
    baseline_sources = discover_sources([2023])
    exhibit_history = defaultdict(set)
    prior_prices = baseline_2023(baseline_sources, exhibit_history)

    plans = []
    types_by_filing = {}
    naics_by_filing = {}
    for index, source in enumerate(sources, start=1):
        print("Reading filing", index, "of", len(sources), source["filing_id"])
        archive = download(source["source_url"])
        filing_plans = read_exhibit23(source, archive)
        plans.extend(filing_plans)
        naics_by_filing[source["filing_id"]] = {plan["insurer_naic"] for plan in filing_plans if plan["insurer_naic"]}
        index_exhibit_prices(exhibit_history, filing_plans)
        types_by_filing[source["filing_id"]] = read_plan_types(source, archive)

    # Calculate each filing's average request before using current approvals
    # to select the final rows. All comparable submitted prices can contribute.
    prices, statuses, filing_means = filing_requests(sources, naics_by_filing, exhibit_history)
    candidates = build_candidates(plans, types_by_filing)
    print("Checking both premiums for", len(candidates), "possible renewals.")
    verified = verify_renewals(candidates, sources, prior_prices)
    data = pd.DataFrame(verified)

    # Check that verified records have positive prices, unique keys
    # and the correct approved percentage change.
    if data.empty:
        raise ValueError("No verified renewals were found. Check the source files.")
    key = ["market", "benefit_year", "plan_id", "variant", "region_id"]
    assert not data.duplicated(key).any()
    old_price = data["prior_premium"].astype(float)
    new_price = data["approved_premium"].astype(float)
    assert (old_price > 0).all() and (new_price > 0).all()
    calculated_change = 100 * (new_price / old_price - 1)
    assert ((data["rate_change_pct"].astype(float) - calculated_change).abs() < 0.000001).all()

    # Combine versions of a basic plan within the same insurer, market, region and year.
    data = merge_plan_versions(data)
    key = ["market", "insurer_naic", "plan_id", "rating_region", "benefit_year"]
    complete_prices = data[["prior_premium", "approved_premium", "rate_change_pct"]].notna().all(axis=1)
    checked = data[complete_prices]
    calculated_change = 100 * (checked["approved_premium"] / checked["prior_premium"] - 1)
    assert ((checked["rate_change_pct"] - calculated_change).abs() < 0.000001).all()

    data = add_requested_changes(data, prices, statuses, filing_means, sources)
    coverage = data.groupby(["market", "benefit_year"]).agg(
        before=("plan_id", "size"), retained=("requested_rate_change_pct", "count")
    )
    coverage["dropped"] = coverage["before"] - coverage["retained"]
    print("Requested-rate coverage by market and year:")
    print(coverage[["before", "dropped", "retained"]].to_string())
    print("Requested-rate verification:")
    print(data.groupby(["market", "benefit_year", "requested_status"]).size().to_string())

    # Keep verified requests in every year, including a request of exactly 0%.
    data = data[data["requested_rate_change_pct"].notna()].copy()
    assert data["requested_status"].eq("verified").all()
    assert data[["filing_id", "filing_mean_requested_pct"]].notna().all().all()
    assert data.groupby("filing_id")["filing_mean_requested_pct"].nunique().eq(1).all()
    assert not data.duplicated(key).any()
    calculated_request = 100 * (data["proposed_premium"] / data["prior_premium"] - 1)
    assert ((data["requested_rate_change_pct"] - calculated_request).abs() < 0.000001).all()

    # Export one row per basic plan with the fields used for exploration and modeling.
    columns = [
        "benefit_year", "insurer", "insurer_naic", "plan_id", "rating_region",
        "metal_level", "product_type", "plan_design",
        "prior_members", "prior_premium", "requested_rate_change_pct", "rate_change_pct",
        "filing_id", "filing_mean_requested_pct"
    ]
    DATA_DIR.mkdir(exist_ok=True)
    for market in ["individual", "small_group"]:
        table = data[data["market"] == market].sort_values(key)
        assert not table.duplicated(key).any()
        table[columns].to_csv(DATA_DIR / (market + ".csv"), index=False)
        print(market, "saved:", len(table), "rows")
        print(table.groupby("benefit_year").size())
    print("Excluded", len(candidates) - len(verified), "unresolved price comparisons.")


if __name__ == "__main__":
    main()

