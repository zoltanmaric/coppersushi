"""Select historical training outcomes independently of retrospective scoring truth."""
from datetime import date, datetime

from pandera.typing.polars import DataFrame

from forecasts.inputs.prices import PriceHistory, PriceVersions
from forecasts.inputs.selection import PriceSource, eligible_prices


def select_labels(prices: PriceSource, first_delivery: date, deadline: datetime) -> DataFrame[PriceVersions] | DataFrame[PriceHistory]:
    """Return earlier price outcomes eligible at the fit day's first issue.

    Both model fitting and reference calibration use this path. Never substitute
    the reader's retrospective scoring truth for these version-selected labels.
    """
    return eligible_prices(prices, first_delivery, deadline, live=False, earliest_day=None)
