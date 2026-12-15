"""
python manage.py seed [--users 20] [--projects 5] [--tasks 8] [--clear] [--random-seed 42]

Fills all 15 models with test data. Every table is filled with one
bulk_create (no queries inside loops) and the password is hashed once.
The seeded users have emails @seed.taskflow.local, so --clear deletes only them
and their data, never real accounts.
"""

import random
from datetime import timedelta
from typing import Any, Iterable, TypeVar

from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandParser
from django.db import transaction
from django.db.models import Model
from django.utils import timezone

from apps.accounts.models import Notification, Profile, User
from apps.comments.models import Comment, Mention, Reaction
from apps.projects.models import Milestone, Project, ProjectLink
from apps.tasks.models import Label, Task, TaskPriority, TaskStatus, TimeEntry
from apps.teams.models import Membership, Team, TeamMeeting


M = TypeVar("M", bound=Model)

SEED_PASSWORD = "SeedPass123!"
SEED_EMAIL_DOMAIN = "seed.taskflow.local"
SEED_ADMIN_EMAIL = f"admin@{SEED_EMAIL_DOMAIN}"
BATCH_SIZE = 500

DEFAULT_USERS = 20
DEFAULT_PROJECTS = 5
DEFAULT_TASKS_PER_PROJECT = 8
TEAMS_PER_PROJECT = 2
MEMBERS_PER_TEAM = (2, 5)
MEETINGS_PER_TEAM = 2
MILESTONES_PER_PROJECT = 3
LINKS_PER_PROJECT = 2
TIME_ENTRIES_PER_TASK = (0, 3)
COMMENTS_PER_TASK = (0, 3)
NOTIFICATIONS_PER_USER = (1, 3)

FIRST_NAMES = (
    "Alan", "Aruzhan", "Dias", "Sanat", "Temirlan", "Aigerim", "Yerdaulet", "Dana", "Nurlan", "Madina",
)
LAST_NAMES = ("Musabek", "Kairatbek", "Ulykbek", "Seitkali", "Abenova", "Makulbek", "Omarova", "Zhanibekov")
POSITIONS = ("Backend developer", "Frontend developer", "QA engineer", "Designer", "Project manager", "DevOps")
PROJECT_NAMES = (
    "TaskFlow Mobile", "University Portal", "Shop Backend", "Chat Service", "Analytics", "Library", "CRM", "Booking",
)
TEAM_NAMES = ("Backend", "Frontend", "QA", "Design", "DevOps")
LABELS = (("bug", "#d73a4a"), ("feature", "#0e8a16"), ("docs", "#0075ca"), ("urgent", "#e99695"))
TASK_TITLES = (
    "Set up the database", "Write the login page", "Add the Redis cache", "Fix the 500 error",
    "Write unit tests", "Add Celery tasks", "Translate the emails", "Update the README",
    "Draw the ER diagram", "Add pagination", "Review the pull request", "Deploy to the server",
)
COMMENT_TEXTS = (
    "I started working on it.", "Can you check my changes?", "Looks good to me!",
    "There is a bug here, please look.", "Done, moving to review.", "Let's discuss it at the meeting.",
)


def project_name(number: int) -> str:
    """TaskFlow Mobile, University Portal, ... then TaskFlow Mobile 9, ..."""
    name = PROJECT_NAMES[number % len(PROJECT_NAMES)]
    return name if number < len(PROJECT_NAMES) else f"{name} {number + 1}"


def bulk(model: type[M], objects: Iterable[M]) -> list[M]:
    """One INSERT per BATCH_SIZE rows. Returns the objects with their ids."""
    return model.objects.bulk_create(list(objects), batch_size=BATCH_SIZE)


class Command(BaseCommand):
    help = "Fill the database with test data for all models."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--users", type=int, default=DEFAULT_USERS, help="Number of users.")
        parser.add_argument("--projects", type=int, default=DEFAULT_PROJECTS, help="Number of projects.")
        parser.add_argument(
            "--tasks", type=int, default=DEFAULT_TASKS_PER_PROJECT, help="Tasks in each project."
        )
        parser.add_argument("--clear", action="store_true", help="Delete the old seed data first.")
        parser.add_argument("--random-seed", type=int, default=None, help="Same data on every run.")

    def handle(self, *args: Any, **options: Any) -> None:
        if options["users"] < 2 or options["projects"] < 1 or options["tasks"] < 1:
            self.stderr.write(self.style.ERROR("Use at least 2 users, 1 project and 1 task."))
            return

        self.random = random.Random(options["random_seed"])

        with transaction.atomic():
            if options["clear"]:
                self.clear()
            elif User.objects.filter(email__endswith=f"@{SEED_EMAIL_DOMAIN}").exists():
                self.stderr.write(
                    self.style.WARNING("Seed data already exists. Run again with --clear.")
                )
                return
            counts = self.seed(options["users"], options["projects"], options["tasks"])

        try:
            cache.clear()  # the cached stats and counters are old now
        except Exception as error:  # Redis is not running: the data is saved anyway
            self.stderr.write(self.style.WARNING(f"Cache was not cleared: {error}"))

        for name, count in counts.items():
            self.stdout.write(f"  {name:<14} {count}")
        self.stdout.write(
            self.style.SUCCESS(
                f"Done. Log in as {SEED_ADMIN_EMAIL} (staff) or user1@{SEED_EMAIL_DOMAIN}, "
                f"password: {SEED_PASSWORD}"
            )
        )

    # ------------------------------------------------------------------ clear

    def clear(self) -> None:
        """Delete only the seed users and everything that belongs to them."""
        users = User.objects.filter(email__endswith=f"@{SEED_EMAIL_DOMAIN}")
        projects = Project.objects.filter(owner__in=users)
        tasks = Task.objects.filter(project__in=projects)

        # PROTECT foreign keys: delete from the bottom up.
        Comment.objects.filter(task__in=tasks).delete()
        TimeEntry.objects.filter(task__in=tasks).delete()
        tasks.delete()
        projects.delete()  # labels, teams, milestones and links go with CASCADE
        deleted, _per_model = users.delete()
        self.stdout.write(f"Old seed data deleted ({deleted} rows).")

    # ------------------------------------------------------------------- seed

    def seed(self, users_count: int, projects_count: int, tasks_per_project: int) -> dict[str, int]:
        rnd = self.random
        now = timezone.now()
        today = timezone.localdate()
        password = make_password(SEED_PASSWORD)  # hashing is slow: only once

        # Users: one staff admin + ordinary verified users.
        users = bulk(User, [
            User(
                email=SEED_ADMIN_EMAIL, password=password, first_name="Admin", last_name="Seed",
                is_staff=True, is_superuser=True, is_email_verified=True,
            ),
            *[
                User(
                    email=f"user{number}@{SEED_EMAIL_DOMAIN}",
                    password=password,
                    first_name=rnd.choice(FIRST_NAMES),
                    last_name=rnd.choice(LAST_NAMES),
                    preferred_language=rnd.choice(User.Language.values),
                    is_email_verified=True,
                )
                for number in range(1, users_count + 1)
            ],
        ])
        members = users[1:]

        profiles = bulk(Profile, [
            Profile(
                user=user,
                position=rnd.choice(POSITIONS),
                phone=f"+7 701 {rnd.randint(1000000, 9999999)}",
                bio=f"Hi, I am {user.first_name}.",
            )
            for user in users
        ])

        projects = bulk(Project, [
            Project(
                name=project_name(number),
                description="A project created by the seed command.",
                owner=rnd.choice(members),
                status=rnd.choice(Project.Status.values),
                deadline=today + timedelta(days=rnd.randint(7, 120)),
            )
            for number in range(projects_count)
        ])

        milestones = bulk(Milestone, [
            Milestone(
                project=project, title=f"Milestone {number}",
                due_date=today + timedelta(days=14 * number), is_completed=number == 1,
            )
            for project in projects
            for number in range(1, MILESTONES_PER_PROJECT + 1)
        ])

        links = bulk(ProjectLink, [
            ProjectLink(project=project, title=title, url=f"https://example.com/{project.pk}/{title.lower()}")
            for project in projects
            for title in ("Repository", "Docs")[:LINKS_PER_PROJECT]
        ])

        teams = bulk(Team, [
            Team(project=project, name=name, description=f"{name} team of {project.name}.")
            for project in projects
            for name in rnd.sample(TEAM_NAMES, TEAMS_PER_PROJECT)
        ])

        # Members of each team: different users, the first one is the lead.
        team_members: dict[int, list[User]] = {
            team.pk: rnd.sample(members, min(len(members), rnd.randint(*MEMBERS_PER_TEAM)))
            for team in teams
        }
        memberships = bulk(Membership, [
            Membership(
                team=team, user=user,
                role=Membership.ROLE_LEAD if index == 0 else Membership.ROLE_MEMBER,
            )
            for team in teams
            for index, user in enumerate(team_members[team.pk])
        ])

        meetings = bulk(TeamMeeting, [
            TeamMeeting(
                team=team,
                title=f"Sprint meeting {number}",
                agenda="Plans, problems and the demo.",
                scheduled_at=now + timedelta(days=number * 7, hours=rnd.randint(1, 8)),
                created_by=team_members[team.pk][0],
            )
            for team in teams
            for number in range(1, MEETINGS_PER_TEAM + 1)
        ])

        labels = bulk(Label, [
            Label(project=project, name=name, color=color)
            for project in projects
            for name, color in LABELS
        ])
        labels_by_project: dict[int, list[Label]] = {}
        for label in labels:
            labels_by_project.setdefault(label.project_id, []).append(label)

        # Who can work on a project: the owner and the members of its teams.
        participants: dict[int, list[User]] = {project.pk: [project.owner] for project in projects}
        for team in teams:
            for user in team_members[team.pk]:
                if user not in participants[team.project_id]:
                    participants[team.project_id].append(user)

        tasks = bulk(Task, [
            Task(
                project=project,
                title=rnd.choice(TASK_TITLES),
                description="Created by the seed command.",
                assignee=rnd.choice(participants[project.pk]),
                created_by=project.owner,
                status=rnd.choice(TaskStatus.values),
                priority=rnd.choice(TaskPriority.values),
                due_date=today + timedelta(days=rnd.randint(1, 60)),
            )
            for project in projects
            for _number in range(tasks_per_project)
        ])

        task_labels = bulk(Task.labels.through, [
            Task.labels.through(task_id=task.pk, label_id=label.pk)
            for task in tasks
            for label in rnd.sample(labels_by_project[task.project_id], rnd.randint(0, 2))
        ])

        time_entries = bulk(TimeEntry, [
            TimeEntry(
                task=task,
                user=rnd.choice(participants[task.project_id]),
                minutes=rnd.choice((15, 30, 45, 60, 90, 120, 240)),
                note="Work on the task.",
                spent_on=today - timedelta(days=rnd.randint(0, 6)),
            )
            for task in tasks
            for _number in range(rnd.randint(*TIME_ENTRIES_PER_TASK))
        ])

        comments = bulk(Comment, [
            Comment(task=task, author=rnd.choice(participants[task.project_id]), content=rnd.choice(COMMENT_TEXTS))
            for task in tasks
            for _number in range(rnd.randint(*COMMENTS_PER_TASK))
        ])
        project_of_task: dict[int, int] = {task.pk: task.project_id for task in tasks}

        mentions = bulk(Mention, [
            Mention(comment=comment, user=user)
            for comment in comments
            if rnd.random() < 0.4
            for user in rnd.sample(participants[project_of_task[comment.task_id]], 1)
        ])

        reactions = bulk(Reaction, [
            Reaction(comment=comment, user=user, kind=rnd.choice(Reaction.Kind.values))
            for comment in comments
            for user in rnd.sample(
                participants[project_of_task[comment.task_id]],
                rnd.randint(0, min(2, len(participants[project_of_task[comment.task_id]]))),
            )
        ])

        notifications = bulk(Notification, [
            Notification(
                user=user,
                title=rnd.choice(("New task for you", "You were mentioned", "Meeting tomorrow")),
                message="Created by the seed command.",
                is_read=rnd.random() < 0.5,
            )
            for user in members
            for _number in range(rnd.randint(*NOTIFICATIONS_PER_USER))
        ])

        return {
            "users": len(users),
            "profiles": len(profiles),
            "projects": len(projects),
            "milestones": len(milestones),
            "project links": len(links),
            "teams": len(teams),
            "memberships": len(memberships),
            "meetings": len(meetings),
            "labels": len(labels),
            "tasks": len(tasks),
            "task labels": len(task_labels),
            "time entries": len(time_entries),
            "comments": len(comments),
            "mentions": len(mentions),
            "reactions": len(reactions),
            "notifications": len(notifications),
        }
