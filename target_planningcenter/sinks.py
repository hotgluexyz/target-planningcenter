"""PlanningCenter target sink class, which handles writing streams."""

from __future__ import annotations

from target_planningcenter.client import PlanningCenterRecordSink


class DonorsSink(PlanningCenterRecordSink):
    """Create or update Planning Center people used as Giving donors."""

    name = "Donors"
    endpoint = "/people/v2/people"


class PaymentsSink(PlanningCenterRecordSink):
    """Create or update Planning Center Giving donations."""

    name = "Payments"
    endpoint = "/giving/v2/donations"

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

