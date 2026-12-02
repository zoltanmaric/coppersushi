# How Electricity Maps forecasts the grid

**Electricity Maps forecasts the ingredients of the auction before it forecasts the price.** It estimates load, wind and solar for individual zones, then uses its own forecasts on both sides of a border to estimate exchanges and prices. This gives a concrete reason to model German and neighbouring fundamentals separately. The November webinar reports that the German price model consumed 26 forecasts from 12 bidding zones. [GridCast webinar, 09:48](https://www.youtube.com/watch?v=Dt2_oBE-y-c&t=588s)

A forecast of low German wind has a different price implication when neighbouring grids also have little spare generation. Electricity Maps reports how important the difference in net load is to its border models. It gives no corresponding causal estimate for the German price. [GridCast releases](electricity-maps-gridcast-sources.md)

## From weather to price

| Stage | What the published method establishes |
|---|---|
| Forecast local generation and load | The engine shares a configurable model design across many fitted instances. Close to delivery, recent observations and transmission system operator forecasts can be valuable. Further out, weather carries more information. GridCast v1.3 trained six lead-time bands per fundamental and three for price. The operator’s forecast was important for eastern Danish wind inside six hours, while wind-speed features dominated beyond 48 hours. [Engine design](electricity-maps-forecast-engine-sources.md) · [September releases](electricity-maps-gridcast-sources.md) |
| Connect neighbouring zones | Forecast net load is demand minus wind and solar. Its difference across a border accounted for 27–58% of reported exchange-model feature importance, depending on the border. That percentage measures the model’s use of a feature. Physical flow, scheduled trade and tradable capacity also have different meanings. [GridCast releases](electricity-maps-gridcast-sources.md) · [Interconnector evidence](electricity-maps-forecast-engine-sources.md) |
| Forecast auction prices | Models combine own and neighbouring fundamentals with weather, calendars and, from v1.4, pre-auction market expectations. Changes to price training targeted underprediction at high prices. A separate safeguard followed a 9 GW wind forecast error learned from a few unusual hours. The releases identify neither the market feed nor the exact loss or training safeguard. [October and November releases](electricity-maps-gridcast-sources.md) |
| Derive carbon and mix | The earlier grid engine predicted generation by fuel and physical exchanges. It applied flow tracing to those predicted grid states to allocate imported generation to consumers. This produces consumption-based mix and intensity. Earlier work on the marginal emissions of a change in demand had a different target and an unobservable validation label. [Engine and historical studies](electricity-maps-forecast-engine-sources.md) |

## What transfers to DE–LU

**Issue time comes first.** Copper Sushi uses information available by 11:00 Berlin. Electricity Maps says its 11:00 run appears in the API shortly afterwards. Its v1.6 German example uses the **11:30** run. A forecast stamped 11:00 therefore needs evidence of availability at our deadline before it can enter a like-for-like comparison. The API now documents historical issue selection. Our entitlement, archive depth and contemporary receipt times remain unverified. [Copper Sushi contract](../germany-luxembourg.md) · [Forecast history](../../electricity-maps-api.md#forecast-history)

The team’s own backtests replay a year using archived weather editions and the grid measurements available at each issue, including reporting and revision delays. It then checks a candidate live before promotion. Its feature store keeps both the time being predicted and the time the input became known. [Engineering talks and backtests](electricity-maps-forecast-engine-sources.md)

The strongest overlap with the [Kpler research](kpler-day-ahead-features.md) is a staged comparison of weather, forecast renewable generation, German residual load and neighbouring residual load. Electricity Maps adds a reason to compare the stages **at a fixed issue time and separately by lead time**. A six-hour wind result tells us little about the following delivery evening. The combined v1.6 release also changed when weather arrived. Its improvement cannot isolate the value of fresher weather from the changes to the price model. [Release evidence](electricity-maps-gridcast-sources.md)

**Score the decision the forecast serves.** For our five quantiles, the primary measure is [weighted interval score](../evaluation.md#wis). For a battery deciding *when* to charge, ranking expensive quarters above cheap ones can matter more than getting the daily price level right. Two German simulations quantified that distinction with different issue rules, periods and battery constraints. Neither evaluated interval calibration. [Battery benchmarks](electricity-maps-forecast-engine-sources.md)

## Reading guide

- [GridCast release record](electricity-maps-gridcast-sources.md) follows the changes from the 72-hour launch through v1.6, with the comparison and limitations for each reported gain.
- [Forecast engine, studies and source coverage](electricity-maps-forecast-engine-sources.md) connects the early forecasting research, engineering write-ups, price benchmarks and public material available by 2 December 2026.
