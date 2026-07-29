"""Match Pushpay donors to Planning Center people so donations are not anonymous."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    from target_planningcenter.client import PlanningCenterSink

PEOPLE_ENDPOINT = "/people/v2/people"
EMAILS_ENDPOINT = "/people/v2/emails"

EMAIL_MATCH_LIMIT = 25
NAME_MATCH_LIMIT = 2


class ResolvedPerson(NamedTuple):
    """A donor's Planning Center person, and whether this run created it."""

    person_id: str | None
    created: bool = False


class PersonMatch(NamedTuple):
    """A Planning Center person search result.

    ``ambiguous`` means several people matched, so the donor must not be created again.
    """

    person_id: str | None
    ambiguous: bool = False


def clean(value: object) -> str | None:
    """Return a trimmed non-empty string, or None."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def clean_email(value: object) -> str | None:
    """Return a trimmed lowercase email address, or None."""
    email = clean(value)
    return email.lower() if email else None


def full_name(donor: dict[str, Any]) -> str | None:
    """Return the donor's lowercase "first last" name, or None when either part is missing."""
    first_name = clean(donor.get("first_name"))
    last_name = clean(donor.get("last_name"))
    if not first_name or not last_name:
        return None
    return f"{first_name} {last_name}".lower()


def source_ids(donor: dict[str, Any]) -> list[str]:
    """Return the donor's stable source system identifiers."""
    values = donor.get("source_ids") or []
    if isinstance(values, str):
        values = [values]
    return [source_id for source_id in (clean(value) for value in values) if source_id]


def cache_keys(donor: dict[str, Any]) -> list[str]:
    """Build the keys used to reuse one resolved person across records and streams.

    Names are only used when the donor carries no stronger identifier, so two different
    donors who happen to share a name are never collapsed into one person.
    """
    keys = [f"source:{source_id}" for source_id in source_ids(donor)]
    email = clean_email(donor.get("email"))
    if email:
        keys.append(f"email:{email}")
    if not keys:
        name = full_name(donor)
        if name:
            keys.append(f"name:{name}")
    return keys


def donor_label(donor: dict[str, Any] | None) -> str:
    """Describe a donor for log messages."""
    if not donor:
        return "no donor details"
    parts = [clean(donor.get("first_name")), clean(donor.get("last_name"))]
    email = clean(donor.get("email"))
    if email:
        parts.append(f"<{email}>")
    label = " ".join(part for part in parts if part)
    return label or ", ".join(source_ids(donor)) or "no donor details"


def person_attributes(donor: dict[str, Any]) -> dict[str, Any]:
    """Build the Planning Center Person attributes used to create a donor."""
    attributes = dict(donor.get("attributes") or {})
    for key in ("first_name", "last_name"):
        value = clean(donor.get(key))
        if value:
            attributes[key] = value
    return {key: value for key, value in attributes.items() if value not in (None, "")}


class PersonResolver:
    """Find or create the Planning Center person behind a donor.

    Planning Center shows a donation without a person relationship as an "Anonymous Donor",
    so every donation needs a person ID resolved at write time. Results are cached for the
    whole run, which keeps repeat donors down to a single lookup and lets the Donors and
    Payments streams reuse each other's people.
    """

    def __init__(self, sink: PlanningCenterSink) -> None:
        """Bind the resolver to the sink it issues People API requests through."""
        self._sink = sink
        self._cache: dict[str, str] = {}

    def find(self, donor: dict[str, Any] | None) -> ResolvedPerson:
        """Look up an existing Planning Center person without creating one."""
        return self._resolve(donor, create=False)

    def resolve(self, donor: dict[str, Any] | None) -> ResolvedPerson:
        """Look up a Planning Center person, creating one when no existing person matches."""
        return self._resolve(donor, create=True)

    def _resolve(self, donor: dict[str, Any] | None, *, create: bool) -> ResolvedPerson:
        if not donor:
            return ResolvedPerson(None)

        keys = cache_keys(donor)
        person_id = clean(donor.get("person_id")) or self._cached(keys)
        if person_id:
            self._remember(keys, person_id)
            return ResolvedPerson(person_id)

        match = self._search(donor)
        if match.person_id:
            self._remember(keys, match.person_id)
            return ResolvedPerson(match.person_id)
        if match.ambiguous or not create:
            return ResolvedPerson(None)

        person_id = self._create(donor)
        if not person_id:
            return ResolvedPerson(None)
        self._remember(keys, person_id)
        return ResolvedPerson(person_id, created=True)

    def _cached(self, keys: list[str]) -> str | None:
        for key in keys:
            person_id = self._cache.get(key)
            if person_id:
                return person_id
        return None

    def _remember(self, keys: list[str], person_id: str) -> None:
        self._cache.update(dict.fromkeys(keys, person_id))

    def _search(self, donor: dict[str, Any]) -> PersonMatch:
        email = clean_email(donor.get("email"))
        if email:
            match = self._search_by_email(email, donor)
            if match.person_id or match.ambiguous:
                return match
        if self._sink.config.get("match_people_by_name", True):
            return self._search_by_name(donor)
        return PersonMatch(None)

    def _search_by_email(self, email: str, donor: dict[str, Any]) -> PersonMatch:
        response = self._sink.request_api(
            "GET",
            EMAILS_ENDPOINT,
            params={
                "where[address]": email,
                "include": "person",
                "per_page": EMAIL_MATCH_LIMIT,
            },
        )
        body = response.json()
        person_ids = list(dict.fromkeys(email_person_ids(body)))
        if not person_ids:
            return PersonMatch(None)
        if len(person_ids) == 1:
            return PersonMatch(person_ids[0])

        # Households often share one email address, so fall back to the matching name.
        names = included_person_names(body)
        wanted_name = full_name(donor)
        for person_id in person_ids:
            if wanted_name and names.get(person_id) == wanted_name:
                return PersonMatch(person_id)
        self._sink.logger.warning(
            "Planning Center email %s belongs to people %s and none match %s; using person %s",
            email,
            ", ".join(person_ids),
            donor_label(donor),
            person_ids[0],
        )
        return PersonMatch(person_ids[0])

    def _search_by_name(self, donor: dict[str, Any]) -> PersonMatch:
        first_name = clean(donor.get("first_name"))
        last_name = clean(donor.get("last_name"))
        if not first_name or not last_name:
            return PersonMatch(None)

        response = self._sink.request_api(
            "GET",
            PEOPLE_ENDPOINT,
            params={
                "where[first_name]": first_name,
                "where[last_name]": last_name,
                "per_page": NAME_MATCH_LIMIT,
            },
        )
        records = response.json().get("data") or []
        if len(records) == 1:
            return PersonMatch(clean(records[0].get("id")))
        if len(records) > 1:
            self._sink.logger.warning(
                "Several Planning Center people are named %s %s; add a "
                "PLANNINGCENTER_PERSON_ID_MAP entry to pick one",
                first_name,
                last_name,
            )
            return PersonMatch(None, ambiguous=True)
        return PersonMatch(None)

    def _create(self, donor: dict[str, Any]) -> str | None:
        attributes = person_attributes(donor)
        if not attributes.get("first_name") and not attributes.get("last_name"):
            self._sink.logger.warning(
                "Cannot create a Planning Center person without a name (%s)",
                donor_label(donor),
            )
            return None

        response = self._sink.request_api(
            "POST",
            PEOPLE_ENDPOINT,
            request_data={"data": {"type": "Person", "attributes": attributes}},
        )
        person_id = self._sink.response_resource_id(response.json())
        if person_id:
            self._sink.logger.info(
                "Created Planning Center person %s for %s",
                person_id,
                donor_label(donor),
            )
            self._add_contact_details(person_id, donor)
        return person_id

    def _add_contact_details(self, person_id: str, donor: dict[str, Any]) -> None:
        email = clean_email(donor.get("email"))
        if email:
            self._create_contact(
                person_id,
                "emails",
                "Email",
                {"address": email, "location": "Home", "primary": True},
            )

        phone = clean(donor.get("phone"))
        if phone:
            self._create_contact(
                person_id,
                "phone_numbers",
                "PhoneNumber",
                {"number": phone, "location": "Mobile", "primary": True},
            )

        address = donor.get("address")
        if isinstance(address, dict) and address:
            self._create_contact(
                person_id,
                "addresses",
                "Address",
                {**address, "location": "Home", "primary": True},
            )

    def _create_contact(
        self,
        person_id: str,
        path: str,
        resource_type: str,
        attributes: dict[str, Any],
    ) -> None:
        """Attach one contact record, keeping the person usable if the detail is rejected."""
        try:
            self._sink.request_api(
                "POST",
                f"{PEOPLE_ENDPOINT}/{person_id}/{path}",
                request_data={"data": {"type": resource_type, "attributes": attributes}},
            )
        except Exception as error:  # noqa: BLE001 - the donation still needs its donor
            self._sink.logger.warning(
                "Created Planning Center person %s but could not add their %s: %s",
                person_id,
                resource_type,
                error,
            )


def email_person_ids(body: dict[str, Any]) -> list[str]:
    """Read the person IDs from a Planning Center email listing."""
    person_ids = []
    for record in body.get("data") or []:
        data = ((record.get("relationships") or {}).get("person") or {}).get("data") or {}
        person_id = clean(data.get("id"))
        if person_id:
            person_ids.append(person_id)
    return person_ids


def included_person_names(body: dict[str, Any]) -> dict[str, str]:
    """Map included person IDs to their lowercase "first last" names."""
    names = {}
    for record in body.get("included") or []:
        if record.get("type") != "Person":
            continue
        person_id = clean(record.get("id"))
        name = full_name(record.get("attributes") or {})
        if person_id and name:
            names[person_id] = name
    return names
