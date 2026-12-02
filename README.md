# Predicting New York health insurance premium renewals

AMS595 group project at Stony Brook University.

When an insurer requests larger premium increases for some plans than for others in the same filing, how much of that difference carries through to approval? We compare one regression slope per market with separate slopes for each insurer in that market. Both approaches predict the approved percentage change for each renewing adult basic plan in a rating region. Each plan–region observation has equal weight.

## Run the notebooks

The three notebooks each read the two CSVs directly and include the saved tables and figures.

| Notebook | What to look for |
|---|---|
| [1. Data exploration and visualization](data_exploration.ipynb) | Which plans and filings make up each market? How much do requests and approvals vary? |
| [2. Shared slope](shared_slope.ipynb) | Estimate one slope for each market and choose how to set a filing’s expected approval level using earlier years. |
| [3. Insurer-specific slopes](insurer_slopes.ipynb) | Give each insurer its own slope. Compare both models with the benchmark on identical observations. |

To run locally from the repository folder:

```bash
python -m pip install numpy pandas matplotlib notebook
python -m notebook
```

Open any notebook and run its cells from top to bottom. The inputs are [individual.csv](data/individual.csv) (5,226 observations) and [small_group.csv](data/small_group.csv) (57,017 observations). [prepare_data.py](prepare_data.py) rebuilds both from the public filings.

## Data and observation unit

One row represents a renewing adult **basic plan**, identified by `market + insurer_naic + plan_id + rating_region + benefit_year`. The exported `plan_id` is the first 14 characters of the source's 16-character HIOS identifier. Market is represented by the separate CSV files. Different versions of the same basic plan are combined; different insurers, basic plans, regions and years remain separate. Plans are never combined merely because their rate changes match.

The premium is the monthly price before subsidies for single-adult coverage. Small-group comparisons use the single-subscriber rate for first-quarter renewals in both years.

The outcome is

```python
rate_change_pct = 100 * (new_approved_premium - prior_premium) / prior_premium
```

For example, $500 increasing to $550 gives an outcome of 10, meaning a 10% increase. Negative values mean a premium reduction.

| Column | Meaning and use |
|---|---|
| `rate_change_pct` | Outcome, expressed as a percentage. |
| `requested_rate_change_pct` | Plan-level percentage change requested by the insurer before DFS's decision. A predictor, calculated from a verified proposed premium and the same prior premium used for the outcome. |
| `filing_id` | SERFF filing identifier. Groups comparable observations when estimating the historical within-filing slope. |
| `filing_mean_requested_pct` | Unweighted mean request over the filing’s comparable plan–region pairs with proposed and prior-year prices, available before the new decision. |
| `prior_premium` | Previous year's comparable monthly premium in dollars. |
| `prior_members` | Sum of enrollment across the basic plan's retained versions in that region, measured in March before the new rate decision. If any version's count is missing, the combined total is blank. Actual zeros remain zero. |
| `rating_region` | New York rating region. Treat it as categorical. |
| `metal_level` | Bronze, Silver, Gold, Platinum or catastrophic coverage. Treat it as categorical. |
| `product_type` | Network arrangement such as HMO, EPO, PPO or POS. |
| `plan_design` | Standard or nonstandard plan design. |
| `insurer` | Company name, included to make the records easy to read. |
| `insurer_naic` | Legal insurer identifier. Identifies the insurer across name changes for historical averages and company slopes. |
| `plan_id` | The 14-character basic HIOS plan identifier, without the two-character version suffix. Keep it out of the predictors. |
| `benefit_year` | Year of the new premium. Use it to split training from testing. Keep it out of the predictors. |

The new approved premium is used inside the script to calculate and check the outcome. It is omitted from the final CSVs because using it as a predictor would reveal the outcome.

The script finds the 31 historical filings on the DFS 2023 final-exhibits page. It uses their premiums to check the starting prices for 2024 renewals.

## Combining versions

The script first matches and verifies source records at the version level, then combines versions using the observation key above. It checks that each shared field has one distinct reported value. It keeps that value without averaging premiums or percentage changes. An unresolved conflicting attribute is left missing and printed in the extraction log. `exchange_csr`, version suffixes and other version-only fields are not exported.

Before checking requested-rate coverage, 14,452 individual version rows become 5,428 observations, and 86,889 small-group version rows become 57,017 observations: **62,445 observations in total**. Every group's prior premium, approved premium and outcome agrees across versions. The key remains unique after the requested-rate filtering described below.

There are two unresolved `plan_design` conflicts: Oscar (`insurer_naic = 15281`), basic plan `74289NY2770015`, benefit year 2024, in New York and Long Island. In filing `OHIN-133662826`, Exhibit 23 labels version `03` Standard and the other retained versions Non-Standard; Exhibit 18 does not resolve the discrepancy. Both merged values are blank. The models can score those rows because their formulas use the requested change and filing information. All other shared attributes agree.

Before requested-rate filtering, the combined enrollment total is missing for 512 individual and 16,594 small-group observations. These include 125 and 339 groups, respectively, where only some versions have missing enrollment; their known partial sums are not treated as complete totals. The 2,249 individual and 33,307 small-group groups with complete counts summing to zero remain zero. Enrollment values are unchanged for retained rows. Enrollment is used for descriptive summaries. Neither regression requires an enrollment value.

## Requested premium changes

The requested predictor is calculated as

```python
requested_rate_change_pct = 100 * (proposed_premium / prior_premium - 1)
```

The proposed premium comes from the official **Proposed Rates** link for the filing. Matching uses filing ID, market, insurer NAIC, 14-character basic plan ID, rating region and benefit year. The insurer NAIC comes from the verified Exhibit 23 records in that same filing; company names are checked against the source listing. Rate-table HIOS issuer IDs are checked against plan-ID prefixes. We read the same January single-subscriber coverage used for the approved outcome: the Individual Rate column for family-tier tables, or age 40 for age-based tables. Non-January sheets are excluded. Proposed workbooks use several sheet names, so the parser checks their headings and effective dates instead of relying on the name "Rate Table."

Only a single verified plan-level proposed price is accepted. Missing, conflicting and unverified requests are removed in **all four years**, before either CSV is exported. Requested changes are never imputed, interpolated or replaced with a filing-wide average, and there is no missing-request predictor. Genuine 0% requests and negative requests are retained; a 0% request does not force the approved outcome or model prediction to zero.

Three source issues have documented checks:

- **Fidelis 2026, `CECO-134513476`:** the posted proposed and approved downloads were identical. The script independently checks all 124 relevant proposed plan–region prices against the original [rate application](https://myportal.dfs.ny.gov/documents/538523/45010862/NYQHC_IND_BOTHX_CECO-134513476_Application), PDF pages 43 and 171. Its cover records submission on May 15, 2025 and generation on May 28 while the filing was Assigned, before the [August 29 DFS rate decisions](https://myportal.dfs.ny.gov/web/prior-approval/ind-and-sg-medical/summary-of-2026-requested-rate-actions). The checks include filing identity, NAIC, market and January coverage. A posted price is used only when it exactly matches the independently submitted price.
- **Highmark small group 2024, `HLTH-133667407`:** the proposed workbook puts legal insurer NAIC `55204` in its HIOS issuer header. The [pre-approval application](https://myportal.dfs.ny.gov/documents/538523/30694419/Highmark_SG_OFFX_HLTH-133667407_Application.pdf), pages 1–2, 76 and 88, establishes the filing, NAIC and HIOS issuers `49526` and `36346`. The script verifies those fields before allowing this specific header correction. Prices still come from the official proposed workbook; this is an identity correction, not an inferred premium.

- **CDPHP small group 2024, `CAPD-133641927`:** four proposed workbook sheets all say January but contain different quarterly prices. The original [May 2023 application](https://myportal.dfs.ny.gov/documents/538523/30694419/CDPHP_SG_BOTHX_CAPD-133641927_Application.pdf) explicitly identifies first-quarter employee-only premiums. The script pairs the plan IDs on PDF pages 114–115 with the regional premiums on pages 122–123 using their printed row positions, after checking the filing, submission date, NAIC and first-quarter instructions. A conflicting workbook price is accepted only when it exactly matches the independent first-quarter amount; all 160 affected retained groups are resolved this way.

Requested-rate coverage is checked separately for each market and year:

| Market | Benefit year | Before request filter | Dropped | Retained |
|---|---:|---:|---:|---:|
| Individual | 2024 | 1,425 | 24 | 1,401 |
| Individual | 2025 | 1,449 | 64 | 1,385 |
| Individual | 2026 | 1,315 | 50 | 1,265 |
| Individual | 2027 | 1,239 | 64 | 1,175 |
| Small group | 2024 | 13,521 | 0 | 13,521 |
| Small group | 2025 | 12,496 | 0 | 12,496 |
| Small group | 2026 | 15,764 | 0 | 15,764 |
| Small group | 2027 | 15,236 | 0 | 15,236 |
| **Total** | | **62,445** | **202** | **62,243** |

The remaining gaps are all in the individual market. The 2025 and 2027 Aetna posted proposed workbooks have the wrong effective years, leaving 64 rows unverified in each year. Highmark's proposed files omit 24 relevant plan–region prices in 2024 and 48 in 2026; Independent Health omits two relevant Buffalo prices in 2026. Those rows are excluded without substituting other rates or carrying a request from another year. The retained data contains 76 negative requested changes for individual plans and 276 for small-group plans. There are no exact 0% requests in these retained sources; a focused check confirms the filtering rule would retain a genuine zero.

## Comparing the regressions

Both models make a plan-level prediction in percentage points:

```text
predicted approved change = historical starting level
                          + slope × (plan request − filing mean request)
```

**Estimating the slope.** In each completed training filing we subtract the mean plan request from each request and the mean approved change from each approval. Least squares through the origin on these paired differences measures how much of a one-point difference in request carries through to approval. Notebook 2 pools the training filings in each market. Notebook 3 fits the same calculation separately for each insurer within its market. An insurer with no training history or with less than 0.01 percentage points of root-mean-square within-filing request variation uses the shared slope. The calculation uses the slope as fitted, including values above 1.

**Forecasting a new filing.** Subtract the pre-decision `filing_mean_requested_pct` from the plan’s request. The script calculates this mean using all verifiable proposed plan–region prices with a single comparable prior-year premium in final Exhibit 23. It matches the same basic plan, insurer, market and region across the two years. This allows each plan–region pair to contribute once even when it has several versions. Eligibility for this mean uses information available when the proposal is submitted. The pre-decision filing mean can differ from the mean of the rows ultimately retained for evaluation. The prediction formula uses the unweighted mean supplied with the CSV. For a future filing with no comparable pairs, the extraction uses the filing’s published requested action as its reference. None of the 101 filings in these two model datasets needed that fallback.

**Setting the starting level.** We tested giving the insurer’s own history a weight of 0%, 50% or 100%, with the balance from the market’s history. The market average uses all earlier training rows. Each insurer’s history is the average of its annual means, giving each observed year equal weight. An insurer new to the training sample starts at the market average. For each market we chose the weight giving the shared-slope model the lowest average MAE over two validation years, giving each year equal weight. Both slope models use that same choice. Individual plans use equal weights on insurer and market history. Small-group plans use market history.

| Prediction year | Years available for fitting | Purpose |
|---|---|---|
| 2025 | 2024 | Validation |
| 2026 | 2024–2025 | Validation |
| 2027 | 2024–2026 | Later-year comparison |

Each score compares predictions with the observed approved changes, using the same rows for all three methods. The **benchmark** always predicts the mean of that market’s earlier training outcomes. MAE is average absolute error in percentage points. RMSE gives extra weight to large errors. Test R² compares squared error to predictions using the observed test mean. The 2027 comparison covers 1,175 individual rows and 15,236 small-group rows. This year had already been examined during earlier project work, so these scores are retrospective. Repeated plans share filings and many insurers have at most three years of training history.

## Model comparison

| 2027 market | Method | MAE (points) | RMSE (points) | R² |
|---|---|---:|---:|---:|
| Individual | Historical market mean | 6.781 | 9.800 | −0.310 |
| Individual | Shared slope | 4.695 | 7.143 | 0.304 |
| Individual | Insurer-specific slopes | 4.670 | 7.137 | 0.305 |
| Small group | Historical market mean | 4.264 | 5.285 | −0.089 |
| Small group | Shared slope | 3.853 | 4.766 | 0.114 |
| Small group | Insurer-specific slopes | 3.853 | 4.765 | 0.114 |

The shared slope reduced 2027 MAE by **30.8% for individual plans** and **9.6% for small-group plans** relative to the benchmark. Giving each insurer its own slope reduced individual MAE by another 0.024 percentage points. In the small-group market the two MAEs differed by less than 0.001 points. Neither 2027 market needed a fallback for an unseen insurer or a weakly identified insurer slope.

We use the shared slope as the main project model. It gives nearly the same prediction accuracy with one slope per market, and it also beat the benchmark in both earlier validation years for both markets. The insurer-specific slopes offer a way to describe company differences. The comparisons give limited evidence that those differences improve next-year forecasts. The earlier multiple regression used the absolute request and plan characteristics. On the same 2027 rows, its MAE was 6.478 points for individual plans and 5.252 for small groups. [Earlier regression and saved results](https://github.com/observerhan/ams595-ny-premium-renewals/blob/ca104ca2a9ce89d9230c179788ecf452dd184112/analysis.ipynb)

## Running the extraction

To rebuild the two CSVs, use Python 3.11 or later and install the following packages.

```bash
python -m pip install pandas openpyxl xlrd lxml pypdf
```

Run this command from the repository folder. It creates the data folder if needed and writes `data/individual.csv` and `data/small_group.csv`. Running it again replaces those two files.

```bash
python prepare_data.py
```

The script prints progress, conflicting shared attributes, counts before and after combining versions, requested-rate coverage before/dropped/retained for each market and year, and final dataset counts. Downloads are saved in a neighboring folder called `ams595_downloads` and reused on later runs. Change `DOWNLOAD_DIR` near the beginning of the script to choose another location. A first run downloads several hundred megabytes and can take several minutes.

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

At the source-version level, 101,705 candidate plan-region renewals are checked: 101,341 pass the approved-price checks and 364 remain unresolved. Before requested-rate filtering, these records represent 103 of 106 filings across 2024–2027 and all 25 filings in the 2027 test year. The verified versions are combined into 62,445 basic-plan observations, then filtered for verified requested changes. Source-issue counts in the preceding bullets refer to version records before this combination.

The script handles these checks internally. Workbook names, local cache paths and verification labels are omitted from the model tables. Plan design and network type generally come from final filings. A live forecast should use the design information available when the insurer submits its request.
