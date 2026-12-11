import json
from datetime import timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator, validate_email
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.text import slugify

from .models import Lead, SubPipeline, WebsiteLeadCheckpoint, WebsiteLeadSubmission
from .serializers import LeadDetailSerializer


# Labels identify the website forms in the CRM notes. The slug is the
# corresponding CRM sub-pipeline when the submission names a matching event.
SOURCES = {
    "interest": ("Registration of Interest", None),
    "agenda": ("Agenda / Show Guide Download", "delegate-passes"),
    "contact": ("Contact Message", None),
    "sponsor": ("Sponsorship Inquiry", "sponsors"),
    "speaker": ("Speaker Application", "speakers"),
    "nomination": ("Award Nomination", "awardees"),
    "eligibility": ("Awards Eligibility Request", "awardees"),
    "delegate": ("Delegate Registration", "delegate-passes"),
    "consent": ("Delegate Consent Registration", "delegate-passes"),
    "seat": ("Seat Reservation", "delegate-passes"),
    "checkout": ("Awardee Checkout", "awardees"),
    "chatbot": ("Chatbot Lead", "delegate-passes"),
    "counsel": ("Counsel Exchange Request", None),
}

# CRM event admins can name the same pipeline differently across events.
PIPELINE_ALIASES = {
    "delegate-passes": ("register-as-delegate", "delegate"),
    "speakers": ("apply-as-speaker", "speaker"),
    "sponsors": ("sponsor",),
}

# Re-read the trailing few minutes to catch concurrent website commits and
# minor clock skew. The submission key makes the overlap safe.
LOOKBACK = timedelta(minutes=5)
SETTLE_TIME = timedelta(minutes=1)


class WebsiteSyncError(Exception):
    pass


def zoned_datetime(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = parse_datetime(value)
    except ValueError:
        return None
    return parsed if parsed and timezone.is_aware(parsed) else None


def fetch_page(url, token, source, since, until, after):
    params = {
        "source": source,
        "since": since.isoformat(),
        "until": until.isoformat(),
    }
    if after:
        params.update(after_at=after[0].isoformat(), after_id=after[1])

    request = Request(f"{url}?{urlencode(params)}", headers={"Accept": "application/json"})
    # urllib may follow redirects. Keep the credential on the configured origin.
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    try:
        with urlopen(request, timeout=20) as response:
            payload = json.loads(response.read(4_000_000))
    except HTTPError as error:
        raise WebsiteSyncError(f"Website returned HTTP {error.code}.") from error
    except (URLError, OSError) as error:
        raise WebsiteSyncError("Could not reach the website.") from error
    except (UnicodeError, ValueError) as error:
        raise WebsiteSyncError("Website returned an invalid lead response.") from error

    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("records"), list)
        or not isinstance(payload.get("has_more"), bool)
        or len(payload["records"]) > 100
        or (payload["has_more"] and not payload["records"])
    ):
        raise WebsiteSyncError("Website returned an invalid lead page.")
    return payload["records"], payload["has_more"]


def interest_pipeline(value):
    words = slugify(value).split("-")
    if "sponsor" in words:
        return "sponsors"
    if "speaker" in words:
        return "speakers"
    if "award" in words or "awards" in words:
        return "awardees"
    if "delegate" in words:
        return "delegate-passes"
    if {"exhibit", "exhibitor"}.intersection(words):
        return "exhibitors"
    return None


class WebsiteLeadRouting:
    def __init__(self, intake):
        self.intake = intake
        self.events = {}
        self.pipelines = {}
        rows = SubPipeline.objects.filter(is_active=True, event__is_active=True).select_related("event")
        for pipeline in rows:
            self.events[pipeline.event_id] = pipeline.event
            self.pipelines[(pipeline.event_id, pipeline.slug)] = pipeline

    def pipeline_for(self, source, event_name, interest):
        event_slug = slugify(event_name).removesuffix("-showguide")
        exact = [
            event.id for event in self.events.values()
            if event_slug in (slugify(event.name), f"{slugify(event.city)}-{event.start_date.year}")
        ]
        padded_slug = f"-{event_slug}-"
        matches = exact or [
            event.id for event in self.events.values()
            if f"-{slugify(event.city)}-" in padded_slug
            and f"-{event.start_date.year}-" in padded_slug
        ]
        if len(matches) != 1:
            return self.intake
        event_id = matches[0]
        slug = interest_pipeline(interest) if source == "interest" else SOURCES[source][1]
        candidates = (slug, *PIPELINE_ALIASES.get(slug, ()))
        if source in ("nomination", "eligibility"):
            candidates += ("form-received",)
        for candidate in (*candidates, "website-enquiries", "interest-form"):
            if pipeline := self.pipelines.get((event_id, candidate)):
                return pipeline
        return self.intake


def _text(record, field):
    value = record.get(field)
    if not isinstance(value, str):
        return ""
    return value.replace("\x00", "").encode("utf-8", errors="replace").decode("utf-8").strip()


def _contact_field(value, validate, notes, label, max_length):
    if not value:
        return ""
    try:
        if len(value) <= max_length:
            validate(value)
            return value
    except ValidationError:
        pass
    notes.append(f"{label} as submitted · {value}")
    return ""


@transaction.atomic
def import_submission(source, record, submitted_at, routing):
    source_key = f"{source}:{record['id']}"
    receipt, created = WebsiteLeadSubmission.objects.get_or_create(source_key=source_key)
    if not created:
        return False

    label, _ = SOURCES[source]
    event = _text(record, "event")
    interest = _text(record, "interest")
    pipeline = routing.pipeline_for(source, event, interest)

    notes = [f"Website form · {label}", f"Submitted · {submitted_at.isoformat()}", f"Website reference · {source_key}"]
    if event:
        notes.append(f"Website event · {event}")
    if interest:
        notes.append(f"Interest · {interest}")
    phone = _text(record, "phone")
    if len(phone) > 32:
        notes.append(f"Phone as submitted · {phone}")
        phone = ""
    email = _contact_field(_text(record, "email"), validate_email, notes, "Email", 254)
    linkedin = _contact_field(
        _text(record, "linkedin_url"), URLValidator(schemes=["http", "https"]), notes, "Profile URL", 200
    )
    if message := _text(record, "message"):
        notes.append(message[:3000])

    serializer = LeadDetailSerializer(
        data={
            "full_name": (_text(record, "full_name") or email or phone or label)[:200],
            "email": email,
            "phone": phone,
            "company": _text(record, "company")[:200],
            "designation": _text(record, "designation")[:200],
            "country": _text(record, "country")[:100],
            "linkedin_url": linkedin,
            "event_interest": pipeline.event_id,
            "sub_pipeline": pipeline.id,
            "source": Lead.Source.WEBSITE_FORM,
            "notes": "\n".join(notes),
        },
        context={"suppress_initial_email": True},
    )
    if not serializer.is_valid():
        fields = ", ".join(serializer.errors)
        raise WebsiteSyncError(f"Could not import submission {source_key}. Invalid fields: {fields}.")
    receipt.lead = serializer.save()
    receipt.save(update_fields=["lead"])
    return True


def sync_source(url, token, source, start, until, routing):
    checkpoint, _ = WebsiteLeadCheckpoint.objects.get_or_create(
        source=source, defaults={"scanned_until": start}
    )
    if checkpoint.scanned_until >= until:
        return 0
    since = max(start, checkpoint.scanned_until - LOOKBACK)
    after = None
    imported = 0
    while True:
        records, has_more = fetch_page(url, token, source, since, until, after)
        for record in records:
            if not isinstance(record, dict):
                raise WebsiteSyncError("Website returned an invalid record.")
            record_id = record.get("id")
            submitted_at = zoned_datetime(record.get("created_at"))
            if (
                not isinstance(record_id, str) or not record_id or len(record_id) > 150
                or not submitted_at or not since <= submitted_at < until
            ):
                raise WebsiteSyncError("Website returned a record with an invalid ID or submission date.")
            if after and (submitted_at, record_id) <= after:
                raise WebsiteSyncError("Website returned records out of cursor order.")
            imported += import_submission(source, record, submitted_at, routing)
            after = (submitted_at, record_id)
        if not has_more:
            break

    # Concurrent runs may finish in either order. Keep the newest checkpoint.
    WebsiteLeadCheckpoint.objects.filter(source=source, scanned_until__lt=until).update(scanned_until=until)
    return imported
