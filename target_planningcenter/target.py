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
        th.Property(
            "create_missing_people",
            th.BooleanType(),
            default=True,
            description=(
                "Add a Planning Center person when a Payments donor matches nobody. When "
                "false, unmatched donations are recorded as anonymous."
            ),
        ),
        th.Property(
            "match_people_by_name",
            th.BooleanType(),
            default=True,
            description=(
                "Match donors with no email address to an existing person by exact first "
                "and last name. When several people share a name, the oldest is credited."
            ),
        ),
        th.Property(
            "recurring_label",
            th.StringType(),
            default="recurring",
            description=(
                "Giving label applied to donations collected on a recurring schedule. "
                "Planning Center's recurring donations are read-only, so a label is the only "
                "supported way to mark them. The label is created if it does not exist."
            ),
        ),
    ).to_dict()


if __name__ == "__main__":
    TargetPlanningCenter.cli()
