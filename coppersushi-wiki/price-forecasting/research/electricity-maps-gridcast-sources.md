# GridCast releases and reported forecast accuracy

Electricity Maps published five GridCast update posts through 2 December 2026. Each entry below describes its own comparison. The reference version, market, issue time and score change between releases.

### GridCast v1.6

**1 December 2026, Martin Edslev.** Production switched on 19 November. On 23 November weather ingestion began on provider publication, bringing inputs forward by 35 minutes to two hours. The 11:00 run gained another weather update. The price models changed their use of local and neighbouring forecast fundamentals, and the calendar fix kept holidays from dropping out. At **08:00 on the day before delivery**, error fell 6–15% against v1.5 across seven focus markets, including 15% in Britain and 13% in France. The post gives neither the test period nor absolute errors for that comparison. [v1.6 release](https://www.electricitymaps.com/resources/updates/gridcast-v1.6-in-production)

The final pre-auction run moved from 11:45 to **11:30**. Against German cleared quarters for delivery on 24–30 November, this edition averaged €12.1/MWh of error, or 4.9% of the €246.9/MWh mean price. Daily mean error reached at most €19.2/MWh and daily correlation was at least 0.90. On Thursday it undercalled midday by nearly €40/MWh and put the evening peak a quarter late. Friday’s morning peak was half an hour early and about €32/MWh high. The German week measures one edition during expensive conditions. [German week and figures](https://www.electricitymaps.com/resources/updates/gridcast-v1.6-in-production)

### GridCast v1.5

**2 November 2026, Martin Edslev.** On 9 October the German wind model predicted a spurious 9 GW drop lasting two hours. The team raised the amount of evidence required to learn a pattern across all signals. It reports stable or better accuracy for most. Market expectations reached the 11:00 run, available via the API shortly afterwards. On 28 October that run placed German net load above 60 GW late the following afternoon. The market cleared at €574/MWh for 17:15. The post gives a load forecast for the event but no predicted price at the peak. [v1.5 release](https://www.electricitymaps.com/resources/updates/gridcast-v1.5-in-production)

### GridCast v1.4

**20 October 2026, Martin Edslev.** Adding pre-closure market expectations to weather, calendar and proprietary fundamentals reduced pre-auction error by €3.3/MWh on average and more than halved average bias. A training change reduced compression toward the mean. Error in the highest-priced 5% of Dutch intervals fell 12.4%. The source leaves the market feed, training objective, aggregate metric and evaluation dates unspecified. Its two price charts compare German weeks in September, where both versions still miss spikes. [v1.4 release and figures](https://www.electricitymaps.com/resources/updates/gridcast-v1.4-in-production)

Separate models by forecast horizon now covered cross-border exchange and generation by fuel. Seven of eight exchange forecasts improved. The publisher reports a 1.32 percentage point improvement for production across lead times and faster training for both groups, without giving elapsed times. It also reports simpler load models. [Lead-time specialization](https://www.electricitymaps.com/resources/updates/gridcast-v1.4-in-production)

### GridCast v1.2 and v1.3

**14 September 2026, Martin Edslev.** In v1.2 cross-border models took forecast demand, wind and solar on both sides of each border. Net-load spreads accounted for 27–58% of feature importance depending on the border. In v1.3 the team fitted six lead-time bands per fundamental and three for price. For eastern Danish wind, an operator forecast accounted for 37% of the reported improvement at 0–6 hours. At 48 hours and beyond, two wind-speed features from the Artificial Intelligence Forecasting System (AIFS) contributed 69%. The post does not define the attribution calculation. [v1.2 and v1.3 release](https://www.electricitymaps.com/resources/updates/gridcast-v1.2-and-v1.3)

All models used AIFS. Deduplication cut the training dataset by about 98%, training ran about four times faster, and retraining moved from every 30 days to every seven. Compared with v1.1.1, all 14 wind and solar signals and all seven price signals improved. Errors fell almost eight **percentage points** for the most expensive 5% of French prices and nearly five points for negative-price hours in Britain. The plotted French and British July windows illustrate price trajectories. They do not give the dates, metric or denominator for those tail comparisons. [Release results and figures](https://www.electricitymaps.com/resources/updates/gridcast-v1.2-and-v1.3)

### GridCast v1.1

**8 September 2026, Martin Edslev.** After a six-month infrastructure rebuild and two months of parallel runs, GridCast became the default API engine. The body calls it v1.1 and the URL labels it v1.1.1. Electricity Maps reports gains in wind, solar, load, flows and price against the preceding production system, including near-zero and negative prices after adding its own fundamentals. The release describes predecessor backtests and partner strategy tests without a numeric result. [GridCast launch](https://www.electricitymaps.com/resources/updates/gridcast-v1.1.1)

### Earlier releases

- **16 January 2025, Olivier Corradi.** The 72-hour launch covered consumption-based carbon intensity, renewable share and power mix in over 100 zones. Extending the scheduling window from 24 to 72 hours raised illustrative best-versus-worst-hour savings from 44% to 59% in Germany and from 39% to 50% in Texas. The publisher reported renewable-share error below 10% without defining the metric. Quality guarantees covered 24 and 48 hours at launch. [72-hour forecasts](https://www.electricitymaps.com/resources/updates/new-72-hour-grid-forecasts-advanced-load-optimization-for-greater-carbon-and-cost-savings)
- **16 September 2024, Julien Lavalley.** Expanded weather inputs supported machine-learning forecasts of renewable generation. Electricity Maps reported 15% mean absolute error for German wind and solar over the first two weeks of September. The denominator, lead time and separate fuel scores were unspecified. [Renewable energy forecasts](https://www.electricitymaps.com/resources/publications/building-engaging-products-with-our-brand-new-renewable-energy-forecasts)
- The December 2025 Coverage Explorer and January 2026 CSV describe signal availability by zone, temporality and granularity. A historical start date in the catalogue alone cannot establish the first archived forecast edition. [Explorer](https://www.electricitymaps.com/resources/updates/explore-the-full-scope-of-global-electricity-data-with-our-new-coverage-explorer) · [Coverage export](https://www.electricitymaps.com/resources/updates/export-full-coverage-data-for-custom-analysis)
