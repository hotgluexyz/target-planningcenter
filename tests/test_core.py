"""Tests for Planning Center authentication and sink routing."""

from __future__ import annotations

from unittest.mock import Mock

import pytest

from target_planningcenter.sinks import DonorsSink, PaymentsSink
from target_planningcenter.target import TargetPlanningCenter

SAMPLE_CONFIG = {
    "client_id": "test-client-id",
    "client_secret": "test-client-secret",
}


@pytest.fixture
def target() -> TargetPlanningCenter:
    return TargetPlanningCenter(config=SAMPLE_CONFIG)


def _make_sink(
    sink_class: type[DonorsSink | PaymentsSink],
    target: TargetPlanningCenter,
) -> DonorsSink | PaymentsSink:
    return sink_class(
        target=target,
        stream_name=sink_class.name,
        schema={"type": "object", "properties": {}},
        key_properties=[],
    )


def test_authenticator_uses_client_credentials(target: TargetPlanningCenter) -> None:
    sink = _make_sink(DonorsSink, target)

    assert sink.authenticator.auth_headers["Authorization"].startswith("Basic ")


def test_donor_create_uses_people_api(target: TargetPlanningCenter) -> None:
    sink = _make_sink(DonorsSink, target)
    response = Mock()
    response.json.return_value = {"data": {"type": "Person", "id": "42"}}
    sink.request_api = Mock(return_value=response)
    payload = {"data": {"type": "Person", "attributes": {"first_name": "Ada"}}}

    record_id, success, state = sink.upsert_record(payload, {})

    sink.request_api.assert_called_once_with(
        "POST",
        "/people/v2/people",
        request_data=payload,
    )
    assert (record_id, success, state) == ("42", True, {})


def test_payment_create_uses_record_batch_id(target: TargetPlanningCenter) -> None:
    sink = _make_sink(PaymentsSink, target)
    response = Mock()
    response.json.return_value = {"data": {"type": "Donation", "id": "84"}}
    sink.request_api = Mock(return_value=response)
    payload = {
        "batch_id": "12",
        "data": {"type": "Donation", "attributes": {"payment_method": "cash"}},
    }

    record_id, success, state = sink.upsert_record(payload, {})

    sink.request_api.assert_called_once_with(
        "POST",
        "/giving/v2/batches/12/donations",
        request_data={"data": payload["data"]},
    )
    assert (record_id, success, state) == ("84", True, {})


def test_payment_create_requires_batch_id(target: TargetPlanningCenter) -> None:
    sink = _make_sink(PaymentsSink, target)

    with pytest.raises(ValueError, match="require a top-level batch_id"):
        sink.upsert_record({"data": {"type": "Donation"}}, {})
