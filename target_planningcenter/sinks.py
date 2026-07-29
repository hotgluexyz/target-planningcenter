"""PlanningCenter target sink class, which handles writing streams."""

from __future__ import annotations

import ast
import json
from copy import deepcopy
from typing import Any

from target_planningcenter.client import PlanningCenterRecordSink
from target_planningcenter.labels import label_slug
from target_planningcenter.people import ResolvedPerson, donor_label

DONOR_KEY = "donor"
RECURRING_KEY = "recurring"
DEFAULT_RECURRING_LABEL = "recurring"
TRUTHY = {"true", "t", "yes", "y", "1"}


def parse_donor(value: object) -> dict[str, Any] | None:
    """Read the donor block, which some ETL output formats deliver as a serialized string."""
    if isinstance(value, dict):
        return value or None
    if not isinstance(value, str) or not value.strip():
        return None
    for parser in (json.loads, ast.literal_eval):
        try:
            parsed = parser(value)
        except (SyntaxError, ValueError, TypeError):
            continue
        if isinstance(parsed, dict):
            return parsed or None
    return None


def donor_from_person(payload: dict) -> dict[str, Any]:
    """Derive donor match fields from a JSON:API Person payload."""
    attributes = dict((payload.get("data") or {}).get("attributes") or {})
    return {
        "first_name": attributes.get("first_name"),
        "last_name": attributes.get("last_name"),
        "attributes": attributes,
    }


def is_recurring(value: object) -> bool:
    """Read the recurring flag, which some ETL output formats deliver as a string."""
    if isinstance(value, str):
        return value.strip().lower() in TRUTHY
    return bool(value)


def add_relationship(
    data: dict,
    name: str,
    value: dict[str, Any] | list[dict[str, Any]],
) -> None:
    """Add one JSON:API relationship, keeping the ones the ETL already set."""
    data["relationships"] = {**(data.get("relationships") or {}), name: {"data": value}}


def has_person(data: dict) -> bool:
    """Report whether a Donation payload already names its donor."""
    if (data.get("attributes") or {}).get("person_id") is not None:
        return True
    person = (data.get("relationships") or {}).get("person")
    if not isinstance(person, dict):
        return False
    return isinstance(person.get("data"), dict) and person["data"].get("id") is not None


class DonorsSink(PlanningCenterRecordSink):
    """Create or update Planning Center people used as Giving donors."""

    name = "Donors"
    endpoint = "/people/v2/people"

    def upsert_record(self, record: dict, _context: dict) -> tuple[str | None, bool, dict]:
        payload = deepcopy(record)
        donor = {**donor_from_person(payload), **(parse_donor(payload.pop(DONOR_KEY, None)) or {})}
        person_id = self.resource_id(payload)

        if person_id:
            self.request_api("PATCH", f"{self.endpoint}/{person_id}", request_data=payload)
            return person_id, True, {"updated": True}

        resolved = self.person_resolver.resolve(donor)
        if not resolved.person_id:
            msg = f"Cannot create a Planning Center person for {donor_label(donor)}"
            raise ValueError(msg)
        state_updates = {} if resolved.created else {"existing": True}
        return resolved.person_id, True, state_updates


class PaymentsSink(PlanningCenterRecordSink):
    """Create or update Planning Center Giving donations."""

    name = "Payments"
    endpoint = "/giving/v2/donations"

    def preprocess_record(self, record: dict, _context: dict) -> dict:
        """Add the relationships Giving needs: the donor, and a label for recurring gifts."""
        payload = deepcopy(record)
        donor = parse_donor(payload.pop(DONOR_KEY, None))
        recurring = is_recurring(payload.pop(RECURRING_KEY, False))
        data = payload.get("data")
        if not isinstance(data, dict):
            return payload

        if not has_person(data):
            self.attach_person(data, donor)
        if recurring:
            self.attach_recurring_label(data)
        return payload

    def attach_person(self, data: dict, donor: dict[str, Any] | None) -> None:
        """Credit the donor, without whom Giving files the donation under "Anonymous Donor"."""
        resolved = self.resolve_donor(donor)
        if not resolved.person_id:
            self.logger.warning(
                "No Planning Center person for %s, so Giving will show this donation as an "
                "Anonymous Donor",
                donor_label(donor),
            )
            return
        add_relationship(data, "person", {"type": "Person", "id": resolved.person_id})

    def attach_recurring_label(self, data: dict) -> None:
        """Mark a scheduled Pushpay gift, since Giving's recurring donations are read-only.

        Planning Center cannot create a RecurringDonation through the API, so a label is the
        only supported way to tell these donations apart from one-off gifts.
        """
        slug = label_slug(self.config.get("recurring_label", DEFAULT_RECURRING_LABEL))
        label_id = self.label_resolver.resolve(slug) if slug else None
        if not label_id:
            self.logger.warning(
                "No Planning Center giving label %s, so this recurring donation is imported "
                "like a one-off gift",
                slug,
            )
            return
        add_relationship(data, "labels", [{"type": "Label", "id": label_id}])

    def resolve_donor(self, donor: dict[str, Any] | None) -> ResolvedPerson:
        """Match the donor, adding them to Planning Center People when configured to."""
        if self.config.get("create_missing_people", True):
            return self.person_resolver.resolve(donor)
        return self.person_resolver.find(donor)

    def upsert_record(self, record: dict, _context: dict) -> tuple[str | None, bool, dict]:
        payload = dict(record)
        batch_id = payload.pop("batch_id", None) or self.config.get("batch_id")
        donation_id = self.resource_id(payload)

        if donation_id:
            method = "PATCH"
            endpoint = f"{self.endpoint}/{donation_id}"
            state_updates = {"updated": True}
        else:
            if not batch_id:
                msg = (
                    "Payments records require a top-level batch_id, or batch_id must be "
                    "set in target config"
                )
                raise ValueError(msg)
            method = "POST"
            endpoint = f"/giving/v2/batches/{batch_id}/donations"
            state_updates = {}

        response = self.request_api(method, endpoint, request_data=payload)
        return donation_id or self.response_resource_id(response.json()), True, state_updates
