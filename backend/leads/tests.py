from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.models import User
from emails.models import EmailRule, EmailTemplate, ScheduledEmail
from events.models import Event

from .models import Contact, Lead, SubPipeline, WebsiteLeadCheckpoint, WebsiteLeadSubmission
from .website_sync import WebsiteLeadRouting, WebsiteSyncError, sync_source


class WebsiteLeadSyncTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.event = Event.objects.create(
            name="LexTalk World Singapore 2027",
            city="Singapore",
            country="Singapore",
            start_date=date(2027, 2, 4),
            end_date=date(2027, 2, 4),
        )
        cls.speakers = SubPipeline.objects.create(event=cls.event, name="Speakers", slug="speakers")
        cls.intake = SubPipeline.objects.create(
            event=cls.event, name="Website Enquiries", slug="website-enquiries"
        )
        cls.user = User.objects.create(username="sales-user", email="sales@example.com")

    def setUp(self):
        self.start = datetime(2026, 12, 11, 8, tzinfo=timezone.utc)
        self.submitted_at = self.start + timedelta(minutes=1)
        self.until = self.start + timedelta(minutes=2)
        self.routing = WebsiteLeadRouting(self.intake)

    def record(self, record_id="website-1", **fields):
        return {
            "id": record_id,
            "created_at": self.submitted_at.isoformat(),
            "full_name": "Amina Example",
            "email": "amina@example.com",
            "event": "Singapore, Feb 4 2027",
            "interest": "Apply as Speaker",
            **fields,
        }

    def sync(self, until=None):
        return sync_source("https://website.example/feed", "token", "interest", self.start,
                           until or self.until, self.routing)

    def test_routing_uses_live_event_pipeline_names(self):
        self.speakers.slug = "apply-as-speaker"
        self.speakers.save(update_fields=["slug"])
        delegates = SubPipeline.objects.create(
            event=self.event, name="Register as Delegate", slug="register-as-delegate"
        )
        nominations = SubPipeline.objects.create(
            event=self.event, name="Form Received", slug="form-received"
        )
        routing = WebsiteLeadRouting(self.intake)

        self.assertEqual(routing.pipeline_for("speaker", "singapore-2027", ""), self.speakers)
        self.assertEqual(routing.pipeline_for("agenda", "singapore-2027-showguide", ""), delegates)
        self.assertEqual(routing.pipeline_for("nomination", "singapore-2027", ""), nominations)

    @patch("leads.website_sync.fetch_page")
    def test_import_creates_a_workable_lead_without_a_second_confirmation(self, fetch):
        template = EmailTemplate.objects.create(name="Test", subject="Test", body_html="Test")
        for status in (Lead.Status.LEAD_ASSIGNED, Lead.Status.CALL_CONNECTED):
            EmailRule.objects.create(name=status, trigger_status=status, template=template)
        fetch.return_value = ([self.record(message="Interested in speaking")], False)

        self.assertEqual(self.sync(), 1)
        lead = Lead.objects.get()
        self.assertEqual(lead.sub_pipeline, self.speakers)
        self.assertEqual(lead.source, Lead.Source.WEBSITE_FORM)
        self.assertEqual(lead.status_history.get().to_status, Lead.Status.LEAD_ASSIGNED)
        self.assertIsNone(lead.assigned_to)
        self.assertIn("Interested in speaking", lead.notes)
        self.assertTrue(Contact.objects.filter(email=lead.email).exists())
        self.assertFalse(ScheduledEmail.objects.exists())

        client = APIClient()
        client.force_authenticate(self.user)
        response = client.get(reverse("lead-list"), {"source": Lead.Source.WEBSITE_FORM})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["results"][0]["id"], str(lead.id))
        response = client.patch(
            reverse("lead-detail", kwargs={"pk": lead.id}),
            {"status": Lead.Status.CALL_CONNECTED, "status_change_comment": "Spoke to Amina"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(ScheduledEmail.objects.filter(lead=lead).exists())

    @patch("leads.website_sync.fetch_page")
    def test_retry_resumes_without_duplicates_or_restoring_deleted_leads(self, fetch):
        first = self.record()
        second = self.record("website-2", event="Unmapped 2027", email="old invalid email")
        fetch.side_effect = [([first], True), WebsiteSyncError("Website unavailable.")]
        with self.assertRaises(WebsiteSyncError):
            self.sync()
        self.assertEqual(WebsiteLeadCheckpoint.objects.get().scanned_until, self.start)
        self.assertEqual(Lead.objects.count(), 1)
        self.assertEqual(fetch.call_args.args[-1], (self.submitted_at, first["id"]))

        fetch.side_effect = [([first], True), ([second], False)]
        self.assertEqual(self.sync(), 1)
        self.assertEqual(WebsiteLeadCheckpoint.objects.get().scanned_until, self.until)
        lead = WebsiteLeadSubmission.objects.get(source_key="interest:website-2").lead
        self.assertEqual(lead.sub_pipeline, self.intake)
        self.assertEqual(lead.email, "")
        self.assertIn("old invalid email", lead.notes)

        lead.delete()
        fetch.side_effect = None
        fetch.return_value = ([first, second], False)
        self.assertEqual(self.sync(until=self.until + timedelta(minutes=1)), 0)
        self.assertEqual(Lead.objects.count(), 1)
