"""Select historical training outcomes independently of retrospective scoring truth."""
from datetime import date

from pandera.typing.polars import DataFrame

from forecasts.inputs.prices import PriceHistory, PriceVersions
from forecasts.inputs.selection import PriceSource, eligible_prices
from forecasts.market import cutoff


def select_labels(prices: PriceSource, fit_day: date) -> DataFrame[PriceVersions] | DataFrame[PriceHistory]:
    """Return earlier price outcomes eligible at the fit day's first issue.

    Both model fitting and reference calibration use this path. Never substitute
    the reader's retrospective scoring truth for these version-selected labels.
    """
    return eligible_prices(prices, fit_day, cutoff(fit_day), live=False, earliest_day=None)
