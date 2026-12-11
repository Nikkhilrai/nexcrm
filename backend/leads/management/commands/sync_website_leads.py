from urllib.parse import urlsplit

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from leads.models import SubPipeline
from leads.website_sync import (
    SETTLE_TIME,
    SOURCES,
    WebsiteLeadRouting,
    WebsiteSyncError,
    sync_source,
    zoned_datetime,
)


class Command(BaseCommand):
    help = "Import new LexTalk World website submissions into the CRM."

    def handle(self, *args, **options):
        url = settings.WEBSITE_LEADS_FEED_URL
        token = settings.WEBSITE_LEADS_FEED_TOKEN
        parsed = urlsplit(url)
        if (
            not parsed.hostname
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or (parsed.scheme != "https" and not (
                parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1")
            ))
        ):
            raise CommandError("Set WEBSITE_LEADS_FEED_URL to the website's HTTPS lead feed URL.")
        if len(token) < 32:
            raise CommandError("Set WEBSITE_LEADS_FEED_TOKEN to the shared website lead feed token.")
        start = zoned_datetime(settings.WEBSITE_LEADS_SYNC_FROM)
        if not start:
            raise CommandError("Set WEBSITE_LEADS_SYNC_FROM to an ISO 8601 timestamp with a UTC offset.")
        try:
            intake = SubPipeline.objects.select_related("event").get(
                pk=int(settings.WEBSITE_LEADS_INTAKE_PIPELINE_ID), is_active=True, event__is_active=True
            )
        except (ValueError, SubPipeline.DoesNotExist) as error:
            raise CommandError("Set WEBSITE_LEADS_INTAKE_PIPELINE_ID to an active CRM sub-pipeline.") from error

        routing = WebsiteLeadRouting(intake)
        until = timezone.now().replace(microsecond=0) - SETTLE_TIME
        if start >= until:
            return

        failures = []
        imported = 0
        for source in SOURCES:
            try:
                imported += sync_source(url, token, source, start, until, routing)
            except WebsiteSyncError as error:
                self.stderr.write(f"{source}: {error}")
                failures.append(source)
        self.stdout.write(f"Imported {imported} website lead(s).")
        if failures:
            raise CommandError(f"Website lead sync will retry: {', '.join(failures)}.")
