"""Map Pushpay payments to Planning Center donor and donation payloads.

Required environment variables:
    PLANNINGCENTER_PAYMENT_SOURCE_ID: Planning Center's Pushpay PaymentSource ID.
    PLANNINGCENTER_DEFAULT_FUND_ID: Fallback Planning Center Fund ID.

Optional JSON object environment variables:
    PLANNINGCENTER_FUND_ID_MAP: Pushpay fund key/code/name to Planning Center Fund ID.
    PLANNINGCENTER_PERSON_ID_MAP: Pushpay community member key, payer key, or email to
        Planning Center Person ID.
    PLANNINGCENTER_DONATION_ID_MAP: Pushpay payment token or transaction ID to Planning
        Center Donation ID.

PLANNINGCENTER_BATCH_ID can supply the batch per record. It may be omitted when batch_id
is configured on target-planningcenter.
"""

from __future__ import annotations

import ast
import json
import os
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

import gluestick as gs
import pandas as pd

ROOT_DIR = os.environ.get("ROOT_DIR", ".")
INPUT_DIR = os.path.join(ROOT_DIR, "sync-output")
OUTPUT_DIR = os.path.join(ROOT_DIR, "etl-output")

SUCCESS_STATUSES = {"completed", "success", "succeeded"}
PAYMENT_METHODS = {
    "ach": "ach",
    "bank": "ach",
    "bankaccount": "ach",
    "banktransfer": "ach",
    "cash": "cash",
    "check": "check",
    "creditcard": "card",
    "debitcard": "card",
    "card": "card",
}


def parse_nested(value: Any, expected_type: type) -> Any:
    """Parse object values serialized by CSV without using unsafe evaluation."""
    if isinstance(value, expected_type):
        return value
    if value is None or (not isinstance(value, (dict, list)) and pd.isna(value)):
        return expected_type()
    if not isinstance(value, str) or not value.strip():
        return expected_type()

    for parser in (json.loads, ast.literal_eval):
        try:
            parsed = parser(value)
        except (SyntaxError, ValueError, TypeError, json.JSONDecodeError):
            continue
        if isinstance(parsed, expected_type):
            return parsed
    return expected_type()


def json_id_map(name: str) -> dict[str, str]:
    """Read an optional JSON mapping of source values to Planning Center IDs."""
    raw_value = os.environ.get(name)
    if not raw_value:
        return {}
    try:
        value = json.loads(raw_value)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{name} must contain a valid JSON object") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{name} must contain a JSON object")
    return {str(key): str(item) for key, item in value.items()}


def text(value: Any) -> str | None:
    """Return a normalized non-empty string."""
    if value is None or (not isinstance(value, (dict, list)) and pd.isna(value)):
        return None
    normalized = str(value).strip()
    return normalized or None


def payment_method(value: Any) -> str:
    """Convert Pushpay payment method names to Planning Center values."""
    raw_value = text(value)
    if not raw_value:
        raise ValueError("Pushpay payment is missing paymentMethodType")
    normalized = re.sub(r"[^a-z]", "", raw_value.lower())
    mapped_value = PAYMENT_METHODS.get(normalized)
    if not mapped_value:
        raise ValueError(f"Unsupported Pushpay payment method: {raw_value}")
    return mapped_value


def amount_cents(amount: dict[str, Any]) -> int:
    """Convert a Pushpay decimal amount to integer cents."""
    raw_amount = amount.get("amount")
    try:
        return int((Decimal(str(raw_amount)) * 100).quantize(Decimal("1"), ROUND_HALF_UP))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid Pushpay payment amount: {raw_amount}") from exc


def resolve_fund_id(fund: dict[str, Any], fund_id_map: dict[str, str]) -> str:
    """Resolve a Pushpay fund using key, code, name, then the configured fallback."""
    for field in ("key", "code", "name"):
        source_value = text(fund.get(field))
        if source_value and source_value in fund_id_map:
            return fund_id_map[source_value]

    default_fund_id = text(os.environ.get("PLANNINGCENTER_DEFAULT_FUND_ID"))
    if default_fund_id:
        return default_fund_id
    raise ValueError(
        "No Planning Center fund matches this Pushpay payment. Set "
        "PLANNINGCENTER_FUND_ID_MAP or PLANNINGCENTER_DEFAULT_FUND_ID."
    )


def resolve_person_id(
    payer: dict[str, Any],
    community_member: dict[str, Any],
    person_id_map: dict[str, str],
) -> str | None:
    """Resolve an existing Planning Center person from stable Pushpay identifiers."""
    candidates = (
        community_member.get("key"),
        payer.get("key"),
        payer.get("emailAddress"),
    )
    for candidate in candidates:
        source_value = text(candidate)
        if source_value and source_value in person_id_map:
            return person_id_map[source_value]
    return None


def donor_payload(
    payer: dict[str, Any],
    community_member: dict[str, Any],
    person_id_map: dict[str, str],
) -> dict[str, Any] | None:
    """Build a Planning Center Person payload from a Pushpay payer."""
    first_name = text(payer.get("firstName"))
    last_name = text(payer.get("lastName"))
    full_name = text(payer.get("fullName"))

    if not first_name and not last_name and full_name:
        first_name, _, last_name = full_name.partition(" ")
        last_name = last_name or None
    if not first_name and not last_name:
        return None

    attributes = {
        key: value
        for key, value in {"first_name": first_name, "last_name": last_name}.items()
        if value
    }
    data: dict[str, Any] = {"type": "Person", "attributes": attributes}
    person_id = resolve_person_id(payer, community_member, person_id_map)
    if person_id:
        data["id"] = person_id
    return {"data": data}


def donation_payload(
    row: pd.Series,
    payer: dict[str, Any],
    community_member: dict[str, Any],
    fund_id_map: dict[str, str],
    person_id_map: dict[str, str],
    donation_id_map: dict[str, str],
) -> dict[str, Any]:
    """Build a Planning Center Donation payload from a Pushpay payment."""
    payment_source_id = text(os.environ.get("PLANNINGCENTER_PAYMENT_SOURCE_ID"))
    if not payment_source_id:
        raise ValueError("PLANNINGCENTER_PAYMENT_SOURCE_ID is required for Payments")

    amount = parse_nested(row.get("amount"), dict)
    fund = parse_nested(row.get("fund"), dict)
    card = parse_nested(row.get("card"), dict)
    person_id = resolve_person_id(payer, community_member, person_id_map)

    attributes: dict[str, Any] = {
        "payment_method": payment_method(row.get("paymentMethodType")),
        "received_at": text(row.get("givenOn")) or text(row.get("createdOn")),
    }
    payment_brand = text(card.get("brand"))
    if payment_brand:
        attributes["payment_brand"] = payment_brand
    card_reference = text(card.get("reference"))
    if card_reference:
        last_four = "".join(re.findall(r"\d", card_reference))[-4:]
        if len(last_four) == 4:
            attributes["payment_last4"] = last_four

    relationships: dict[str, Any] = {
        "payment_source": {
            "data": {"type": "PaymentSource", "id": payment_source_id},
        }
    }
    if person_id:
        relationships["person"] = {"data": {"type": "Person", "id": person_id}}

    data: dict[str, Any] = {
        "type": "Donation",
        "attributes": {key: value for key, value in attributes.items() if value},
        "relationships": relationships,
    }
    source_payment_id = text(row.get("paymentToken"))
    transaction_id = text(row.get("transactionId"))
    donation_id = next(
        (
            donation_id_map[candidate]
            for candidate in (source_payment_id, transaction_id)
            if candidate and candidate in donation_id_map
        ),
        None,
    )
    if donation_id:
        data["id"] = donation_id

    payload: dict[str, Any] = {
        "data": data,
        "included": [
            {
                "type": "Designation",
                "attributes": {"amount_cents": amount_cents(amount)},
                "relationships": {
                    "fund": {
                        "data": {
                            "type": "Fund",
                            "id": resolve_fund_id(fund, fund_id_map),
                        }
                    }
                },
            }
        ],
    }
    batch_id = text(os.environ.get("PLANNINGCENTER_BATCH_ID"))
    if batch_id:
        payload["batch_id"] = batch_id
    return payload


def transform_payments(payments: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Transform successful Pushpay payments into Donors and Payments streams."""
    fund_id_map = json_id_map("PLANNINGCENTER_FUND_ID_MAP")
    person_id_map = json_id_map("PLANNINGCENTER_PERSON_ID_MAP")
    donation_id_map = json_id_map("PLANNINGCENTER_DONATION_ID_MAP")
    donors: list[dict[str, Any]] = []
    donations: list[dict[str, Any]] = []
    seen_donors: set[str] = set()

    for _, row in payments.iterrows():
        status = (text(row.get("status")) or "").lower()
        if status not in SUCCESS_STATUSES:
            print(f"Skipping Pushpay payment with status {status or 'missing'}")
            continue

        payer = parse_nested(row.get("payer"), dict)
        community_member = parse_nested(row.get("communityMember"), dict)
        donor = donor_payload(payer, community_member, person_id_map)
        donor_key = next(
            (
                text(candidate)
                for candidate in (
                    community_member.get("key"),
                    payer.get("key"),
                    payer.get("emailAddress"),
                    payer.get("fullName"),
                )
                if text(candidate)
            ),
            None,
        )
        if donor and donor_key and donor_key not in seen_donors:
            donors.append(donor)
            seen_donors.add(donor_key)

        donations.append(
            donation_payload(
                row,
                payer,
                community_member,
                fund_id_map,
                person_id_map,
                donation_id_map,
            )
        )

    return pd.DataFrame(donors), pd.DataFrame(donations)


def main() -> None:
    """Read Pushpay sync output and write Planning Center Singer streams."""
    reader = gs.Reader(dir=INPUT_DIR)
    payments = reader.get("payments", default=pd.DataFrame(), catalog_types=False)
    if payments.empty:
        print("No Pushpay payments found")
        return

    donors, donations = transform_payments(payments)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    if not donors.empty:
        gs.to_export(donors, "Donors", OUTPUT_DIR)
    if not donations.empty:
        gs.to_export(donations, "Payments", OUTPUT_DIR)


if __name__ == "__main__":
    main()
