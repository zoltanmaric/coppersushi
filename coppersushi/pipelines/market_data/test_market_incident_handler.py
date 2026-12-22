from collections.abc import Callable
from typing import Any, TypedDict
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from botocore.exceptions import ClientError

from coppersushi.pipelines.market_data.data_sources import market_incident_handler as alerts
from coppersushi.pipelines.market_data.data_sources.market_incident_evidence import MarketEvidence

DAY = date(2026, 12, 8)
START = datetime(2026, 12, 7, 13, 3, tzinfo=UTC)


type Item = dict[str, Any]
type IncidentKey = tuple[str, str]


class Observation(TypedDict):
    publisher: str
    zone: str
    delivery_day: date
    observed_at: datetime
    kind: str
    evidence_id: str
    diagnostic: str | None


class IncidentTable:
    """In-memory table preserving the incident transaction boundary."""

    def __init__(self) -> None:
        self.items: dict[IncidentKey, Item] = {}
        self.before_transaction: Callable[[], None] | None = None

    def get_item(self, *, TableName: str, Key: Item, ConsistentRead: bool) -> dict[str, Item]:
        assert ConsistentRead
        item = self.items.get(self.key(Key))
        return {"Item": item.copy()} if item else {}

    def transact_write_items(self, *, TransactItems: list[dict[str, Item]]) -> None:
        if self.before_transaction:
            arrival = self.before_transaction
            self.before_transaction = None
            arrival()
        updates = {}
        for write in TransactItems:
            request = write["Put"]
            item = request["Item"]
            key = self.key(item)
            previous = self.items.get(key)
            wanted = request.get("ExpressionAttributeValues", {}).get(":previous")
            condition = request["ConditionExpression"]
            accepted = previous is None if condition.startswith("attribute_not_exists") else (
                previous is not None and previous["version"] == wanted
            )
            if not accepted:
                raise ClientError({
                    "Error": {"Code": "TransactionCanceledException"},
                    "CancellationReasons": [{"Code": "ConditionalCheckFailed"}],
                }, "TransactWriteItems")
            updates[key] = item
        self.items.update(updates)

    def update_item(self, *, TableName: str, Key: Item, UpdateExpression: str, ConditionExpression: str, ExpressionAttributeValues: Item) -> None:
        item = self.items[self.key(Key)]
        values = ExpressionAttributeValues
        if UpdateExpression.startswith("SET claim_token"):
            if item["sent_at"] != {"NULL": True} or (
                "claim_until" in item and int(item["claim_until"]["N"]) > int(values[":now"]["N"])
            ):
                raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "UpdateItem")
            item.update(claim_token=values[":token"], claim_until=values[":expiry"])
        else:
            assert item.pop("claim_token") == values[":token"]
            item.pop("claim_until")
            item["sent_at"] = values[":sent"]

    def transitions(self) -> list[IncidentKey]:
        return [key for key, item in self.items.items() if "transition_id" in item]

    @staticmethod
    def key(item: Item) -> IncidentKey:
        return item["scope"]["S"], item["record"]["S"]


class EmailTopic:
    def __init__(self) -> None:
        self.outbox: list[tuple[str, str]] = []
        self.unavailable = False
        self.before_publish: Callable[[], None] | None = None

    def publish(self, *, TopicArn: str, Subject: str, Message: str) -> dict[str, str]:
        if self.unavailable:
            raise OSError("SNS unavailable")
        if self.before_publish:
            self.before_publish()
        self.outbox.append((Subject, Message))
        return {"MessageId": str(uuid4())}


@pytest.fixture
def services(monkeypatch: pytest.MonkeyPatch) -> tuple[IncidentTable, EmailTopic]:
    s3 = object()
    table = IncidentTable()
    sns = EmailTopic()
    clients = {"dynamodb": table, "sns": sns, "s3": s3}
    monkeypatch.setattr(alerts.boto3, "client", clients.__getitem__)
    monkeypatch.setenv("COPPERSUSHI_MARKET_INCIDENT_TABLE", "test-table")
    monkeypatch.setenv("COPPERSUSHI_MARKET_ALERT_TOPIC", "test-topic")
    monkeypatch.setenv("COPPERSUSHI_CACHE_BUCKET", "test-archive")

    def read_evidence(client: object, bucket: str, event: dict[str, list[Observation]]) -> tuple[MarketEvidence, ...]:
        assert client is s3 and bucket == "test-archive"
        return tuple(MarketEvidence.model_validate(row) for row in event["observations"])

    monkeypatch.setattr(alerts, "read_evidence", read_evidence)
    return table, sns


def observe(kind: str, minutes: int, *, publisher: str = "smard", zone: str = "DE-LU", day: date = DAY) -> Observation:
    return {
        "publisher": publisher, "zone": zone, "delivery_day": day,
        "observed_at": START + timedelta(minutes=minutes), "kind": kind, "evidence_id": str(uuid4()),
        "diagnostic": "Missing market intervals." if kind == "failure" else None,
    }


def apply(*evidence: Observation) -> None:
    alerts.handler({"observations": evidence}, None)


def stream(*keys: IncidentKey) -> dict[str, Any]:
    records = [
        {"dynamodb": {"Keys": {"scope": {"S": scope}, "record": {"S": record}}, "SequenceNumber": str(i)}}
        for i, (scope, record) in enumerate(keys, 1)
    ]
    return alerts.notify({"Records": records}, None)


@pytest.mark.parametrize(("publisher", "zone"), [
    ("smard", "DE-LU"), ("entsoe", "AT"), ("electricity_maps", "AT"), ("jao", "CORE"),
])
def test_one_alarm_and_verified_recovery(services: tuple[IncidentTable, EmailTopic], publisher: str, zone: str) -> None:
    table, sns = services
    failure = observe("failure", 0, publisher=publisher, zone=zone)
    apply(failure, failure, observe("failure", 1, publisher=publisher, zone=zone))
    apply(observe("complete", 3, publisher=publisher, zone=zone, day=DAY + timedelta(days=1)))
    apply()  # No complete edition was verified for this scope.
    if publisher == "smard":
        apply(observe("complete", 3, publisher="entsoe"))
    if publisher in {"entsoe", "electricity_maps"}:
        apply(observe("complete", 3, publisher=publisher, zone="DE-LU"))
    assert len(table.transitions()) == 1

    recovery = observe("complete", 5, publisher=publisher, zone=zone)
    apply(recovery, recovery, failure)
    first, second = table.transitions()
    assert stream(first, second) == {"batchItemFailures": []}
    stream(first, second)
    alarm, recovered = sns.outbox
    assert alarm[0].startswith("[TRIGGERED]")
    assert recovered[0].startswith("[RECOVERED]")
    assert f"{zone} {DAY}" in alarm[0] and f"{zone} {DAY}" in recovered[0]
    assert failure["evidence_id"] in alarm[1]
    assert recovery["evidence_id"] in recovered[1]


def test_delayed_failure_cannot_reopen_after_newer_recovery(services: tuple[IncidentTable, EmailTopic]) -> None:
    table, _ = services
    apply(observe("complete", 4), observe("failure", 1))
    assert table.transitions() == []
    apply(observe("failure", 5), observe("complete", 7), observe("failure", 6))
    assert len(table.transitions()) == 2


def test_concurrent_state_change_is_reconsidered(services: tuple[IncidentTable, EmailTopic]) -> None:
    table, _ = services
    table.before_transaction = lambda: apply(observe("complete", 5))
    apply(observe("failure", 1))
    assert table.transitions() == []


def test_delivery_retries_and_respects_the_previous_email(services: tuple[IncidentTable, EmailTopic]) -> None:
    table, sns = services
    apply(observe("failure", 1), observe("complete", 3))
    alarm, recovered = table.transitions()
    failure = {"batchItemFailures": [{"itemIdentifier": "1"}]}
    sns.unavailable = True
    assert stream(recovered, alarm) == failure
    assert sns.outbox == []
    sns.unavailable = False
    assert stream(recovered, alarm) == failure
    table.items[alarm]["claim_until"] = {"N": "0"}
    assert stream(recovered, alarm) == {"batchItemFailures": []}
    scope, record = recovered
    alerts.notify({"scope": scope, "record": record}, None)
    assert [subject.split()[0] for subject, _ in sns.outbox] == ["[TRIGGERED]", "[RECOVERED]"]

def test_staged_emails_use_an_isolated_test_scope(services: tuple[IncidentTable, EmailTopic]) -> None:
    table, sns = services
    for evidence in (observe("failure", 0), observe("complete", 3)):
        alerts.handler({"notification_test": True, "observations": [evidence]}, None)
    apply(observe("failure", 1))
    first, second, live = table.transitions()
    assert first[0].startswith("test/") and second[0].startswith("test/")
    assert not live[0].startswith("test/")
    assert stream(first, second, live) == {"batchItemFailures": []}
    assert [subject.split("]")[0] for subject, _ in sns.outbox] == [
        "[TEST TRIGGERED", "[TEST RECOVERED", "[TRIGGERED",
    ]


def test_delayed_complete_edition_closes_incident_before_newer_failure(services: tuple[IncidentTable, EmailTopic]) -> None:
    table, sns = services
    first = observe("failure", 0)
    second = observe("complete", 2)
    third = observe("failure", 3)
    apply(first, third, second, second, first)
    assert len(table.transitions()) == 3
    assert stream(*table.transitions()) == {"batchItemFailures": []}
    assert [subject.split()[0] for subject, _ in sns.outbox] == ["[TRIGGERED]", "[RECOVERED]", "[TRIGGERED]"]
    assert third["evidence_id"] in sns.outbox[-1][1]

def test_concurrent_sender_cannot_publish_the_same_transition(services: tuple[IncidentTable, EmailTopic]) -> None:
    table, sns = services
    apply(observe("failure", 0))
    alarm, = table.transitions()

    def competing_sender() -> None:
        assert stream(alarm) == {"batchItemFailures": [{"itemIdentifier": "1"}]}

    sns.before_publish = competing_sender
    assert stream(alarm) == {"batchItemFailures": []}
    assert len(sns.outbox) == 1
