from datetime import date, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from events.models import Event

from .models import Lead, SubPipeline


class AdminEventLeadTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create(username="admin", role=User.Role.ADMIN)
        cls.owner = User.objects.create(username="rina", first_name="Rina", last_name="Shah")
        cls.hidden = User.objects.create(username="hidden")
        cls.inactive = User.objects.create(username="inactive", is_active=False)
        cls.event = Event.objects.create(
            name="LexTalk World Singapore 2027", city="Singapore", country="Singapore",
            start_date=date(2027, 2, 4), end_date=date(2027, 2, 4),
        )
        cls.event.hidden_from.add(cls.hidden)
        cls.pipeline = SubPipeline.objects.create(
            event=cls.event, name="Delegate", slug="delegate",
        )
        cls.assigned = Lead.objects.create(
            full_name="Assigned lead", event_interest=cls.event, sub_pipeline=cls.pipeline,
            assigned_to=cls.owner,
        )
        cls.unassigned = Lead.objects.create(
            full_name="Singapore prospect", email="prospect@example.com", phone="+6591234567",
            company="Example firm", event_interest=cls.event, sub_pipeline=cls.pipeline,
            source=Lead.Source.WEBSITE_FORM, notes="Requested a pass.",
            status=Lead.Status.CALL_CONNECTED,
        )
        Lead.objects.filter(pk=cls.assigned.pk).update(created_at=timezone.now() - timedelta(days=90))
        cls.other_event = Event.objects.create(
            name="LexTalk World Singapore 2026", city="Singapore", country="Singapore",
            start_date=date(2026, 8, 1), end_date=date(2026, 8, 1),
        )
        other_pipeline = SubPipeline.objects.create(
            event=cls.other_event, name="Delegate", slug="delegate",
        )
        Lead.objects.create(
            full_name="Different edition", event_interest=cls.other_event, sub_pipeline=other_pipeline,
        )

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.list_url = reverse("admin_event_leads", args=(self.event.pk,))
        self.assignment_url = reverse("admin_event_lead_assignment", args=(self.event.pk, self.unassigned.pk))

    def test_event_counts_stay_all_time_and_include_only_the_selected_edition(self):
        response = self.client.get(self.list_url, {"assignment": "unassigned", "search": "example.com"})
        self.assertEqual(response.status_code, 200)
        payload = response.data
        self.assertEqual((payload["total"], payload["assigned"], payload["unassigned"]), (2, 1, 1))
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["results"][0]["email"], self.unassigned.email)
        self.assertEqual(payload["results"][0]["phone"], self.unassigned.phone)
        self.assertIsNone(payload["results"][0]["assigned_to_username"])
        self.assertEqual(payload["workload"], [{
            "id": self.owner.pk, "username": self.owner.username, "name": "Rina Shah", "count": 1,
        }])
        self.assertEqual({member["id"] for member in payload["assignees"]}, {self.admin.pk, self.owner.pk})

        by_owner = self.client.get(self.list_url, {"owner": self.owner.pk})
        self.assertEqual(by_owner.data["results"][0]["id"], str(self.assigned.pk))
        second_page = self.client.get(self.list_url, {"limit": 1, "offset": 1})
        self.assertEqual(second_page.data["count"], 2)
        self.assertEqual(second_page.data["results"][0]["id"], str(self.assigned.pk))

    def test_admin_assigns_and_unassigns_without_changing_the_lead_status_or_notes(self):
        response = self.client.patch(
            self.assignment_url, {"assigned_to": self.owner.pk, "expected_owner": None}, format="json",
        )
        self.assertEqual(response.status_code, 204)
        self.unassigned.refresh_from_db()
        self.assertEqual(self.unassigned.assigned_to, self.owner)
        self.assertEqual(self.unassigned.status, Lead.Status.CALL_CONNECTED)
        self.assertEqual(self.unassigned.notes, "Requested a pass.")
        self.assertEqual(self.unassigned.status_history.count(), 1)
        self.assertEqual(self.client.get(self.list_url).data["assigned"], 2)

        response = self.client.patch(
            self.assignment_url, {"assigned_to": None, "expected_owner": None}, format="json",
        )
        self.assertEqual(response.status_code, 409)
        response = self.client.patch(
            self.assignment_url, {"assigned_to": None, "expected_owner": self.owner.pk}, format="json",
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self.client.get(self.list_url).data["unassigned"], 1)

    def test_assignment_and_listing_check_admin_and_event_access(self):
        for member in (self.hidden, self.inactive):
            response = self.client.patch(
                self.assignment_url, {"assigned_to": member.pk, "expected_owner": None}, format="json",
            )
            self.assertEqual(response.status_code, 400)
        wrong_event = reverse("admin_event_lead_assignment", args=(self.other_event.pk, self.unassigned.pk))
        response = self.client.patch(
            wrong_event, {"assigned_to": self.owner.pk, "expected_owner": None}, format="json",
        )
        self.assertEqual(response.status_code, 404)

        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.get(self.list_url).status_code, 403)
        response = self.client.patch(
            self.assignment_url, {"assigned_to": self.owner.pk, "expected_owner": None}, format="json",
        )
        self.assertEqual(response.status_code, 403)
