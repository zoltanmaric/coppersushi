"""Audit ENTSO-E outage-to-net-capacity linkage in the German thermal replay."""
import argparse
import csv
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from io import TextIOWrapper
from itertools import combinations, groupby
import json
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile
from zoneinfo import ZoneInfo


ZONE = '10Y1001A1001A82H'
AREAS = {'DE_LU', 'DE_Amprion', 'DE_50HzT', 'DE_TenneT_GER', 'DE_TransnetBW'}
GERMAN_CONTROL_AREAS = AREAS - {'DE_LU'}
FUELS = {
    'B02': 'Fossil Brown coal/Lignite',
    'B04': 'Fossil Gas',
    'B05': 'Fossil Hard coal',
}
BERLIN = ZoneInfo('Europe/Berlin')
DAY = timedelta(days=1)
QUARTER = timedelta(minutes=15)
PERIODS = (
    ('train', date(2025, 10, 15), date(2026, 1, 1)),
    ('warmup', date(2026, 1, 1), date(2026, 2, 1)),
    ('score', date(2026, 2, 1), date(2026, 10, 1)),
)


@dataclass(frozen=True)
class Notice:
    """One clipped File Library outage segment or cancellation."""

    event: str
    revision: int
    publication: datetime
    status: str
    area: str
    asset: str
    kind: str
    fuel: str
    start: datetime | None
    end: datetime | None
    availability: float | None


@dataclass(frozen=True)
class Capacity:
    """Net rating and plant hierarchy from a registry validity period."""

    asset: str
    kind: str
    area: str
    parent: str
    parent_fuel: str
    fuel: str
    mw: float | None
    status: str
    start: datetime
    end: datetime | None
    update: datetime


CapacityIndex = dict[tuple[str, str], set[Capacity]]
Revisions = dict[str, list[tuple[tuple[datetime, int], list[Notice]]]]
Segment = tuple[Notice, datetime, datetime]
Grid = dict[str, set[int]]
Example = dict[str, object]


def main() -> None:
    """Read captured files and print cutoff/linkage evidence as JSON."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sources', type=Path, help='Directory with File Library ZIPs and REST ZIPs')
    parser.add_argument('per_production', type=Path, help='InstalledGenerationCapacityPerProductionUnit CSV')
    args = parser.parse_args()
    months = [args.sources / f'fms-{year}_{month:02d}'
              for year, all_months in ((2025, range(9, 13)), (2026, range(1, 11)))
              for month in all_months]
    rest = [args.sources / name for name in (
        'rest-A77-202510150000', 'rest-A77-202602010000', 'rest-A77-202609290000',
        'rest-A80-202510150000', 'rest-A80-202602010000-updates', 'rest-A80-202609290000',
    )]
    hierarchy_path = args.sources / 'fms-fleet'
    hierarchy = _index_capacity(_capacity_rows(_csv_zip(hierarchy_path), hierarchy=True))
    with args.per_production.open(encoding='utf-8-sig') as stream:
        per_production = _index_capacity(_capacity_rows(csv.DictReader(stream, delimiter='\t'),
                                                      hierarchy=False))

    events = _notices(months)
    notice_fuels = defaultdict(set)
    for revisions in events.values():
        for _, rows in revisions:
            for row in rows:
                notice_fuels[row.event, row.revision, row.asset].add(row.fuel)
    german_keys = {
        key for key, rows in hierarchy.items()
        if any(row.area in GERMAN_CONTROL_AREAS for row in rows)
    }
    german_keys.update(
        (row.kind, row.asset)
        for revisions in events.values() for _, rows in revisions for row in rows
        if row.area in GERMAN_CONTROL_AREAS
    )
    period_results: dict[str, object] = {}
    output = {
        'sha256': {p.name: sha256(p.read_bytes()).hexdigest()
                   for p in [*months, hierarchy_path, args.per_production, *rest]},
        'latest_registry_edition_timestamps': {
            label: sorted({str(row.update) for versions in index.values() for row in versions})
            for label, index in (('hierarchy', hierarchy), ('per_production', per_production))
        },
        'candidate_thermal_event_ids': len(events),
        'rest_samples': _inspect_rest(rest, hierarchy, notice_fuels),
        'geography': ('DE–LU and four German control areas. Plant-level quarter counts require '
                      'an EIC with German control-area evidence. REST sample counts cover DE–LU.'),
        'periods': period_results,
    }
    for name, start, end in PERIODS:
        days_by_flag = defaultdict(list)
        quarters_by_flag: Counter[str] = Counter()
        examples: dict[str, Example] = {}
        day = start
        while day < end:
            n_quarters, flags = _inspect_day(
                day, events, hierarchy, per_production, german_keys, examples,
            )
            quarters_by_flag['registered_grid'] += n_quarters
            days_by_flag['registered_grid'].append(day)
            for label, quarters in flags.items():
                quarters_by_flag[label] += len(quarters)
                days_by_flag[label].append(day)
            day += DAY
        period_results[name] = {
            label: {'days': len(days), 'quarters': quarters_by_flag[label],
                    'dates': _date_ranges(days), 'example': examples.get(label)}
            for label, days in sorted(days_by_flag.items())
        }
    print(json.dumps(output, indent=2, sort_keys=True))


def _timestamp(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value).replace(tzinfo=UTC) if value else None


def _number(value: str | None) -> float | None:
    return float(value) if value else None


def _csv_zip(path: Path) -> Iterator[dict[str, str]]:
    with ZipFile(path) as archive:
        (member,) = archive.namelist()
        with TextIOWrapper(archive.open(member), encoding='utf-8-sig') as stream:
            yield from csv.DictReader(stream, delimiter='\t')


def _notices(paths: Iterable[Path]) -> Revisions:
    rows = set()
    for path in paths:
        for row in _csv_zip(path):
            if row['AreaMapCode'] not in AREAS:
                continue
            published = _timestamp(row['VersionPublicationTimestamp(UTC)'])
            if published is None:
                raise ValueError(f'Missing publication time for {row["InstanceCode"]} in {path.name}')
            rows.add(Notice(
                row['InstanceCode'], int(row['Version']),
                published, row['Status'],
                row['AreaMapCode'], row['AssetCode'], row['AssetType'],
                row['ProductionType'], _timestamp(row['StartTimeSeries(UTC)']),
                _timestamp(row['EndTimeSeries(UTC)']), _number(row['AvailableCapacity[MW]']),
            ))
    thermal_events = {row.event for row in rows if row.fuel in FUELS.values()}
    events: dict[str, dict[tuple[datetime, int], list[Notice]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for notice in sorted(rows, key=lambda row: (row.event, row.revision, row.publication, row.area,
                                                 row.asset, row.status, str(row.start), str(row.end),
                                                 row.fuel, row.kind, str(row.availability))):
        if notice.event in thermal_events:
            events[notice.event][notice.publication, notice.revision].append(notice)
    return {event: sorted(revisions.items(), reverse=True) for event, revisions in events.items()}


def _capacity_rows(rows: Iterable[dict[str, str]], hierarchy: bool) -> Iterator[Capacity]:
    for row in rows:
        if row['AreaMapCode'] not in AREAS:
            continue
        start = _timestamp(row['ValidityPeriodStart(UTC)'])
        update = _timestamp(row['UpdateTime(UTC)'])
        parent = row['ProductionUnitCode']
        if start is None or update is None:
            raise ValueError(f'Missing capacity validity start or update time for {parent}')
        common = (start, _timestamp(row['ValidityPeriodEnd(UTC)']), update)
        area = row['AreaMapCode']
        if hierarchy:
            fuel = row['ProductionUnitType']
            yield Capacity(
                parent, 'PRODUCTION', area, parent, fuel, fuel,
                _number(row['ProductionUnitInstalledCapacity[MW]']),
                row['ProductionUnitStatus'], *common,
            )
            if row['GenerationUnitCode']:
                yield Capacity(
                    row['GenerationUnitCode'], 'GENERATION', area, parent, fuel,
                    row['GenerationUnitType'], _number(row['GenerationUnitInstalledCapacity[MW]']),
                    row['GenerationUnitStatus'], *common,
                )
        else:
            fuel = row['ProductionType']
            yield Capacity(
                parent, 'PRODUCTION', area, parent, fuel, fuel,
                _number(row['InstalledCapacity[MW]']), row['Status'], *common,
            )


def _index_capacity(rows: Iterable[Capacity]) -> CapacityIndex:
    index = defaultdict(set)
    for row in rows:
        index[row.kind, row.asset].add(row)
    return index


def _matching(index: CapacityIndex, kind: str, asset: str, start: datetime,
             end: datetime) -> set[Capacity]:
    return {
        row for row in index.get((kind, asset), ())
        if row.start <= start and (row.end is None or start < row.end and end <= row.end)
        and row.status == 'COMMISSIONED' and row.mw is not None
    }


def _ratings(candidates: Iterable[Capacity]) -> list[float]:
    return sorted({candidate.mw for candidate in candidates if candidate.mw is not None})


def _count_overlap(grid: Grid, label: str, start: datetime, end: datetime,
                  day_start: datetime) -> None:
    first = (start - day_start) // QUARTER
    after_last = -((day_start - end) // QUARTER)
    grid[label].update(range(first, after_last))


def _inspect_day(day: date, events: Revisions, hierarchy: CapacityIndex,
                per_production: CapacityIndex, german_keys: set[tuple[str, str]],
                examples: dict[str, Example]) -> tuple[int, Grid]:
    begin = datetime.combine(day, time(), BERLIN).astimezone(UTC)
    finish = datetime.combine(day + DAY, time(), BERLIN).astimezone(UTC)
    cutoff = datetime.combine(day - DAY, time(11), BERLIN).astimezone(UTC)
    # Select from all captured months before checking the valid/delivery interval.
    active: list[Segment] = []
    for revisions in events.values():
        for (published, _), rows in revisions:
            if published <= cutoff:
                active.extend(
                    (row, max(begin, row.start), min(finish, row.end))
                    for row in rows
                    if row.status == 'Active' and row.fuel in FUELS.values()
                    and row.start is not None and row.end is not None
                    and row.start < finish and begin < row.end
                )
                break
    grid: Grid = defaultdict(set)
    by_asset: dict[tuple[str, str], list[Segment]] = defaultdict(list)
    parent_child: dict[str, dict[str, list[Segment]]] = defaultdict(lambda: defaultdict(list))

    def flag(label: str, row: Notice, start: datetime, end: datetime,
             detail: object = None) -> None:
        _count_overlap(grid, label, start, end, begin)
        if label not in examples:
            examples[label] = {'delivery': str(day), 'asset': row.asset, 'event': row.event,
                               'revision': row.revision, 'area': row.area, 'fuel': row.fuel,
                               'reported_available_mw': row.availability, 'detail': detail}

    for row, start, end in active:
        flag('has_zone_or_german_control_area_candidate_notice', row, start, end)
        if (row.kind, row.asset) not in german_keys:
            flag('zone_notice_without_german_control_area_evidence', row, start, end)
            continue
        flag('has_german_control_area_backed_notice', row, start, end)
        candidates = _matching(hierarchy, row.kind, row.asset, start, end)
        if not any(c.update <= cutoff for c in candidates):
            flag('no_eligible_registry_row', row, start, end)
        if not candidates:
            flag('no_commissioned_latest_registry_match', row, start, end)
            if row.availability is not None and row.availability > 0:
                flag('positive_availability_without_commissioned_latest_match', row, start, end)
        else:
            mw = _ratings(candidates)
            if row.availability is not None and row.availability > mw[-1]:
                flag('available_above_all_registry_mw', row, start, end, mw)
            different_parent_fuels = sorted({c.parent_fuel for c in candidates if
                                             c.parent_fuel != c.fuel})
            if different_parent_fuels:
                flag('mixed_parent_and_child_fuels', row, start, end, different_parent_fuels)
            parents = sorted({c.parent for c in candidates})
            for parent in parents:
                parent_child[parent][row.kind].append((row, start, end))
        if row.kind == 'PRODUCTION':
            reference = _matching(per_production, row.kind, row.asset, start, end)
            if not any(c.update <= cutoff for c in reference):
                flag('no_eligible_per_production_row_for_parent_notice', row, start, end)
        by_asset[row.kind, row.asset].append((row, start, end))
    for segments in by_asset.values():
        for (a, a_start, a_end), (b, b_start, b_end) in combinations(segments, 2):
            start, end = max(a_start, b_start), min(a_end, b_end)
            if a.event != b.event and start < end:
                flag('overlapping_events_same_asset', a, start, end, b.event)
                if (a.fuel == b.fuel and a.availability is not None and b.availability is not None
                        and a.availability != b.availability):
                    flag('overlapping_same_asset_different_limits', a, start, end, {
                        'other_event': b.event, 'other_available_mw': b.availability,
                        'minimum_available_mw': min(a.availability, b.availability),
                    })
    for groups in parent_child.values():
        for a, a_start, a_end in groups['PRODUCTION']:
            for b, b_start, b_end in groups['GENERATION']:
                start, end = max(a_start, b_start), min(a_end, b_end)
                if start < end:
                    flag('overlapping_parent_and_child_limits', a, start, end, b.asset)
                    bounds = _joint_reduction_bounds(a, b, start, end, hierarchy)
                    if bounds is not None:
                        flag('overlapping_hierarchy_sum_exceeds_minimum_joint_reduction',
                             a, start, end, bounds)
    return (finish - begin) // QUARTER, grid


def _joint_reduction_bounds(parent: Notice, child: Notice, start: datetime, end: datetime,
                           hierarchy: CapacityIndex) -> dict[str, str | float] | None:
    # Two compatible limits can overlap. Their maximum is the smallest total reduction
    # consistent with both. Their sum assumes separate losses and can exceed the total.
    if parent.fuel != child.fuel or parent.availability is None or child.availability is None:
        return None
    parent_mw = {row.mw for row in _matching(hierarchy, parent.kind, parent.asset, start, end)}
    child_mw = {row.mw for row in _matching(hierarchy, child.kind, child.asset, start, end)}
    if len(parent_mw) != 1 or len(child_mw) != 1:
        return None
    p, c = parent_mw.pop(), child_mw.pop()
    if (p is None or c is None or p < c
            or not 0 <= parent.availability <= p or not 0 <= child.availability <= c):
        return None
    parent_loss = p - parent.availability
    child_loss = c - child.availability
    if min(parent_loss, child_loss) <= 0:
        return None
    return {
        'child_asset': child.asset, 'child_event': child.event,
        'parent_reduction_mw': round(parent_loss, 6), 'child_reduction_mw': round(child_loss, 6),
        'minimum_joint_mw': round(max(parent_loss, child_loss), 6),
        'naive_sum_mw': round(parent_loss + child_loss, 6),
    }


def _date_ranges(days: list[date]) -> list[str]:
    return [
        str(group[0]) if len(group) == 1 else f'{group[0]}..{group[-1]}'
        for _, dates in groupby(enumerate(days), key=lambda item: item[1].toordinal() - item[0])
        if (group := [day for _, day in dates])
    ]


def _inspect_rest(paths: Iterable[Path], hierarchy: CapacityIndex,
                 notice_fuels: dict[tuple[str, int, str], set[str]]) -> dict[str, object]:
    summary: dict[str, object] = {}
    for path in paths:
        counts: Counter[str] = Counter()
        examples: dict[str, Example] = {}
        with ZipFile(path) as archive:
            for member in archive.namelist():
                doc = ElementTree.fromstring(archive.read(member))
                for node in doc.iter():
                    node.tag = node.tag.split('}')[-1]
                for series in doc.findall('TimeSeries'):
                    if series.findtext('biddingZone_Domain.mRID') != ZONE:
                        continue
                    resource = 'production_RegisteredResource.'
                    fuel = FUELS.get(series.findtext(resource + 'pSRType.psrType', default=''))
                    counts['all_zone_timeseries'] += 1
                    if fuel is None:
                        continue
                    counts['thermal_zone_timeseries'] += 1
                    parent = series.findtext(resource + 'mRID')
                    child = series.findtext(resource + 'pSRType.powerSystemResources.mRID')
                    kind = 'GENERATION' if child else 'PRODUCTION'
                    asset = child or parent
                    event = doc.findtext('mRID')
                    revision = doc.findtext('revisionNumber')
                    if not asset or not event or not revision:
                        raise ValueError(f'Missing identifiers in {path.name} {member}')
                    file_fuels = notice_fuels.get((event, int(revision), asset), set()) - {''}
                    if file_fuels:
                        counts['present_in_file_library_by_event_revision_asset'] += 1
                    if file_fuels and fuel not in file_fuels:
                        counts['xml_fuel_disagrees_with_same_file_library_revision'] += 1
                        examples.setdefault('file_library_fuel_disagreement', {
                            'event': event, 'revision': int(revision), 'asset': asset,
                            'xml_fuel': fuel, 'file_library_fuels': sorted(file_fuels),
                        })
                    nominal_field = series.find(resource + 'pSRType.powerSystemResources.nominalP')
                    nominal = _number(nominal_field.text) if nominal_field is not None else None
                    if nominal_field is None or nominal is None or nominal_field.get('unit') != 'MAW':
                        counts['missing_nominal_mw'] += 1
                        continue
                    counts['child_id_and_nominal_mw' if child else 'parent_only_nominal_mw'] += 1
                    publication = _timestamp(doc.findtext('createdDateTime'))
                    start = _timestamp(doc.findtext('unavailability_Time_Period.timeInterval/start'))
                    if publication is None or start is None:
                        raise ValueError(f'Missing event time in {path.name} {member}')
                    lookup = _matching(hierarchy, kind, asset, start, start)
                    if not any(row.update <= publication for row in lookup):
                        counts['no_registry_row_by_document_creation'] += 1
                    available = []
                    for point in series.findall('Available_Period/Point/quantity'):
                        if point.text is None:
                            raise ValueError(f'Missing available MW in {path.name} {member}')
                        available.append(float(point.text))
                    if available and max(available) > nominal:
                        counts['available_above_xml_nominal_mw'] += 1
                    if lookup and all(row.mw != nominal for row in lookup):
                        counts['xml_nominal_mw_disagrees_with_latest_registry'] += 1
                        examples.setdefault('latest_registry_nominal_mw_disagreement', {
                            'event': event, 'revision': int(revision), 'asset': asset,
                            'xml_nominal_mw': nominal, 'registry_mw': _ratings(lookup),
                        })
                    if any(row.mw == nominal and row.parent == parent and row.fuel == fuel
                           for row in lookup):
                        counts['nominal_parent_fuel_agree_latest_registry_at_event_start'] += 1
                    elif lookup:
                        counts['nominal_parent_or_fuel_disagree_latest_registry_at_event_start'] += 1
                        examples.setdefault('latest_registry_disagreement', {
                            'event': doc.findtext('mRID'), 'revision': doc.findtext('revisionNumber'),
                            'event_start': str(start), 'created': str(publication),
                            'parent': parent, 'child': child, 'fuel': fuel, 'xml_nominal_mw': nominal,
                            'registry_mw': _ratings(lookup),
                            'registry_parent': sorted({c.parent for c in lookup}),
                            'registry_fuel': sorted({c.fuel for c in lookup}),
                        })
                    else:
                        counts['no_latest_registry_row_at_event_start'] += 1
        summary[path.name] = {'counts': counts, 'examples': examples}
    return summary


if __name__ == '__main__':
    main()
