"""Resolve the Planning Center Giving labels used to categorize imported donations."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from target_planningcenter.client import PlanningCenterSink

LABELS_ENDPOINT = "/giving/v2/labels"


def label_slug(value: object) -> str | None:
    """Normalize label text the way Planning Center stores it: lowercase words joined by dashes."""
    slug = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")
    return slug or None


class LabelResolver:
    """Find or create a Giving label, caching each slug for the whole run.

    Labels are how an imported donation gets marked as recurring: Giving's RecurringDonation
    records are read-only, and ``recurring_donation`` is not an assignable relationship, so a
    label is the only supported way to flag the donation. Labels show only in the Giving admin
    interface, never to donors.
    """

    def __init__(self, sink: PlanningCenterSink) -> None:
        """Bind the resolver to the sink it issues Giving API requests through."""
        self._sink = sink
        self._cache: dict[str, str | None] = {}

    def resolve(self, slug: str) -> str | None:
        """Return the label's ID, adding the label to Planning Center when it is missing."""
        if slug not in self._cache:
            self._cache[slug] = self._find(slug) or self._create(slug)
        return self._cache[slug]

    def _find(self, slug: str) -> str | None:
        response = self._sink.request_api("GET", LABELS_ENDPOINT, params={"where[slug]": slug})
        records = response.json().get("data") or []
        return next(
            (str(record["id"]) for record in records if record.get("id") is not None),
            None,
        )

    def _create(self, slug: str) -> str | None:
        response = self._sink.request_api(
            "POST",
            LABELS_ENDPOINT,
            request_data={"data": {"type": "Label", "attributes": {"slug": slug}}},
        )
        label_id = self._sink.response_resource_id(response.json())
        if label_id:
            self._sink.logger.info("Created Planning Center giving label %s (%s)", slug, label_id)
        return label_id
