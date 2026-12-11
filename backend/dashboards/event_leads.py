from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from accounts.permissions import IsAdmin
from events.models import Event
from leads.models import Lead


def _eligible_assignees(event_id):
    return User.objects.filter(is_active=True, is_superuser=False).exclude(
        Q(hidden_events=event_id) & ~Q(role=User.Role.ADMIN)
    )


def _owner(row):
    return {
        "id": row["id"],
        "name": f"{row['first_name']} {row['last_name']}".strip() or row["username"],
        "username": row["username"],
    }


class EventLeadRowSerializer(serializers.ModelSerializer):
    sub_pipeline_name = serializers.CharField(source="sub_pipeline.name")
    package_tier_name = serializers.CharField(source="package_tier.name", default=None)
    assigned_to_username = serializers.CharField(source="assigned_to.username", default=None)

    class Meta:
        model = Lead
        fields = (
            "id", "full_name", "email", "phone", "company", "designation", "source", "status",
            "sub_pipeline_name", "package_tier_name", "assigned_to", "assigned_to_username",
            "next_followup_at", "created_at",
        )


class EventLeadFilters(serializers.Serializer):
    assignment = serializers.ChoiceField(choices=("all", "assigned", "unassigned"), default="all")
    owner = serializers.IntegerField(min_value=1, required=False)
    search = serializers.CharField(max_length=250, allow_blank=True, default="")


class EventLeadPagination(LimitOffsetPagination):
    default_limit = 10
    max_limit = 50


class EventLeadList(APIView):
    permission_classes = (IsAdmin,)

    def get(self, request, event_id):
        get_object_or_404(Event, pk=event_id)
        filters = EventLeadFilters(data=request.query_params)
        filters.is_valid(raise_exception=True)
        params = filters.validated_data

        leads = Lead.objects.filter(event_interest_id=event_id)
        groups = leads.order_by().values(
            "assigned_to_id", "assigned_to__username", "assigned_to__first_name", "assigned_to__last_name"
        ).annotate(count=Count("id")).order_by("-count", "assigned_to__username")

        workload = []
        unassigned = 0
        for group in groups:
            if group["assigned_to_id"] is None:
                unassigned = group["count"]
            else:
                workload.append({
                    **_owner({
                        "id": group["assigned_to_id"],
                        "first_name": group["assigned_to__first_name"],
                        "last_name": group["assigned_to__last_name"],
                        "username": group["assigned_to__username"],
                    }),
                    "count": group["count"],
                })
        assigned = sum(owner["count"] for owner in workload)

        if params["assignment"] != "all":
            leads = leads.filter(assigned_to__isnull=params["assignment"] == "unassigned")
        if "owner" in params:
            leads = leads.filter(assigned_to_id=params["owner"])
        if search := params["search"]:
            leads = leads.filter(
                Q(full_name__icontains=search) | Q(email__icontains=search)
                | Q(company__icontains=search) | Q(phone__icontains=search)
            )

        pagination = EventLeadPagination()
        rows = pagination.paginate_queryset(
            leads.select_related("sub_pipeline", "package_tier", "assigned_to").order_by("-created_at", "-id"),
            request,
        )
        eligible = _eligible_assignees(event_id).order_by("first_name", "last_name", "username").values(
            "id", "first_name", "last_name", "username",
        )
        return Response({
            "total": assigned + unassigned,
            "assigned": assigned,
            "unassigned": unassigned,
            "workload": workload,
            "assignees": [_owner(row) for row in eligible],
            "count": pagination.count,
            "results": EventLeadRowSerializer(rows, many=True).data,
        })


class EventLeadAssignmentInput(serializers.Serializer):
    assigned_to = serializers.PrimaryKeyRelatedField(queryset=User.objects.none(), allow_null=True)
    expected_owner = serializers.IntegerField(min_value=1, allow_null=True)

    def __init__(self, *args, event_id, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assigned_to"].queryset = _eligible_assignees(event_id)


class EventLeadAssignment(APIView):
    permission_classes = (IsAdmin,)

    def patch(self, request, event_id, lead_id):
        assignment = EventLeadAssignmentInput(data=request.data, event_id=event_id)
        assignment.is_valid(raise_exception=True)
        lead = Lead.objects.filter(event_interest_id=event_id, pk=lead_id)
        changed = lead.filter(assigned_to_id=assignment.validated_data["expected_owner"]).update(
            assigned_to=assignment.validated_data["assigned_to"], updated_at=timezone.now()
        )
        if not changed:
            get_object_or_404(lead.only("id"))
            return Response(
                {"detail": "This lead's assignment changed. Review its current owner and try again."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)
