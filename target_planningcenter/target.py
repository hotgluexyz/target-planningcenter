"""PlanningCenter target class."""


from __future__ import annotations

from hotglue_singer_sdk import typing as th
from hotglue_singer_sdk.target_sdk.target import TargetHotglue
from target_planningcenter.sinks import DonorsSink, PaymentsSink


class TargetPlanningCenter(TargetHotglue):
    """Target for PlanningCenter."""

    name = "target-planningcenter"
    SINK_TYPES = [DonorsSink, PaymentsSink]

    config_jsonschema = th.PropertiesList(
        th.Property(
            "client_id",
            th.StringType(),
            required=True,
            description="Planning Center personal access token client ID",
        ),
        th.Property(
            "client_secret",
            th.StringType(),
            required=True,
            description="Planning Center personal access token secret",
        ),
        th.Property(
            "batch_id",
            th.StringType(),
            description="Default Giving batch ID for Payments records",
        ),
        th.Property(
            "user_agent",
            th.StringType(),
            description="Application identifier sent with Planning Center API requests",
        ),
    ).to_dict()


if __name__ == "__main__":
    TargetPlanningCenter.cli()
