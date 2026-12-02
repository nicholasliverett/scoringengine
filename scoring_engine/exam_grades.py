"""Practical exam grades: attendance plus up/down checks, scored out of 100.

Attendance is a white-team setting. The remaining ``100 - attendance`` points
are split evenly across a team's threat checks; a threat earns its share only
while its latest completed result passes. Named services (SSH, HTTP) add
nothing: each one subtracts half of a threat's share while its latest result is
down. Totals never go below zero.
"""

from collections import defaultdict
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.sql import func

from scoring_engine.config import config
from scoring_engine.engine.basic_check import CHECK_TIMED_OUT_TEXT
from scoring_engine.models.check import Check
from scoring_engine.models.exam_credential import ExamParticipation
from scoring_engine.models.round import Round
from scoring_engine.models.score_adjustment import ScoreAdjustment
from scoring_engine.models.service import Service
from scoring_engine.models.setting import Setting
from scoring_engine.models.team import Team

ATTENDANCE_SETTING = "exam_participation_points"
TOTAL_POINTS = 100


def clamp_attendance(value):
    """Return attendance as an integer from 0 to TOTAL_POINTS; unparseable values become 0."""
    try:
        points = int(value)
    except (TypeError, ValueError):
        return 0
    return min(TOTAL_POINTS, max(0, points))


def get_attendance_points():
    setting = Setting.get_setting(ATTENDANCE_SETTING)
    return clamp_attendance(setting.value if setting else config.exam_participation_points)


def check_category(exam_display):
    return "service" if exam_display == "name" else "threat"


def split_threat_points(attendance, threat_count):
    """Split ``TOTAL_POINTS - attendance`` evenly across threats, in order.

    When it does not divide evenly the earliest threats get one extra point, so
    the shares always add up to the remaining points.
    """
    remaining = TOTAL_POINTS - clamp_attendance(attendance)
    if threat_count <= 0:
        return []
    base, leftover = divmod(remaining, threat_count)
    return [base + 1 if index < leftover else base for index in range(threat_count)]


def service_penalty(attendance, threat_count):
    """Points a down service subtracts: half of an even threat share, rounded half up."""
    remaining = TOTAL_POINTS - clamp_attendance(attendance)
    if threat_count <= 0:
        return 0
    return (remaining + threat_count) // (2 * threat_count)


def _latest_check_rows(session, team_ids):
    latest_checks = (
        session.query(Check.service_id, func.max(Check.id).label("check_id"))
        .filter(Check.completed.is_(True))
        .group_by(Check.service_id)
        .subquery()
    )
    return (
        session.query(Service.id, Service.team_id, Service.name, Service.exam_display, Service.port, Check.result)
        .select_from(Service)
        .outerjoin(latest_checks, latest_checks.c.service_id == Service.id)
        .outerjoin(Check, Check.id == latest_checks.c.check_id)
        .filter(Service.team_id.in_(team_ids))
        .order_by(Service.team_id, Service.id)
        .all()
    )


def team_grades(session, team_ids):
    """Return ``{team_id: grade}`` for the given teams.

    Each grade has ``attendance`` (``present``, ``points_earned``, ``points_max``),
    ``checks`` in service order, ``total``, and ``total_max``. A check's
    ``passing`` is True, False, or None when no check has completed. Services
    have ``points_max`` 0, a ``penalty``, and ``points_earned`` of ``-penalty``
    while down.
    """
    team_ids = list(team_ids)
    if not team_ids:
        return {}
    attendance = get_attendance_points()
    present = {
        team_id
        for (team_id,) in session.query(ExamParticipation.team_id).filter(ExamParticipation.team_id.in_(team_ids))
    }

    checks_by_team = {team_id: [] for team_id in team_ids}
    for service_id, team_id, name, exam_display, port, result in _latest_check_rows(session, team_ids):
        if exam_display not in ("name", "finding", "threat"):
            exam_display = "finding"
        checks_by_team[team_id].append(
            {
                "service_id": service_id,
                "name": name,
                "exam_display": exam_display,
                "category": check_category(exam_display),
                "port": port,
                "passing": None if result is None else bool(result),
            }
        )

    grades = {}
    for team_id in team_ids:
        checks = checks_by_team[team_id]
        threats = [check for check in checks if check["category"] == "threat"]
        penalty = service_penalty(attendance, len(threats))
        for check, share in zip(threats, split_threat_points(attendance, len(threats))):
            check["points_max"] = share
            check["points_earned"] = share if check["passing"] is True else 0
        for check in checks:
            if check["category"] == "service":
                check["points_max"] = 0
                check["penalty"] = penalty
                check["points_earned"] = -penalty if check["passing"] is False else 0
        attendance_earned = attendance if team_id in present else 0
        grades[team_id] = {
            "attendance": {"present": team_id in present, "points_earned": attendance_earned, "points_max": attendance},
            "checks": checks,
            "total": max(0, attendance_earned + sum(check["points_earned"] for check in checks)),
            "total_max": attendance + sum(check["points_max"] for check in checks),
        }
    return grades


def _up_down(passing):
    if passing is None:
        return ""
    return "Up" if passing else "Down"


def _recent_check_histories(session, team_ids):
    if not team_ids:
        return {}
    # Anchor to the last finished round so the window doesn't drift after scoring stops.
    last_round_end = session.query(func.max(Round.round_end)).scalar()
    if last_round_end is None:
        return {}

    # A service can have multiple checks in a round. Use the highest completed
    # check ID per round, consistent with the grade's latest-result rule.
    recent_checks = (
        session.query(func.max(Check.id).label("check_id"))
        .select_from(Round)
        .join(Check, Check.round_id == Round.id)
        .join(Service, Service.id == Check.service_id)
        .filter(
            Round.round_end.between(last_round_end - timedelta(minutes=10), last_round_end),
            Service.team_id.in_(team_ids),
            Check.completed.is_(True),
        )
        .group_by(Check.service_id, Check.round_id)
        .subquery()
    )
    results = (
        session.query(Check.service_id, Check.result, Check.reason)
        .join(recent_checks, recent_checks.c.check_id == Check.id)
        .order_by(Check.id)
        .all()
    )
    histories = defaultdict(list)
    for service_id, passed, reason in results:
        if reason == CHECK_TIMED_OUT_TEXT:
            histories[service_id].append("T")
        elif passed is not None:
            histories[service_id].append("P" if passed else "F")
    return histories


def _check_cell(check, histories):
    status = _up_down(check["passing"])
    history = histories.get(check["service_id"])
    if not status or not history:
        return status
    last_five = "".join(history[-5:])
    counts = " ".join(f"{history.count(code)}{code}" for code in "PFT")
    return f"{status} [{last_five}] {counts}"


def grade_sheet(session, *, include_history=False):
    """Return the white-team grid, optionally with check history for the CSV."""
    teams = session.query(Team).filter(Team.color == "Blue").order_by(Team.id).all()
    team_ids = [team.id for team in teams]
    grades = team_grades(session, team_ids)
    histories = _recent_check_histories(session, team_ids) if include_history else {}

    columns = []
    for team in teams:
        for check in grades[team.id]["checks"]:
            if check["name"] not in columns:
                columns.append(check["name"])

    rows = []
    threat_shares = set()
    service_penalties = set()
    for team in teams:
        grade = grades[team.id]
        values = {}
        for check in grade["checks"]:
            values[check["name"]] = _check_cell(check, histories)
            if check["category"] == "service":
                service_penalties.add(check["penalty"])
            else:
                threat_shares.add(check["points_max"])
        rows.append(
            {
                "team": team.name,
                "attendance": "Up" if grade["attendance"]["present"] else "Down",
                "checks": values,
                "total": grade["total"],
                "total_max": grade["total_max"],
            }
        )

    return {
        "attendance": get_attendance_points(),
        "threat_points": sorted(threat_shares),
        "service_penalties": sorted(service_penalties),
        "columns": columns,
        "rows": rows,
    }


def set_attendance_points(session, points):
    """Save attendance and update the credit already awarded to teams that logged in."""
    points = clamp_attendance(points)
    setting = Setting.get_setting(ATTENDANCE_SETTING)
    if setting is None:
        setting = Setting(name=ATTENDANCE_SETTING, value=str(points))
    else:
        setting.value = str(points)
    session.add(setting)
    session.query(ScoreAdjustment).filter(ScoreAdjustment.id.in_(select(ExamParticipation.score_adjustment_id))).update(
        {ScoreAdjustment.points: points}, synchronize_session=False
    )
    session.commit()
    Setting.clear_cache(ATTENDANCE_SETTING)
    return points
