# New York health insurance premium renewals

AMS595 group project at Stony Brook University.

We use multiple linear regression to predict the percentage change in the approved premium when a health insurance plan renews. We build one model for the individual market and another for the small-group market.

## Files

| File | Contents |
|---|---|
| `prepare_data.py` | Downloads the public filings, reads the plans, matches renewals, checks premiums and saves the two datasets. |
| `data/individual.csv` | 14,452 individual-market observations. |
| `data/small_group.csv` | 86,889 small-group observations. |

The script uses ordinary functions, loops, dictionaries, regular expressions and pandas. Its numbered sections follow the order of the work. The file-reading helpers handle differences between the public ZIP, Excel and PDF files.

## Outcome and predictors

One row represents a renewing adult plan in one rating region for one transition between benefit years. The premium is the monthly price before subsidies for single-adult coverage. Small-group comparisons use the single-subscriber rate for first-quarter renewals in both years.

The outcome is

```python
rate_change_pct = 100 * (new_approved_premium - prior_premium) / prior_premium
```

For example, $500 increasing to $550 gives an outcome of 10, meaning a 10% increase. Negative values mean a premium reduction.

| Column | Meaning and use |
|---|---|
| `rate_change_pct` | Outcome, expressed as a percentage. |
| `prior_premium` | Previous year's comparable monthly premium in dollars. |
| `prior_members` | Enrollment in that plan and region in March before the new rate decision. Blank means missing; zero means reported zero enrollment. |
| `rating_region` | New York rating region. Treat it as categorical. |
| `metal_level` | Bronze, Silver, Gold, Platinum or catastrophic coverage. Treat it as categorical. |
| `product_type` | Network arrangement such as HMO, EPO, PPO or POS. |
| `plan_design` | Standard or nonstandard plan design. |
| `exchange_csr` | Filed exchange and cost-sharing category. A possible additional predictor. |
| `insurer` | Company name, included to make the records easy to read. |
| `insurer_naic` | Legal insurer identifier. Use it as a category when including company in the regression. It groups the same insurer across company name changes. |
| `plan_id` | Full HIOS plan identifier, used to identify and match plans. Keep it out of the predictors. |
| `benefit_year` | Year of the new premium. Use it to split training from testing. Keep it out of the predictors. |

The new approved premium is used inside the script to calculate and check the outcome. It is omitted from the final CSVs because using it as a predictor would reveal the outcome.

The script finds the 31 historical filings on the DFS 2023 final-exhibits page. It uses their premiums to check the starting prices for 2024 renewals.

## Training and testing

| Market | Training, 2024–2026 | Testing, 2027 |
|---|---:|---:|
| Individual | 10,809 | 3,643 |
| Small group | 64,157 | 22,732 |

Year is excluded from the predictors. We assume the relationship between plan characteristics and renewal changes is reasonably stable over these recent years. The 2027 test evaluates that assumption.

For example, load and split the individual data with

```python
import pandas as pd

data = pd.read_csv("data/individual.csv", dtype={"insurer_naic": str})
train = data[data["benefit_year"] < 2027]
test = data[data["benefit_year"] == 2027]

predictors = [
    "prior_premium", "prior_members", "rating_region",
    "metal_level", "product_type", "plan_design", "insurer_naic"
]
X_train = train[predictors]
y_train = train["rate_change_pct"]
```

The categorical columns need encoding before fitting a regression. Fit encoding and missing-value treatment using training data. Prior enrollment is missing in 5.4% of individual rows and 21.0% of small-group rows. The extraction script preserves these blanks.

Compare each regression's mean absolute error with a model that predicts its market's average training outcome. For a test on unfamiliar insurers, keep all rows from each insurer together and omit insurer identity from that version of the model.

## Running the extraction

The two CSVs are ready to use. To rebuild them, use Python 3.11 or later and install the packages below once.

```bash
python -m pip install pandas openpyxl xlrd lxml pypdf
```

Run this command from the repository folder. It creates the data folder if needed and writes `data/individual.csv` and `data/small_group.csv`. Running it again replaces those two files.

```bash
python prepare_data.py
```

The script prints progress and the counts by market and year. Downloads are saved in a neighboring folder called `ams595_downloads` and reused on later runs. Change `DOWNLOAD_DIR` near the beginning of the script to choose another location. A first run downloads several hundred megabytes and can take several minutes.

A `requirements.txt` file is optional. It lists external Python packages and can specify their versions, allowing `pip install -r requirements.txt` to install them together. This repository keeps the installation command here. Python's ZIP, file, date and decimal tools are part of its standard library.

## Data sources

The New York Department of Financial Services (DFS) publishes the final exhibits and approved rate files. Exhibit 18 provides plan type and renewal status. Exhibit 23 provides the plan IDs, metal levels, regional premiums and March enrollment. Separate approved-rate files are used to check the prices.

| Benefit year | Final exhibits | Approved rates and filing information |
|---|---|---|
| 2023 | [Final exhibits](https://myportal.dfs.ny.gov/web/prior-approval/2023-final-exhibits) | Starting premiums for the 2024 renewals |
| 2024 | [Final exhibits](https://myportal.dfs.ny.gov/web/prior-approval/2024-final-exhibits) | [Filing information](https://myportal.dfs.ny.gov/web/prior-approval/ind-and-sg-medical/additional-information-2024) |
| 2025 | [Final exhibits](https://myportal.dfs.ny.gov/web/prior-approval/2025-final-exhibits) | [Filing information](https://myportal.dfs.ny.gov/web/prior-approval/ind-and-sg-medical/additional-information-2025) |
| 2026 | [Final exhibits](https://myportal.dfs.ny.gov/web/prior-approval/2026-final-exhibits) | [Filing information](https://myportal.dfs.ny.gov/web/prior-approval/ind-and-sg-medical/additional-information-2026) |
| 2027 | [Final exhibits](https://myportal.dfs.ny.gov/web/prior-approval/2027-final-exhibits) | [Filing information](https://myportal.dfs.ny.gov/web/prior-approval/ind-and-sg-medical/additional-information-2027) |

DFS's instructions explain the fields and premium basis. CMS publishes an independent New York marketplace dataset used to resolve the specific 2026 price discrepancies below. [DFS filing instructions](https://www.dfs.ny.gov/system/files/documents/2025/04/2026-instruct-filing-premium-rates.pdf) · [CMS public-use data](https://www.cms.gov/marketplace/resources/data/state-based-public-use-files) · [CMS 2026 New York file](https://www.cms.gov/files/zip/newyorksbepuf2026.zip)

## Cleaning and source issues

The script keeps continuing adult plans with positive premiums in both years. It excludes new plans, child-only plans and uncertain replacements. It removes exact duplicates and excludes conflicting duplicate records. The approved-price check allows a one-cent rounding difference.

A few source issues require explicit handling in the script.

- Some filings repeat an old predecessor ID. A correction requires evidence that the exact plan, region, characteristics and premium existed in the previous year. These checks corrected 248 prior-ID matches.
- The 2026 Fidelis files posted as proposed and approved were identical, despite different requested and approved increases. CMS confirms the final-exhibit premiums used for 453 outcomes in 2026 and 360 prior premiums in 2027.
- CMS confirms 28 MetroPlus prices for 2026. Three 2027 MetroPlus/UHC filings have small exhibit/template differences resolved using the approved template, unchanged plan IDs, variant consistency and the published DFS approval range.
- Anthem's 2027 small-group Exhibit 18 workbook is encrypted. The script reads plan type and status from the same exhibit printed in its public application. Premiums come from the approved-rate file.
- Other price corrections require agreement with an adjacent filing. A 2027 filing is never used to correct a training-year row.

Of 101,705 candidate plan-region renewals, 101,341 pass the price checks and 364 remain unresolved. The retained data represents 103 of 106 filings across 2024–2027 and all 25 filings in the 2027 test year. The simpler script was checked against the previous extraction for the retained rows and all exported values.

The script handles these checks internally. Workbook names, local cache paths and verification labels are omitted from the model tables. Plan design and network type generally come from final filings. A live forecast should use the design information available when the insurer submits its request.
