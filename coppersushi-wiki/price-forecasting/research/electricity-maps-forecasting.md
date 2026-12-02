# How Electricity Maps forecasts the grid

**GridCast’s German day-ahead price model used 26 forecasts from 12 bidding zones.** In its November 2026 webinar, Electricity Maps showed how its weather and grid inputs feed local wind, solar and demand models. Those forecasts then feed cross-border exchange and price models. [GridCast webinar, 09:48](https://www.youtube.com/watch?v=Dt2_oBE-y-c&t=588s)

In v1.6, the 08:00 day-before forecast had 6–15% less error than v1.5 across seven markets. The widely quoted German error of €12.1/MWh came from a different comparison: seven delivery days scored using the final 11:30 forecast. [GridCast release evidence](electricity-maps-gridcast-sources.md)

## From weather to price

| Stage | What the published method establishes |
|---|---|
| Forecast local generation and load | The engine shares a configurable model design across many fitted instances. Close to delivery, recent observations and transmission system operator forecasts can be valuable. Further out, weather carries more information. GridCast v1.3 trained six lead-time bands per fundamental and three for price. The operator’s forecast was important for eastern Danish wind inside six hours, while wind-speed features dominated beyond 48 hours. [Engine design](electricity-maps-forecast-engine-sources.md) · [September releases](electricity-maps-gridcast-sources.md) |
| Connect neighbouring zones | Forecast net load is demand minus wind and solar. Its difference across a border accounted for 27–58% of reported exchange-model feature importance, depending on the border. That percentage measures the model’s use of a feature. Physical flow, scheduled trade and tradable capacity also have different meanings. [GridCast releases](electricity-maps-gridcast-sources.md) · [Interconnector evidence](electricity-maps-forecast-engine-sources.md) |
| Forecast auction prices | Models combine own and neighbouring fundamentals with weather, calendars and, from v1.4, pre-auction market expectations. Changes to price training targeted underprediction at high prices. A separate safeguard followed a 9 GW wind forecast error learned from a few unusual hours. The releases identify neither the market feed nor the exact loss or training safeguard. [October and November releases](electricity-maps-gridcast-sources.md) |
| Derive carbon and mix | The earlier grid engine predicted generation by fuel and physical exchanges. It applied flow tracing to those predicted grid states to allocate imported generation to consumers. This produces consumption-based mix and intensity. Earlier work on the marginal emissions of a change in demand had a different target and an unobservable validation label. [Engine and historical studies](electricity-maps-forecast-engine-sources.md) |

## What transfers to DE–LU

**Copper Sushi closes inputs at 11:00 Berlin and verifies delivery by 11:15.** The v1.5 release described its 11:00 run appearing in the API shortly afterwards. The v5 guide says price forecasts are served upon issue. A run first available at 11:03 would miss our input cutoff. It could still meet our delivery deadline if it used only information available by 11:00 and was retrievable by 11:15. The German v1.6 example uses the 11:30 run, after both deadlines. V5 supports historical issue selection. Our entitlement, archive depth and contemporary receipt times remain unverified. [Copper Sushi contract](../germany-luxembourg.md) · [Forecast history](../../electricity-maps-api.md#forecast-history)

The team’s own backtests replay a year using archived weather editions and the grid measurements available at each issue, including reporting and revision delays. It then checks a candidate live before promotion. Its feature store keeps both the time being predicted and the time the input became known. [Engineering talks and backtests](electricity-maps-forecast-engine-sources.md)

The strongest overlap with the [Kpler research](kpler-day-ahead-features.md) is a staged comparison of weather, forecast renewable generation, German residual load and neighbouring residual load. Electricity Maps adds a reason to compare the stages **at a fixed issue time and separately by lead time**. A six-hour wind result tells us little about the following delivery evening. The combined v1.6 release also changed when weather arrived. Its improvement cannot isolate the value of fresher weather from the changes to the price model. [Release evidence](electricity-maps-gridcast-sources.md)

**Score the decision the forecast serves.** For our five quantiles, the primary measure is [weighted interval score](../evaluation.md#wis). For a battery deciding *when* to charge, ranking expensive quarters above cheap ones can matter more than getting the daily price level right. Across 56 zone-months in seven markets, FlexUp found that simulated battery revenue capture tracked the ranking of delivery intervals more closely than it tracked mean absolute price error. FlexUp and Re-Twin separately measured German dispatch revenue under different battery constraints. Neither evaluated interval calibration. [Battery benchmarks](electricity-maps-forecast-engine-sources.md)

## Reading guide

- [GridCast release record](electricity-maps-gridcast-sources.md) follows the changes from the 72-hour launch through v1.6, with the comparison and limitations for each reported gain.
- [Forecast engine, studies and source coverage](electricity-maps-forecast-engine-sources.md) connects the early forecasting research, engineering write-ups, price benchmarks and public material available by 2 December 2026.
