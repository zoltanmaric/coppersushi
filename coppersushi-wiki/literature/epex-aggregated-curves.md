# EPEX aggregated curves

The [EPEX results page](https://www.epexspot.com/en/market-results?auction=MRC&data_mode=aggregated&market_area=AT&modality=Auction&product=15&sub_modality=DayAhead) footnote for the 15-minute SDAC chart covers orders across exchanges in the zone. The chart supplies two ordered curves and a clearing price per interval. It does not expose block links or alternative block selections. Checked on 14 December 2026.

[Kpler’s coverage table and notes](https://help.kpler.com/en/articles/14047452-sensitivity-data-overview) classify EPEX curves as matched. That category incorporates executed blocks and import or export orders. The table lists separate providers for CZ, HR, HU, RO, SI and SK. It describes Kpler’s feeds and does not specify exactly how EPEX constructs each website chart.

[Veenstra, Kesina and Mulder (2026)](https://doi.org/10.1016/j.eneco.2026.109685) describe Dutch hourly EPEX data through 2024. The [indexed methods excerpt](https://sics.kongju.ac.kr/kaos/kaoslink.n2s?data_no=15819694&service_no=13) reports net exports added to demand or net imports added to supply, alongside executed blocks on each side. This evidence predates the 15-minute auction.

## Separate block files

[EPEX sFTP specifications, October 2025, pp. 15–16](https://www.epexspot.com/sites/default/files/download_center_files/SFTP_specifications_2020-07.pdf#page=15) describe daily CSVs across certified exchanges around 13:15 CET/CEST. Core coverage is AT, BE, DE, FR, NL and PL. The 15-minute file lists block IDs, types, relationship codes, price limits, quarter-hour quantities, execution flags for successful and unsuccessful bids, and minimum and actual acceptance ratios.

[EEX lists the German subscription and sample](https://webshop.eex-group.com/data-type/de-day-ahead-auction-block-bids-eod). The sample download returned HTTP 403 on 14 December 2026. Field population and reconstruction of all links remain unverified.
