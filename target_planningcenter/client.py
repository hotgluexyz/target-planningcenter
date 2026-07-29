"""HTTP client and sink base classes for PlanningCenter."""


from __future__ import annotations

from typing import Any

from hotglue_singer_sdk.target_sdk.auth import BasicAuthenticator
from hotglue_singer_sdk.target_sdk.client import HotglueBaseSink, HotglueSink
from target_planningcenter.labels import LabelResolver
from target_planningcenter.people import PersonResolver


class PlanningCenterSink(HotglueBaseSink):
    """PlanningCenter Base target sink class for sinks."""

    base_url = "https://api.planningcenteronline.com"

    @property
    def authenticator(self) -> Any:
        return BasicAuthenticator(
            self._target,
            username=self.config["client_id"],
            password=self.config["client_secret"],
        )

    @property
    def http_headers(self) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "User-Agent": self.config.get(
                "user_agent",
                "target-planningcenter (https://github.com/hotgluexyz)",
            ),
        }

    @property
    def person_resolver(self) -> PersonResolver:
        """Return the resolver shared by every sink, so its person cache spans all streams."""
        resolver = getattr(self._target, "_person_resolver", None)
        if resolver is None:
            resolver = PersonResolver(self)
            self._target._person_resolver = resolver  # noqa: SLF001
        return resolver

    @property
    def label_resolver(self) -> LabelResolver:
        """Return the resolver shared by every sink, so its label cache spans all streams."""
        resolver = getattr(self._target, "_label_resolver", None)
        if resolver is None:
            resolver = LabelResolver(self)
            self._target._label_resolver = resolver  # noqa: SLF001
        return resolver

    @staticmethod
    def resource_id(record: dict) -> str | None:
        data = record.get("data")
        if isinstance(data, dict) and data.get("id") is not None:
            return str(data["id"])
        if record.get("id") is not None:
            return str(record["id"])
        return None

    @staticmethod
    def response_resource_id(response_data: dict) -> str | None:
        data = response_data.get("data")
        if isinstance(data, dict) and data.get("id") is not None:
            return str(data["id"])
        if response_data.get("id") is not None:
            return str(response_data["id"])
        return None


class PlanningCenterRecordSink(PlanningCenterSink, HotglueSink):
    """PlanningCenter Record target sink class for record sinks."""

    name = "PlanningCenterRecordSink"

    def preprocess_record(self, record: dict, _context: dict) -> dict:
        return record

    def upsert_record(
        self,
        record: dict,
        _context: dict,
    ) -> tuple[str | None, bool, dict]:
        state_updates = {}
        record_id = self.resource_id(record)
        method = "POST"
        endpoint = self.endpoint

        if record_id:
            method = "PATCH"
            endpoint = f"{endpoint}/{record_id}"
            state_updates["updated"] = True

        response = self.request_api(method, endpoint, request_data=record)
        return record_id or self.response_resource_id(response.json()), True, state_updates
