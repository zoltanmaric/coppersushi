"""Track collector incidents by publisher, delivery date and zone."""

from datetime import UTC, datetime
import logging
import os
from typing import Annotated, Any, Literal, Protocol
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import boto3
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError
from pydantic import AwareDatetime, BaseModel, Field, field_validator

from coppersushi.pipelines.market_data.data_sources.market_incident_evidence import MarketEvidence, read_evidence

_LOG = logging.getLogger(__name__)
_LOG.setLevel(logging.INFO)
_SERIALIZER = TypeSerializer()
_DESERIALIZER = TypeDeserializer()
_MARKET_TZ = ZoneInfo("Europe/Berlin")
# The claim outlives the sender's 30-second Lambda timeout.
_SEND_CLAIM_SECONDS = 60


class _TableClient(Protocol):
    def get_item(self, **request: Any) -> dict: ...
    def transact_write_items(self, **request: Any) -> dict: ...
    def update_item(self, **request: Any) -> dict: ...


class _TopicClient(Protocol):
    def publish(self, *, TopicArn: str, Subject: str, Message: str) -> dict: ...


class _Incident(BaseModel):
    """The latest evidence and email transition for one collector scope."""

    version: UUID
    latest: MarketEvidence
    opened_at: AwareDatetime | None
    last_transition: UUID | None


class _Transition(BaseModel):
    """One durable email with a stable identity and optional predecessor."""

    transition_id: UUID
    previous: UUID | None
    status: Literal["ALARM", "RECOVERED"]
    evidence: MarketEvidence
    sent_at: AwareDatetime | None = None


class _Key(BaseModel):
    """The table key of a pending email, also accepted for operator redrive."""

    scope: Annotated[str, Field(min_length=1)]
    record: UUID


class _StreamData(BaseModel):
    """The record key and sequence used to process and retry a stream item."""

    keys: _Key = Field(alias="Keys")
    sequence: str = Field(alias="SequenceNumber")

    @field_validator("keys", mode="before")
    @classmethod
    def decode_keys(cls, value: dict) -> dict:
        return _decode(value)


class _StreamRecord(BaseModel):
    dynamodb: _StreamData


def _attributes(model: BaseModel) -> dict:
    return {name: _SERIALIZER.serialize(value) for name, value in model.model_dump(mode="json").items()}


def _decode(attributes: dict) -> dict:
    return {name: _DESERIALIZER.deserialize(value) for name, value in attributes.items()}


def _key(scope: str, record: str) -> dict:
    return {"scope": {"S": scope}, "record": {"S": record}}


def _get(client: _TableClient, table: str, scope: str, record: str) -> dict | None:
    response = client.get_item(TableName=table, Key=_key(scope, record), ConsistentRead=True)
    return _decode(response["Item"]) if "Item" in response else None


def _scope(evidence: MarketEvidence, *, test: bool) -> str:
    prefix = "test/" if test else ""
    return f"{prefix}{evidence.publisher}/{evidence.delivery_day}/{evidence.zone}"


def handler(event: dict, _context: object) -> None:
    """Apply exhausted invocation and archived edition evidence to alert state."""
    bucket = os.environ["COPPERSUSHI_CACHE_BUCKET"]
    table = os.environ["COPPERSUSHI_MARKET_INCIDENT_TABLE"]
    test = event.get("notification_test") is True
    evidence = read_evidence(boto3.client("s3"), bucket, event)
    if evidence:
        dynamodb = boto3.client("dynamodb")
        for observation in evidence:
            _apply(dynamodb, table, observation, test=test)


def _apply(client: _TableClient, table: str, evidence: MarketEvidence, *, test: bool) -> None:
    scope = _scope(evidence, test=test)
    for _ in range(5):
        item = _get(client, table, scope, "state")
        previous = _Incident.model_validate(item) if item else None
        latest = previous.latest if previous and previous.latest.observed_at > evidence.observed_at else evidence
        opened_at = previous.opened_at if previous else None
        last_transition = previous.last_transition if previous else None
        transitions: list[_Transition] = []
        if evidence.kind == "failure":
            if previous and previous.latest.observed_at >= evidence.observed_at:
                return
            if opened_at is None:
                opened_at = evidence.observed_at
                transitions.append(_transition("ALARM", evidence, last_transition))
        elif opened_at is not None and evidence.observed_at > opened_at:
            recovery = _transition("RECOVERED", evidence, last_transition)
            transitions.append(recovery)
            opened_at = None
            if latest.kind == "failure":
                # A newer failed poll can arrive before this archive event.
                # Resolve the original incident and open one for the later failure.
                opened_at = latest.observed_at
                transitions.append(_transition("ALARM", latest, recovery.transition_id))
        elif previous and previous.latest.observed_at >= evidence.observed_at:
            return

        writes = []
        for transition in transitions:
            last_transition = transition.transition_id
            writes.append({"Put": {
                "TableName": table,
                "Item": _key(scope, str(last_transition)) | _attributes(transition),
                "ConditionExpression": "attribute_not_exists(#record)",
                "ExpressionAttributeNames": {"#record": "record"},
            }})

        state = _Incident(version=uuid4(), latest=latest, opened_at=opened_at, last_transition=last_transition)
        condition = {"ConditionExpression": "attribute_not_exists(#version)",
                     "ExpressionAttributeNames": {"#version": "version"}}
        if previous:
            condition = {"ConditionExpression": "#version = :previous",
                         "ExpressionAttributeNames": {"#version": "version"},
                         "ExpressionAttributeValues": {":previous": {"S": str(previous.version)}}}
        writes.insert(0, {"Put": {
            "TableName": table, "Item": _key(scope, "state") | _attributes(state), **condition,
        }})

        try:
            client.transact_write_items(TransactItems=writes)
        except ClientError as error:
            reasons = error.response.get("CancellationReasons", ())
            if error.response["Error"]["Code"] != "TransactionCanceledException" or not any(
                reason.get("Code") in {"ConditionalCheckFailed", "TransactionConflict"} for reason in reasons
            ):
                raise
            continue
        for transition in transitions:
            _LOG.info("market_incident_transition scope=%s status=%s transition_id=%s",
                      scope, transition.status, transition.transition_id)
        return
    raise RuntimeError(f"Concurrent updates prevented applying market evidence to {scope}")


def _transition(status: Literal["ALARM", "RECOVERED"], evidence: MarketEvidence,
                previous: UUID | None) -> _Transition:
    return _Transition(transition_id=uuid4(), previous=previous, status=status, evidence=evidence)


def notify(event: dict, _context: object) -> dict:
    """Deliver pending transitions from DynamoDB Streams or an operator redrive."""
    client = boto3.client("dynamodb")
    sns = boto3.client("sns")
    table = os.environ["COPPERSUSHI_MARKET_INCIDENT_TABLE"]
    topic = os.environ["COPPERSUSHI_MARKET_ALERT_TOPIC"]
    if "Records" not in event:
        _deliver(client, sns, table, topic, _Key.model_validate(event))
        return {"batchItemFailures": []}

    for record in event["Records"]:
        entry = _StreamRecord.model_validate(record).dynamodb
        try:
            _deliver(client, sns, table, topic, entry.keys)
        except Exception:
            _LOG.exception("market_incident_send_failed scope=%s transition_id=%s",
                           entry.keys.scope, entry.keys.record)
            # The stream retries this sequence and all following records in the batch.
            return {"batchItemFailures": [{"itemIdentifier": entry.sequence}]}
    return {"batchItemFailures": []}


def _deliver(client: _TableClient, sns: _TopicClient, table: str, topic: str, key: _Key) -> None:
    test = key.scope.startswith("test/")
    pending = []
    record: UUID | None = key.record
    while record is not None:
        item = _get(client, table, key.scope, str(record))
        transition = _Transition.model_validate(item)
        if transition.transition_id != record or _scope(transition.evidence, test=test) != key.scope:
            raise ValueError(f"Market alert transition does not match key {key.scope}/{record}")
        if transition.sent_at is not None:
            break
        pending.append(transition)
        record = transition.previous

    # DynamoDB Streams can deliver records for distinct transition keys out of
    # order. Send pending predecessors here so the stream can keep advancing.
    for transition in reversed(pending):
        record = transition.transition_id
        claim = _claim(client, table, key.scope, record)
        if claim is None:
            continue
        subject, message = _email(transition, test=test)
        response = sns.publish(TopicArn=topic, Subject=subject, Message=message)
        client.update_item(
            TableName=table, Key=_key(key.scope, str(record)),
            UpdateExpression="SET sent_at = :sent, sns_message_id = :message REMOVE claim_token, claim_until",
            ConditionExpression="claim_token = :token",
            ExpressionAttributeValues={
                ":token": {"S": str(claim)},
                ":sent": {"S": datetime.now(tz=UTC).isoformat()},
                ":message": {"S": response["MessageId"]},
            },
        )
        _LOG.info("market_incident_sent scope=%s transition_id=%s sns_message_id=%s",
                  key.scope, record, response["MessageId"])


def _claim(client: _TableClient, table: str, scope: str, record: UUID) -> UUID | None:
    claim = uuid4()
    now = int(datetime.now(tz=UTC).timestamp())
    try:
        client.update_item(
            TableName=table, Key=_key(scope, str(record)),
            UpdateExpression="SET claim_token = :token, claim_until = :expiry",
            ConditionExpression="attribute_exists(transition_id) AND attribute_type(sent_at, :pending) "
                                "AND (attribute_not_exists(claim_until) OR claim_until <= :now)",
            ExpressionAttributeValues={
                ":token": {"S": str(claim)}, ":pending": {"S": "NULL"},
                ":now": {"N": str(now)}, ":expiry": {"N": str(now + _SEND_CLAIM_SECONDS)},
            },
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        saved = _Transition.model_validate(_get(client, table, scope, str(record)))
        if saved.sent_at is not None:
            return None
        raise RuntimeError(f"Market alert send already claimed for {scope}/{record}") from None
    return claim


def _email(transition: _Transition, *, test: bool) -> tuple[str, str]:
    evidence = transition.evidence
    publisher = {
        "smard": "SMARD", "entsoe": "ENTSO-E", "electricity_maps": "Electricity Maps", "jao": "JAO",
    }[evidence.publisher]
    name = f"{publisher} {evidence.zone} {evidence.delivery_day}"
    when = evidence.observed_at.astimezone(_MARKET_TZ).strftime("%Y-%m-%d %H:%M:%S %Z")
    description = evidence.diagnostic or "The archive contains a complete edition for this scope."
    subject_status = "TRIGGERED" if transition.status == "ALARM" else transition.status
    label = f"TEST {subject_status}" if test else subject_status
    return f"[{label}] {name}", (
        f"{name}\n{transition.status} at {when}\n\n"
        f"{description}\n\nEvidence {evidence.evidence_id}\nTransition {transition.transition_id}"
    )
