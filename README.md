# New York health insurance premium renewals

AMS595 group project at Stony Brook University.

We use multiple linear regression to predict the percentage change in the approved premium when a health insurance plan renews. We build one model for the individual market and another for the small-group market.

## Files

| File | Contents |
|---|---|
| `prepare_data.py` | Downloads the public filings, matches renewals, checks premiums, combines plan versions and saves the two datasets. |
| `analysis.ipynb` | Data exploration, two multiple linear regressions, coefficient tables and evaluation on 2027. Includes the executed tables and plots. |
| `data/individual.csv` | 5,428 individual-market basic-plan observations. |
| `data/small_group.csv` | 57,017 small-group basic-plan observations. |

The script uses ordinary functions, loops, dictionaries, regular expressions and pandas. Its numbered sections follow the order of the work. The file-reading helpers handle differences between the public ZIP, Excel and PDF files.

## Outcome and predictors

One row represents a renewing adult **basic plan**, identified by `market + insurer_naic + plan_id + rating_region + benefit_year`. The exported `plan_id` is the first 14 characters of the source's 16-character HIOS identifier. Market is represented by the separate CSV files. Different versions of the same basic plan are combined; different insurers, basic plans, regions and years remain separate. Plans are never combined merely because their rate changes match.

The premium is the monthly price before subsidies for single-adult coverage. Small-group comparisons use the single-subscriber rate for first-quarter renewals in both years. Each regression observation receives equal weight, so a basic plan with more versions no longer contributes more observations.

The outcome is

```python
rate_change_pct = 100 * (new_approved_premium - prior_premium) / prior_premium
```

For example, $500 increasing to $550 gives an outcome of 10, meaning a 10% increase. Negative values mean a premium reduction.

| Column | Meaning and use |
|---|---|
| `rate_change_pct` | Outcome, expressed as a percentage. |
| `prior_premium` | Previous year's comparable monthly premium in dollars. |
| `prior_members` | Sum of enrollment across the basic plan's retained versions in that region, measured in March before the new rate decision. If any version's count is missing, the combined total is blank. Actual zeros remain zero. |
| `rating_region` | New York rating region. Treat it as categorical. |
| `metal_level` | Bronze, Silver, Gold, Platinum or catastrophic coverage. Treat it as categorical. |
| `product_type` | Network arrangement such as HMO, EPO, PPO or POS. |
| `plan_design` | Standard or nonstandard plan design. |
| `insurer` | Company name, included to make the records easy to read. |
| `insurer_naic` | Legal insurer identifier. Use it as a category when including company in the regression. It groups the same insurer across company name changes. |
| `plan_id` | The 14-character basic HIOS plan identifier, without the two-character version suffix. Keep it out of the predictors. |
| `benefit_year` | Year of the new premium. Use it to split training from testing. Keep it out of the predictors. |

The new approved premium is used inside the script to calculate and check the outcome. It is omitted from the final CSVs because using it as a predictor would reveal the outcome.

The script finds the 31 historical filings on the DFS 2023 final-exhibits page. It uses their premiums to check the starting prices for 2024 renewals.

## Combining versions

The script first matches and verifies source records at the version level, then combines versions using the observation key above. It checks that each shared field has one distinct reported value. It keeps that value without averaging premiums or percentage changes. An unresolved conflicting attribute is left missing and printed in the extraction log. `exchange_csr`, version suffixes and other version-only fields are not exported.

For the current sources, 14,452 individual version rows become 5,428 observations, and 86,889 small-group version rows become 57,017 observations: **62,445 observations in total**. Every group's prior premium, approved premium and outcome agrees across versions. The final key is unique.

There are two unresolved `plan_design` conflicts: Oscar (`insurer_naic = 15281`), basic plan `74289NY2770015`, benefit year 2024, in New York and Long Island. In filing `OHIN-133662826`, Exhibit 23 labels version `03` Standard and the other retained versions Non-Standard; Exhibit 18 does not resolve the discrepancy. Both merged values are blank. The notebook encodes these as an explicit `Unknown` category, with category levels determined from training data. All other shared attributes agree.

The combined enrollment total is missing for 512 individual and 16,594 small-group observations. These include 125 and 339 groups, respectively, where only some versions have missing enrollment; their known partial sums are not treated as complete totals. The 2,249 individual and 33,307 small-group groups with complete counts summing to zero remain zero. Missing totals are handled by the existing training-median replacement and missing-enrollment indicator.

## Training and testing

| Market | Training, 2024–2026 | Testing, 2027 |
|---|---:|---:|
| Individual | 4,189 | 1,239 |
| Small group | 41,781 | 15,236 |

Year is excluded from the predictors. We assume the relationship between plan characteristics and renewal changes is reasonably stable over these recent years. The 2027 test evaluates that assumption.

The notebook uses prior premium, `log(1 + prior_members)`, a missing-enrollment indicator, rating region, metal level, product type, plan design and insurer identity. Prior premium is divided by 100 so its coefficient describes a $100 difference. Categories become dummy variables with one reference category each. Missing enrollment is replaced with the training median; the separate missing indicator distinguishes these records from reported zeros. All preprocessing is fitted using training data only.

The two models use NumPy least squares, following the matrix approach in Python Lecture 5. The notebook explains dummy encoding and the use of `np.linalg.lstsq` instead of explicitly inverting a matrix. It follows Tamhane and Dunlop (2000), *Statistics and Data Analysis: From Elementary to Intermediate*, Chapter 11: least squares (§11.2), residual analysis (§11.5), dummy variables (§11.6.3), and training/test evaluation (§11.8).

The test concerns later renewals for known insurers: all test insurers occur in training. About 96.6% of individual and 93.8% of small-group test rows have an insurer–basic-plan–region combination observed in training. For a test on unfamiliar insurers, keep all rows from each insurer together and omit insurer identity from that version of the model. Combining versions removes that source of repeated observations, but plans still recur across years and regions and share insurer decisions; the rows should not be treated as independent insurer decisions for significance tests.

## Running the analysis

The notebook reads the existing CSVs; rebuilding the source data is not required. Install these packages once:

```bash
python -m pip install numpy pandas matplotlib notebook
```

From the repository folder, open the notebook and run its cells from top to bottom:

```bash
python -m notebook analysis.ipynb
```

The notebook keeps its tables and figures inline and creates no additional data files. GitHub also displays the saved outputs without running Python.

## Regression results after combining versions

The existing model specification is retained while correcting the observation unit. The benchmark is recalculated from each market's merged training observations and predicts that mean for every test row. MAE and RMSE are in percentage points; smaller values are better. The 2027 outcomes were already examined in the earlier analysis, so this is a corrected evaluation, not a new untouched test.

| Market, 2027 test | Benchmark MAE | Regression MAE | Regression RMSE | Regression R² |
|---|---:|---:|---:|---:|
| Individual | 6.71 | 5.76 | 9.43 | -0.279 |
| Small group | 4.26 | 5.70 | 7.75 | -1.344 |

The individual regression improves on the training-mean benchmark, but its errors remain substantial. The small-group regression performs worse than the benchmark. Both negative test R² values indicate poor prediction relative to the retrospective test mean; that test mean was not used to fit or predict.

These results replace the earlier version-level results. All summaries, coefficients, benchmarks and scores have been recalculated using the merged observations; each basic-plan–region–year group now receives one observation's weight.

Observed average increases are lower in 2027 than in the pooled training years, and the regressions overpredict on average. The notebook retains the agreed exclusion of year and reports this result without adjusting the specification using test performance. These results do not establish that the assumed relationship is stable across years. Further model choices should use validation within 2024–2026; 2027 has now been examined and should not be repeatedly reused for model selection.

## Running the extraction

The two CSVs are ready to use. To rebuild them, use Python 3.11 or later and install the packages below once.

```bash
python -m pip install pandas openpyxl xlrd lxml pypdf
```

Run this command from the repository folder. It creates the data folder if needed and writes `data/individual.csv` and `data/small_group.csv`. Running it again replaces those two files.

```bash
python prepare_data.py
```

The script prints progress, any conflicting shared attributes, the counts before and after combining versions, and the final counts by market and year. Downloads are saved in a neighboring folder called `ams595_downloads` and reused on later runs. Change `DOWNLOAD_DIR` near the beginning of the script to choose another location. A first run downloads several hundred megabytes and can take several minutes.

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

At the source-version level, 101,705 candidate plan-region renewals are checked: 101,341 pass the price checks and 364 remain unresolved. The retained data represents 103 of 106 filings across 2024–2027 and all 25 filings in the 2027 test year. The verified versions are then combined into the 62,445 basic-plan observations described above. Source-issue counts in the preceding bullets refer to version records before this combination.

The script handles these checks internally. Workbook names, local cache paths and verification labels are omitted from the model tables. Plan design and network type generally come from final filings. A live forecast should use the design information available when the insurer submits its request.
