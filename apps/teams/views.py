from typing import Any

from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone
from django.utils.translation import gettext as _
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request as DRFRequest
from rest_framework.response import Response as DRFResponse
from rest_framework.status import HTTP_201_CREATED, HTTP_204_NO_CONTENT, HTTP_404_NOT_FOUND
from rest_framework.viewsets import ViewSet

from apps.abstracts.decorators import (
    find_queryset_object_by_query_pk,
    throttle,
    validate_serializer_data,
)
from apps.abstracts.mixins import DRFResponseMixin
from apps.abstracts.paginators import CustomPageNumberPagination
from apps.common.ratelimit import SCOPE_USER

from .models import Membership, Team, TeamMeeting
from .permissions import IsTeamMemberOrLeadCanChange
from .serializers import (
    MembershipCreateSerializer,
    MembershipListSerializer,
    MembershipUpdateSerializer,
    TeamCreateSerializer,
    TeamDetailSerializer,
    TeamListSerializer,
    TeamMeetingCreateSerializer,
    TeamMeetingDetailSerializer,
    TeamMeetingListSerializer,
    TeamMeetingQuerySerializer,
    TeamMeetingUpdateSerializer,
    TeamQuerySerializer,
    TeamUpdateSerializer,
)
from .services import (
    EVENT_MEETING_CREATED,
    EVENT_MEMBER_ADDED,
    EVENT_TEAM_CREATED,
    is_team_lead_or_owner,
    meetings_for_user,
    publish_team_event,
    reminder_time,
    teams_for_user,
    teams_with_counts,
)
from .tasks import send_meeting_reminder


def user_teams(view: Any, request: DRFRequest) -> QuerySet[Team]:
    return teams_with_counts(teams_for_user(request.user))


def user_meetings(view: Any, request: DRFRequest) -> QuerySet[TeamMeeting]:
    return meetings_for_user(request.user)


def plan_reminder(meeting: TeamMeeting) -> None:
    send_meeting_reminder.apply_async(
        args=(meeting.pk, meeting.scheduled_at.isoformat()),
        eta=reminder_time(meeting),
    )


class TeamViewSet(DRFResponseMixin, ViewSet):
    """
    GET    /teams?project=1&search=back
    POST   /teams                           create (project owner); I become the lead
    GET    /teams/{id}                      the team with its members
    PATCH  /teams/{id}                      update (lead or project owner)
    DELETE /teams/{id}                      delete (lead or project owner)
    GET    /teams/{id}/members              members
    POST   /teams/{id}/members              add a member {"user": 5, "role": "member"}
    PATCH  /teams/{id}/members/{member_id}  change the role
    DELETE /teams/{id}/members/{member_id}  remove from the team
    """

    permission_classes = (IsTeamMemberOrLeadCanChange,)

    @validate_serializer_data(serializer_class=TeamQuerySerializer)
    def list(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        filters: dict[str, Any] = kwargs["validated_data"]
        teams = user_teams(self, request)
        if filters.get("project"):
            teams = teams.filter(project_id=filters["project"])
        if filters.get("search"):
            teams = teams.filter(
                Q(name__icontains=filters["search"]) | Q(description__icontains=filters["search"])
            )
        return self.get_drf_response(
            request=request,
            data=teams.order_by("name", "id"),
            serializer_class=TeamListSerializer,
            many=True,
            paginator=CustomPageNumberPagination(),
        )

    @throttle(rate="10/m", key=SCOPE_USER)
    @validate_serializer_data(serializer_class=TeamCreateSerializer)
    def create(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        project = kwargs["validated_data"]["project"]
        if not (request.user.is_superuser or project.owner_id == request.user.pk):
            raise PermissionDenied(_("Only the project owner can create a team."))
        with transaction.atomic():
            team: Team = kwargs["serializer"].save()
            Membership.objects.create(team=team, user=request.user, role=Membership.Role.LEAD)
            transaction.on_commit(lambda: publish_team_event(EVENT_TEAM_CREATED, team, name=team.name))
        return self.get_drf_response(
            request=request,
            data=user_teams(self, request).get(pk=team.pk),
            serializer_class=TeamDetailSerializer,
            status_code=HTTP_201_CREATED,
        )

    @find_queryset_object_by_query_pk(queryset=user_teams, entity_name="Team")
    def retrieve(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        return self.get_drf_response(
            request=request, data=kwargs["object"], serializer_class=TeamDetailSerializer
        )

    @find_queryset_object_by_query_pk(queryset=user_teams, entity_name="Team")
    @validate_serializer_data(serializer_class=TeamUpdateSerializer)
    def partial_update(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        team: Team = kwargs["serializer"].save()
        return self.get_drf_response(
            request=request, data=team, serializer_class=TeamDetailSerializer
        )

    @find_queryset_object_by_query_pk(queryset=user_teams, entity_name="Team")
    def destroy(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        kwargs["object"].delete()
        return DRFResponse(status=HTTP_204_NO_CONTENT)

    @action(methods=("GET",), detail=True, url_path="members", url_name="members")
    @find_queryset_object_by_query_pk(queryset=user_teams, entity_name="Team")
    def members(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        team: Team = kwargs["object"]
        self.check_object_permissions(request, team)
        return self.get_drf_response(
            request=request,
            data=team.memberships.select_related("user"),
            serializer_class=MembershipListSerializer,
            many=True,
        )

    @members.mapping.post
    @throttle(rate="20/m", key=SCOPE_USER)
    @find_queryset_object_by_query_pk(queryset=user_teams, entity_name="Team")
    def add_member(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        team: Team = kwargs["object"]
        self.check_object_permissions(request, team)
        # Not @validate_serializer_data: it would give the team to the serializer
        # as `instance`, and save() would update the team instead of adding a member.
        serializer = MembershipCreateSerializer(
            data=request.data, context={"request": request, "team": team}
        )
        serializer.is_valid(raise_exception=True)
        membership: Membership = serializer.save(team=team)
        transaction.on_commit(
            lambda: publish_team_event(EVENT_MEMBER_ADDED, team, user_id=membership.user_id)
        )
        return self.get_drf_response(
            request=request,
            data=membership,
            serializer_class=MembershipListSerializer,
            status_code=HTTP_201_CREATED,
        )

    @action(
        methods=("PATCH", "DELETE"),
        detail=True,
        url_path=r"members/(?P<member_pk>\d+)",
        url_name="member-detail",
    )
    @find_queryset_object_by_query_pk(queryset=user_teams, entity_name="Team")
    def member_detail(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        team: Team = kwargs["object"]
        self.check_object_permissions(request, team)
        membership = team.memberships.select_related("user").filter(pk=kwargs["member_pk"]).first()
        if membership is None:
            return DRFResponse(
                data={"detail": _("Member not found.")}, status=HTTP_404_NOT_FOUND
            )
        if request.method == "DELETE":
            membership.delete()
            return DRFResponse(status=HTTP_204_NO_CONTENT)
        serializer = MembershipUpdateSerializer(membership, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return self.get_drf_response(
            request=request, data=membership, serializer_class=MembershipListSerializer
        )


class TeamMeetingViewSet(DRFResponseMixin, ViewSet):
    """
    GET    /meetings?team=1&upcoming=true
    POST   /meetings        create (lead or project owner); a reminder is planned
    GET    /meetings/{id}
    PATCH  /meetings/{id}   update; a new time plans a new reminder
    DELETE /meetings/{id}
    """

    permission_classes = (IsTeamMemberOrLeadCanChange,)

    @validate_serializer_data(serializer_class=TeamMeetingQuerySerializer)
    def list(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        filters: dict[str, Any] = kwargs["validated_data"]
        meetings = user_meetings(self, request)
        if filters.get("team"):
            meetings = meetings.filter(team_id=filters["team"])
        if filters.get("upcoming") is True:
            meetings = meetings.filter(scheduled_at__gte=timezone.now())
        elif filters.get("upcoming") is False:
            meetings = meetings.filter(scheduled_at__lt=timezone.now())
        return self.get_drf_response(
            request=request,
            data=meetings,
            serializer_class=TeamMeetingListSerializer,
            many=True,
            paginator=CustomPageNumberPagination(),
        )

    @throttle(rate="10/m", key=SCOPE_USER)
    @validate_serializer_data(serializer_class=TeamMeetingCreateSerializer)
    def create(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        team: Team = kwargs["validated_data"]["team"]
        if not is_team_lead_or_owner(request.user, team):
            raise PermissionDenied(_("Only the team lead or the project owner can do this."))
        meeting: TeamMeeting = kwargs["serializer"].save(created_by=request.user)
        transaction.on_commit(lambda: plan_reminder(meeting))
        transaction.on_commit(
            lambda: publish_team_event(EVENT_MEETING_CREATED, team, meeting_id=meeting.pk)
        )
        return self.get_drf_response(
            request=request,
            data=meeting,
            serializer_class=TeamMeetingDetailSerializer,
            status_code=HTTP_201_CREATED,
        )

    @find_queryset_object_by_query_pk(queryset=user_meetings, entity_name="Meeting")
    def retrieve(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        return self.get_drf_response(
            request=request, data=kwargs["object"], serializer_class=TeamMeetingDetailSerializer
        )

    @find_queryset_object_by_query_pk(queryset=user_meetings, entity_name="Meeting")
    @validate_serializer_data(serializer_class=TeamMeetingUpdateSerializer)
    def partial_update(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        old_time = kwargs["object"].scheduled_at
        meeting: TeamMeeting = kwargs["serializer"].save()
        if meeting.scheduled_at != old_time:
            # The old reminder sees a different time and does nothing.
            transaction.on_commit(lambda: plan_reminder(meeting))
        return self.get_drf_response(
            request=request, data=meeting, serializer_class=TeamMeetingDetailSerializer
        )

    @find_queryset_object_by_query_pk(queryset=user_meetings, entity_name="Meeting")
    def destroy(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        kwargs["object"].delete()
        return DRFResponse(status=HTTP_204_NO_CONTENT)
