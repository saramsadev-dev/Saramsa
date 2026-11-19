"""The digest email: subject, plain text and HTML. Every value from the analysis is escaped."""

from __future__ import annotations

from datetime import datetime
from html import escape

from app.features.digests.schemas import DigestTotals, ProjectDigest


def _change(points: float | None) -> str:
    if points is None:
        return ""
    if points == 0:
        return " (unchanged since the previous run)"
    return f" ({'+' if points > 0 else ''}{points:g} points since the previous run)"


def _text(first_name: str, period: str, totals: DigestTotals, projects: list[ProjectDigest], app_url: str) -> str:
    lines = [
        f"Hi {first_name},",
        "",
        f"Your feedback analysis for {period}: {totals.runs_completed} analyses finished across "
        f"{totals.projects} projects, {totals.comments_analysed} comments analysed.",
        "",
    ]
    for project in projects:
        run = project.latest_run
        lines += [
            f"{project.project_name} ({project.runs_completed} analyses)",
            f"  Latest: {run.name}, {run.comments} comments, {run.sentiment.negative:g}% negative"
            f"{_change(run.negative_change)}",
        ]
        if run.top_issues:
            lines.append("  Top issues: " + ", ".join(f"{i.name} ({i.negative_count})" for i in run.top_issues))
        lines += [f"  - {insight}" for insight in run.insights]
        lines += [f"  {project.url}", ""]
    lines.append(f"Open Saramsa: {app_url}")
    return "\n".join(lines)


def _html(first_name: str, period: str, totals: DigestTotals, projects: list[ProjectDigest], app_url: str) -> str:
    sections = []
    for project in projects:
        run = project.latest_run
        issues = ", ".join(f"{escape(i.name)} ({i.negative_count})" for i in run.top_issues)
        insights = "".join(f"<li>{escape(insight)}</li>" for insight in run.insights)
        sections.append(
            f'<h3 style="margin:24px 0 4px;font-size:16px;">'
            f'<a href="{escape(project.url)}">{escape(project.project_name)}</a></h3>'
            f'<p style="margin:0;color:#555;">{project.runs_completed} analyses this week. '
            f"Latest: {escape(run.name)}, {run.comments} comments, "
            f"{run.sentiment.negative:g}% negative{escape(_change(run.negative_change))}.</p>"
            + (f'<p style="margin:4px 0;">Top issues: {issues}</p>' if issues else "")
            + (f"<ul>{insights}</ul>" if insights else "")
        )
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8"></head>'
        '<body style="font-family:-apple-system,Segoe UI,Roboto,sans-serif;color:#222;max-width:600px;margin:auto;">'
        f"<h2>Saramsa weekly digest</h2><p>{escape(period)}</p>"
        f"<p>Hi {escape(first_name)},</p>"
        f"<p>{totals.runs_completed} analyses finished across {totals.projects} projects, "
        f"{totals.comments_analysed} comments analysed.</p>"
        + "".join(sections)
        + f'<p style="margin-top:28px;"><a href="{escape(app_url)}">Open Saramsa</a></p>'
        '<p style="font-size:11px;color:#999;">You get this because you turned on the weekly digest for this '
        "workspace. Turn it off in Settings.</p></body></html>"
    )


def render(
    *,
    workspace_name: str,
    first_name: str,
    since: datetime,
    until: datetime,
    totals: DigestTotals,
    projects: list[ProjectDigest],
    app_url: str,
) -> tuple[str, str, str]:
    period = f"{since:%b %d} to {until:%b %d, %Y}"
    subject = f"Saramsa weekly digest: {workspace_name}"
    return (
        subject,
        _text(first_name, period, totals, projects, app_url),
        _html(first_name, period, totals, projects, app_url),
    )
