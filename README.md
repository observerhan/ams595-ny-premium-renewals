# Predicting New York health insurance premium renewals

AMS595 group project at Stony Brook University.

We predict the approved percentage change in a renewing health plan's monthly premium. For each of the individual and small-group markets, we use best subset selection to choose predictors for a multiple linear regression. We compare its forecasts with the historical market mean, two full multiple regressions, and regressions that estimate differences among plans in the same filing.

A **filing** is an insurer's application to the New York Department of Financial Services (DFS) for new premiums. A filing can contain many plans and regions. We use both the plan's requested change and its difference from the filing's average request as candidate predictors.

## Open and run the notebooks

| Notebook | Contents |
|---|---|
| [Data exploration](data_exploration.ipynb) | Counts, missing values, summaries and plots of the prepared 2024–2026 data. |
| [Best subset selection and shared-slope regression](shared_slope.ipynb) | Predictor selection by market, fitted coefficients, validation and 2027 comparisons, and prediction errors. Also fits the shared-slope model. |
| [Insurer-specific regression](insurer_slopes.ipynb) | A slope for each insurer, comparison with the shared model, result tables, residual plots and errors by company. |

Each notebook reads both CSVs directly. The saved tables and plots can be viewed on GitHub. To rerun a notebook locally, open a terminal in the repository folder and install the packages below.

```bash
python -m pip install numpy pandas matplotlib notebook
python -m notebook
```

Open a notebook and run its cells from top to bottom. The model notebooks report mean absolute error, root mean squared error, R-squared and mean error for 2027.

The inputs contain 5,226 individual observations and 57,017 small-group observations. The preparation script rebuilds both files from the public sources. [Individual data](data/individual.csv) · [Small-group data](data/small_group.csv) · [Preparation script](prepare_data.py)

## Understand one row

One row is a renewing adult **basic plan** offered by one insurer in one market, rating region and benefit year. Its unique key is

```text
market + insurer_naic + plan_id + rating_region + benefit_year
```

Market is identified by the CSV file. `plan_id` contains the first 14 characters of the source's 16-character HIOS plan identifier. The last two characters identify versions of the same basic plan. We combine those versions within the same insurer, market, region and year.

Premiums are monthly prices before subsidies for single-adult coverage. Small-group plans use single-subscriber prices for January renewals in both years. Each plan–region row has equal weight in the analysis, regardless of enrollment.

The outcome and requested change use the same previous premium.

```python
rate_change_pct = 100 * (approved_premium / prior_premium - 1)
requested_rate_change_pct = 100 * (proposed_premium / prior_premium - 1)
```

For example, a previous price of $500, a proposed price of $560 and an approved price of $540 give a 12% requested increase and an 8% approved increase. Their difference is 4 percentage points. A negative change means the premium decreased.

| Column | Meaning and current use |
|---|---|
| `rate_change_pct` | Approved percentage change. This is the outcome to predict. |
| `requested_rate_change_pct` | Verified plan-level request. The subset search considers the raw request and the request minus the filing mean separately. |
| `filing_id` | SERFF application ID. Groups plans from the same filing when calculating training differences. |
| `filing_mean_requested_pct` | Average requested change across comparable proposed plan–region prices in the filing, calculated before using the new approval decision. |
| `insurer_naic` | Legal insurer code. A categorical candidate in the multiple regression. Also identifies companies for historical means and insurer-specific slopes. |
| `insurer` | Company name for reading and summarizing the data. |
| `benefit_year` | Year of the new premium. Used to select training and evaluation rows. |
| `plan_id` | The 14-character basic plan ID. Used to identify and match observations. |
| `rating_region` | New York region where the plan is offered. Part of the observation key and a categorical candidate. |
| `metal_level` | Bronze, Silver, Gold, Platinum or catastrophic coverage. A categorical candidate. |
| `product_type` | Network arrangement, such as HMO, EPO, PPO or POS. A categorical candidate. |
| `plan_design` | Standard or nonstandard design. A categorical candidate. |
| `prior_premium` | Previous comparable monthly premium in dollars. Denominator for both percentage changes and a numerical candidate in units of $100. |
| `prior_members` | Enrollment summed across the plan's retained versions in that region. The count and its missingness form one candidate group. |

Year determines when a row is available for training or evaluation. The plan and filing IDs are used for identification and matching. The preparation script uses the approved premium to calculate and verify the outcome, then omits it from the exported tables.

## Combine versions of each basic plan

The script matches plans and checks prices at the version level first. It then groups versions using the key above. Each shared field must have one distinct reported value. That value is kept. A field with unresolved conflicting values is left missing and reported in the extraction log. Premiums and percentage changes are never averaged across conflicting versions.

Enrollment is summed only when every version has a reported count. If any count is missing, the combined enrollment remains missing. A complete set of reported counts that sums to zero remains zero. The exported tables preserve missing values. The multiple regressions handle them when preparing predictors for each training period.

Before filtering for verified requests, 14,452 individual version rows become 5,428 basic-plan rows. The 86,889 small-group version rows become 57,017 basic-plan rows. That gives 62,445 rows in total. Every group's previous premium, approved premium and approved percentage change agrees across versions. The final keys are unique.

There are two unresolved `plan_design` conflicts in the individual data. Both concern Oscar, NAIC `15281`, plan `74289NY2770015`, in 2024, in New York and Long Island. In filing `OHIN-133662826`, Exhibit 23 labels version `03` Standard and the other retained versions Non-Standard. Exhibit 18 does not resolve the difference, so both combined values are blank. All other shared attributes agree.

Before request filtering, enrollment is missing for 512 individual and 16,594 small-group rows. In 125 and 339 of those groups, respectively, only some versions have missing counts. Their known partial sums are left missing as combined totals. Complete counts sum to zero for 2,249 individual and 33,307 small-group rows. Version suffixes and `exchange_csr` are omitted from the final tables.

## Verify the proposed prices

Proposed premiums come from the official **Proposed Rates** link for each filing. Matching uses filing ID, market, insurer NAIC, 14-character basic plan ID, rating region and benefit year. The filing's Exhibit 23 supplies its NAIC code. The parser also checks the HIOS issuer code against the first five characters of the plan ID.

The coverage must match the approved-rate calculation. We read January single-subscriber prices from the Individual Rate column of family-tier tables, or age 40 in age-based tables. The parser checks headings and effective dates because worksheet names vary.

Each retained row must have one verified proposed price. Rows with missing, conflicting or unverified requests are dropped in every year before export. Verified zero and negative requested changes are retained. No plan-level request is filled by imputation, interpolation or a filing-wide average.

The following source problems need additional checks.

- **Fidelis 2026, `CECO-134513476`.** The proposed and approved downloads were identical. The script checks all 124 relevant proposed plan–region prices against PDF pages 43 and 171 of the original application. The cover records submission on May 15, 2025 and generation on May 28, while the filing was Assigned. Both dates precede the August 29 rate decisions. The script also checks the filing ID, NAIC, market and January coverage. It accepts a posted price only when it matches the independently submitted price exactly. [Application](https://myportal.dfs.ny.gov/documents/538523/45010862/NYQHC_IND_BOTHX_CECO-134513476_Application) · [DFS decisions](https://myportal.dfs.ny.gov/web/prior-approval/ind-and-sg-medical/summary-of-2026-requested-rate-actions)
- **Highmark small group 2024, `HLTH-133667407`.** The proposed workbook puts NAIC `55204` in the HIOS issuer field. PDF pages 1–2, 76 and 88 of the application establish the filing, NAIC and HIOS issuers `49526` and `36346`. The script verifies those fields before accepting this specific header correction. Proposed prices still come from the official proposed workbook. [Application](https://myportal.dfs.ny.gov/documents/538523/30694419/Highmark_SG_OFFX_HLTH-133667407_Application.pdf)
- **CDPHP small group 2024, `CAPD-133641927`.** Four proposed workbook sheets all say January but contain different quarterly prices. The May 2023 application identifies first-quarter employee-only premiums. The script matches plan IDs on PDF pages 114–115 to prices on pages 122–123 by their printed row positions. It checks the filing, date, NAIC and first-quarter instructions, then requires the workbook price to match that independent amount. This resolves all 160 affected retained groups. [Application](https://myportal.dfs.ny.gov/documents/538523/30694419/CDPHP_SG_BOTHX_CAPD-133641927_Application.pdf)

## Check the exported row counts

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

All remaining request gaps are in the individual market. Aetna's posted proposed workbooks have the wrong effective years in 2025 and 2027, leaving 64 unverified rows in each year. Highmark omits 24 relevant prices in 2024 and 48 in 2026. Independent Health omits two Buffalo prices in 2026. Those rows are excluded.

The retained data has 76 negative requests for individual plans and 276 for small groups. There are no exact 0% requests in these sources. The filtering rule keeps any verified zero because it checks for missing values.

## Best subset selection

For each market, we fit ordinary least squares regressions with an intercept and try every combination of nine predictor groups. The first four are the raw requested change (`R`), the request minus its filing mean (`R − F`), previous premium in units of $100, and enrollment. The other five are rating region, metal level, product type, plan design and legal insurer. All indicators for one categorical field enter or leave together. The enrollment group includes `log(1 + prior_members)` and an indicator for a missing count.

For each training period, we use its median enrollment to fill missing counts before taking the logarithm. We label missing categories `Unknown` and use the alphabetically first training category as the reference for each field. If a category is new in an evaluation year, its indicators take their training proportions. Its predicted category effect is then the training-frequency-weighted average effect. This allows us to score all 12 rows for an insurer that first appeared in the individual market in 2025.

We fit on 2024 to predict 2025, then fit on 2024–2025 to predict 2026. For each subset we average its two yearly mean absolute errors, giving each year equal weight. We choose the subset with the smallest average, then refit it on 2024–2026 for the 2027 comparison. Every row is weighted equally within its year.

Each market has 512 possible subsets, including the intercept alone. A subset is eligible when the training data determine a unique set of coefficients in both validation fits. In 2024, the filing mean `F` is constant within each insurer. Including `R`, `R − F` and insurer together makes one column a linear combination of the others in that training period. This excludes 64 subsets from selection, leaving 448 eligible subsets per market. The full model with `R − F` can still be fitted on the longer 2024–2026 training period and is reported below as a benchmark.

| Market | Selected predictor groups | 2025 MAE | 2026 MAE | Average validation MAE |
|---|---|---:|---:|---:|
| Individual | Raw request, previous premium, rating region, metal level, product type, plan design, insurer | 5.267 | 4.209 | 4.737779 |
| Small group | Raw request, product type, insurer | 3.798 | 3.276 | 3.537061 |

The second-ranked individual subset omits product type and has an average error of 4.739974 points. The second-ranked small-group subset uses raw request and insurer, with an average error of 3.537224 points. These differences are small relative to the prediction errors. The ranking measures performance over two validation years and gives limited evidence about the value of any one variable in another year.

## Shared and insurer-specific slopes

The two slope benchmarks use this formula.

```text
predicted approved change = historical starting level
                          + slope × (plan request − filing mean request)
```

To estimate the **slope**, we subtract each completed training filing's average request from its plan requests. We also subtract its average approval from its plan approvals. We fit a line through zero to those two sets of differences. The shared model fits one slope per market. The insurer model fits a slope using each insurer's own earlier filings.

For example, a slope of 0.9 means that a plan requesting 1 percentage point more than its filing average is predicted to receive an approval 0.9 points above the estimated filing approval level. The fitted slopes are used directly, including values above 1.

To estimate the **starting level**, we combine the market's and insurer's earlier approvals. The market average weights each training row equally. The insurer average first averages within each year, then gives each of the insurer's observed years equal weight. A new insurer uses the market average.

Both notebooks calculate the best insurer-history weight from 0, 0.5 and 1. They fit on 2024 to predict 2025, then fit on 2024–2025 to predict 2026. The weight with the smallest average yearly MAE is selected. The current data selects 0.5 for individual plans and 0 for small groups. Both slope models use these choices.

For example, suppose the starting level is 10%, the slope is 0.9, and a plan requests 3 points more than its filing average. The prediction is 10 + 0.9 × 3 = 12.7%.

An insurer's slope is unreliable when its requests barely vary within its filings. If `sqrt(mean(x ** 2))` for those request differences is below 0.01 percentage points, we use the shared slope. The same applies to an insurer with no training data. The cutoff is a fixed project choice. The insurer notebook lists the affected rows and companies. Every insurer evaluated in 2027 has enough training variation to fit its own slope.

## Calculate the filing mean available before approval

For a new prediction, `filing_mean_requested_pct` uses verified proposed prices and a single matching previous-year price from final Exhibit 23. Matching uses the same basic plan ID, insurer, market and region. Each comparable plan–region price contributes once, even when the source has several versions.

The mean is calculated before current approvals determine which rows enter the modeling sample. As a result, it can include plans later excluded from the sample and can differ from the mean of the retained rows. Multiple regression uses this exported mean for `R − F` in both training and evaluation. The shared and insurer-specific slope benchmarks center training requests and approvals using the same retained rows in each historical filing, then use the exported filing mean for prediction.

If a future filing has no matching prior prices, the script uses its published requested action as the filing reference. This does not supply missing plan-level requests. None of the 101 retained filings requires this option.

## Read the model results

| Evaluation year | Years used for fitting | Use |
|---|---|---|
| 2025 | 2024 | Validation for choosing subsets and history weights |
| 2026 | 2024–2025 | Validation for choosing subsets and history weights |
| 2027 | 2024–2026 | Later-year comparison |

The 2025 and 2026 scores reflect the same years used to choose the subsets and history weights. The 2027 outcomes are used for evaluation after fitting on 2024–2026. Earlier project work had already examined 2027, so its results are a retrospective comparison.

The baseline predicts the mean of the earlier training outcomes in each market. All methods use the same evaluation rows. The 2027 sample has 1,175 individual observations and 15,236 small-group observations, from 13 and 11 filings respectively.

| Measure | Meaning |
|---|---|
| MAE | Mean absolute error, in percentage points. Smaller is better. |
| RMSE | Root mean squared error, in percentage points. Large errors have more influence than in MAE. Smaller is better. |
| R-squared | 1 minus the model's squared error divided by the squared error from using the evaluation year's actual mean. A value of 1 is perfect, 0 matches that reference, and a negative value has greater squared error. |
| Mean error | Mean of actual minus predicted, in percentage points. Negative means overprediction on average. Positive means underprediction on average. |

The evaluation-year mean in R-squared differs from the training mean used by the forecasting baseline. This is why the baseline's test R-squared can be negative.

| 2027 market | Method | MAE (points) | RMSE (points) | R-squared | Mean error (points) |
|---|---|---:|---:|---:|---:|
| Individual | Historical market mean | 6.781 | 9.800 | −0.310 | −4.770 |
| Individual | Earlier full regression (raw request and plan characteristics) | 6.478 | 9.395 | −0.204 | −5.047 |
| Individual | Earlier full regression plus `R − F` | 5.978 | 8.479 | 0.019 | −4.739 |
| Individual | Best subset | 6.468 | 9.387 | −0.202 | −5.014 |
| Individual | Shared slope | 4.695 | 7.143 | 0.304 | −4.664 |
| Individual | Insurer-specific slopes | 4.670 | 7.137 | 0.305 | −4.664 |
| Small group | Historical market mean | 4.264 | 5.285 | −0.089 | −1.514 |
| Small group | Earlier full regression (raw request and plan characteristics) | 5.252 | 7.838 | −1.397 | −4.968 |
| Small group | Earlier full regression plus `R − F` | 4.832 | 6.880 | −0.847 | −4.596 |
| Small group | Best subset | 5.009 | 7.720 | −1.325 | −4.630 |
| Small group | Shared slope | 3.853 | 4.766 | 0.114 | −1.502 |
| Small group | Insurer-specific slopes | 3.853 | 4.765 | 0.114 | −1.502 |

The selected regressions had smaller 2027 mean absolute errors than the earlier full regressions in both markets. They beat the historical average for individual plans and had a larger error than that average for small groups. Adding `R − F` to the earlier full regressions gave smaller 2027 errors than the selected subsets. The shared and insurer-specific slope methods gave the smallest errors in this comparison.

The full regressions use raw request, previous premium, enrollment with its missing-count indicator, rating region, metal level, product type, plan design and insurer. The second full regression adds `R − F` to those same predictors. [Earlier model and saved results](https://github.com/observerhan/ams595-ny-premium-renewals/blob/ca104ca2a9ce89d9230c179788ecf452dd184112/analysis.ipynb)

All methods overpredicted 2027 individual approvals on average. The selected regression's average error (actual minus predicted) was −5.014 points. Both slope benchmarks predicted an average increase of 12.22%, compared with the observed 7.55%. Only three training years were available, and many plans share a filing. A change in a filing's overall approval level can therefore affect many predictions together.

## Rebuild the CSVs

Use Python 3.11 or later and install the following packages.

```bash
python -m pip install pandas openpyxl xlrd lxml pypdf
```

Run the script from the repository folder.

```bash
python prepare_data.py
```

It creates `data/individual.csv` and `data/small_group.csv`. Running it again replaces both files. It prints the price-check results, conflicting attributes, version-combination counts, requested-rate coverage and final row counts.

Downloads are stored in the neighboring `ams595_downloads` folder and reused. Change `DOWNLOAD_DIR` near the beginning of the script to choose another location. A first run downloads several hundred megabytes and can take several minutes.

## Source documents and price checks

DFS Exhibit 18 supplies network type and renewal status. Exhibit 23 supplies plan IDs, metal levels, regional premiums and March enrollment. Separate approved-rate files check the prices. The 31 filings on the 2023 final-exhibits page provide previous prices for 2024 renewals.

| Benefit year | Final exhibits | Rates and filing information |
|---|---|---|
| 2023 | [Final exhibits](https://myportal.dfs.ny.gov/web/prior-approval/2023-final-exhibits) | Previous prices for 2024 renewals |
| 2024 | [Final exhibits](https://myportal.dfs.ny.gov/web/prior-approval/2024-final-exhibits) | [Filing information](https://myportal.dfs.ny.gov/web/prior-approval/ind-and-sg-medical/additional-information-2024) |
| 2025 | [Final exhibits](https://myportal.dfs.ny.gov/web/prior-approval/2025-final-exhibits) | [Filing information](https://myportal.dfs.ny.gov/web/prior-approval/ind-and-sg-medical/additional-information-2025) |
| 2026 | [Final exhibits](https://myportal.dfs.ny.gov/web/prior-approval/2026-final-exhibits) | [Filing information](https://myportal.dfs.ny.gov/web/prior-approval/ind-and-sg-medical/additional-information-2026) |
| 2027 | [Final exhibits](https://myportal.dfs.ny.gov/web/prior-approval/2027-final-exhibits) | [Filing information](https://myportal.dfs.ny.gov/web/prior-approval/ind-and-sg-medical/additional-information-2027) |

DFS's instructions explain the fields and coverage. CMS publishes an independent New York marketplace dataset used for the 2026 checks below. [DFS instructions](https://www.dfs.ny.gov/system/files/documents/2025/04/2026-instruct-filing-premium-rates.pdf) · [CMS public-use data](https://www.cms.gov/marketplace/resources/data/state-based-public-use-files) · [CMS 2026 New York file](https://www.cms.gov/files/zip/newyorksbepuf2026.zip)

The script keeps continuing adult plans with positive previous and approved premiums. It excludes new plans, child-only plans and uncertain replacements. It removes repeated rows and excludes conflicting duplicate records. Price comparisons allow a one-cent rounding difference.

Several approved-price issues also need specific evidence.

- Some filings repeat an old previous-plan ID. The script corrects the match only when the plan, region, characteristics and previous price confirm continuation. This resolves 248 previous-ID matches.
- For Fidelis, CMS confirms the final-exhibit prices used for 453 outcomes in 2026 and 360 previous premiums in 2027. This resolves the incorrect approved-price download described earlier.
- CMS confirms 28 MetroPlus prices for 2026. Three 2027 MetroPlus/UHC filings have small differences between the exhibit and approved-rate file. The checks require continuing plan IDs, agreement among versions and a percentage change within DFS's published range.
- Anthem's 2027 small-group Exhibit 18 workbook is encrypted. The script reads its plan type and status from the same exhibit printed in the public application. Approved prices come from the rate file.
- Other corrections need agreement with a neighboring filing. The 2027 test data is excluded from later-year checks used to select training rows.

Before combining versions, 101,705 possible plan-region renewals are checked. Of these, 101,341 pass the approved-price checks and 364 remain unresolved. Before request filtering, the verified records cover 103 of 106 filings from 2024–2027, including all 25 filings in 2027. The verified versions become 62,445 basic-plan rows, then 62,243 remain after request filtering. The source-correction counts above refer to version records before combination.

Workbook names, local download paths and internal verification labels are used inside the script. The CSVs contain the final analysis columns. Plan design and network type generally come from final filings. An analysis that uses those characteristics for a live prediction would need their values as known when the request was submitted.
