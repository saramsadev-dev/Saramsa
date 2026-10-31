"""Work-items HTTP routes (ported from the DRF views in work_items/views/ and
work_items/v2/views.py).

Two routers:

* ``router`` — mounted at ``/api/work-items`` (old ``work_items/urls.py``).
* ``insights_router`` — mounted at ``/api/insights``: the work-items views that
  the old ``apis/insights_urls.py`` exposed under legacy paths.

Routes are registered in the old ``urlpatterns`` order (first match wins).
Paths, methods, status codes and bodies are unchanged.
"""

import asyncio
import csv
import io
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from apis.core.error_handlers import handle_service_errors
from apis.core.request import ApiRequest, api_request
from apis.core.response import StandardResponse
from apis.core.throttling import WorkItemGenerationThrottle
from authentication.permissions import IsProjectAdmin, IsProjectEditor, IsProjectViewer

from .services import get_devops_service, get_quality_gate_service, get_review_service
from .services.provider_adapters import (
    get_default_process_template,
    get_provider_config,
    get_supported_work_item_providers,
)

logger = logging.getLogger(__name__)

router = APIRouter()
insights_router = APIRouter()

V2_PREVIEW_MAX_ROWS = 2000


def _first_successful_push_result(push_result):
    results = (push_result or {}).get("results") or []
    for result in results:
        if result.get("success"):
            return result
    return {}


def _authed_user_id(request: ApiRequest):
    return request.user.id if hasattr(request, 'user') and request.user.is_authenticated else None


# ---------------------------------------------------------------------------
# Review queue (was views/review_views.py)
# ---------------------------------------------------------------------------

@handle_service_errors
def _review_queue_list(request: ApiRequest):
    """GET /api/work-items/review/ - list pending candidates."""
    project_id = request.query_params.get('project_id')
    if not project_id:
        return StandardResponse.validation_error(detail="project_id is required.", instance=request.path)

    filters = {}
    for key in ('priority', 'feature_area', 'analysis_id', 'date_from', 'date_to'):
        val = request.query_params.get(key)
        if val:
            filters[key] = val

    status_filter = request.query_params.get('status', 'pending')
    service = get_review_service()

    if status_filter == 'pending':
        candidates = service.get_pending_candidates(project_id, filters or None)
    else:
        candidates = service.repo.get_candidates_by_status(project_id, status_filter)

    logger.debug(
        "Listing review queue",
        extra={
            "project_id": project_id,
            "status": status_filter,
            "filter_keys": list(filters.keys()),
            "count": len(candidates),
        },
    )
    if len(candidates) == 0:
        # Check if any candidates exist at all for this project
        all_candidates = service.repo.get_all_work_items_flat(project_id)
        logger.warning(
            "Review queue returned no candidates; project has other candidates",
            extra={"project_id": project_id, "total_candidates": len(all_candidates)},
        )
        if all_candidates:
            logger.debug(
                "Sample candidate fields",
                extra={"candidate_keys": list(all_candidates[0].keys())},
            )

    return StandardResponse.success(data={
        'candidates': candidates,
        'count': len(candidates),
    })


@handle_service_errors
def _review_queue_stats(request: ApiRequest):
    """GET /api/work-items/review/stats/ - queue statistics."""
    project_id = request.query_params.get('project_id')
    if not project_id:
        return StandardResponse.validation_error(detail="project_id is required.", instance=request.path)

    stats = get_review_service().get_stats(project_id)
    logger.debug(
        "Computed review queue stats",
        extra={"project_id": project_id, "stat_keys": list(stats.keys())},
    )
    return StandardResponse.success(data=stats)


@handle_service_errors
def _candidate_approve(request: ApiRequest):
    """POST /api/work-items/review/approve/ - approve a candidate."""
    candidate_id = request.data.get('candidate_id')
    project_id = request.data.get('project_id')
    edits = request.data.get('edits')

    if not candidate_id or not project_id:
        return StandardResponse.validation_error(
            detail="candidate_id and project_id are required.", instance=request.path)

    user_id = str(request.user.id)
    service = get_review_service()

    try:
        candidate = service.approve_candidate(candidate_id, user_id, project_id, edits)
    except ValueError as e:
        return StandardResponse.not_found(detail=str(e), instance=request.path)

    # Auto-push to external platform if configured
    push_result = None
    try:
        from integrations.services import get_project_service
        project_service = get_project_service()
        project_config = project_service.get_project(project_id, user_id)
        # Skip auto-push when this candidate was already pushed — re-approving
        # must not create a duplicate external ticket (idempotency guard).
        if (
            project_config
            and project_config.get('auto_push_on_approve', True)
            and not (isinstance(candidate, dict) and candidate.get('_already_pushed'))
        ):
            devops_service = get_devops_service()
            push_result = devops_service.submit_to_external_platform(
                user_id=user_id,
                work_items=[candidate],
                platform=project_config.get('push_target_platform', 'azure'),
                project_config=project_config,
            )
            first_result = _first_successful_push_result(push_result)
            if first_result:
                push_updates = {
                    'push_status': 'pushed',
                    'external_id': first_result.get('work_item_id') or first_result.get('issue_key') or push_result.get('external_id'),
                    'external_url': first_result.get('url') or push_result.get('external_url'),
                    'external_platform': project_config.get('push_target_platform', 'azure'),
                    'pushed_at': datetime.now(timezone.utc).isoformat(),
                    'push_error': '',
                }
            else:
                push_updates = {
                    'push_status': 'failed',
                    'external_platform': project_config.get('push_target_platform', 'azure'),
                    'push_error': ((push_result.get('results') or [{}])[0]).get('error') or 'Push failed',
                }
            service.repo.update_candidate_status(candidate_id, project_id, push_updates)
            candidate.update(push_updates)
    except Exception as e:
        # Handled outcome (recorded as push_status=failed below), not a server error.
        logger.warning(
            "Auto-push to external tracker failed; recorded as failed",
            extra={"candidate_id": candidate_id, "project_id": project_id},
        )
        try:
            service.repo.update_candidate_status(candidate_id, project_id, {
                'push_status': 'failed',
                'push_error': str(e),
            })
        except Exception:
            pass

    return StandardResponse.success(
        data={'candidate': candidate, 'push_result': push_result},
        message="Candidate approved successfully",
    )


@handle_service_errors
def _candidate_dismiss(request: ApiRequest):
    """POST /api/work-items/review/dismiss/ - dismiss a candidate."""
    candidate_id = request.data.get('candidate_id')
    project_id = request.data.get('project_id')
    reason = request.data.get('reason')

    if not all([candidate_id, project_id, reason]):
        return StandardResponse.validation_error(
            detail="candidate_id, project_id, and reason are required.", instance=request.path)

    user_id = str(request.user.id)
    try:
        candidate = get_review_service().dismiss_candidate(candidate_id, user_id, project_id, reason)
    except ValueError as e:
        return StandardResponse.validation_error(detail=str(e), instance=request.path)

    return StandardResponse.success(data={'candidate': candidate}, message="Candidate dismissed")


@handle_service_errors
def _candidate_snooze(request: ApiRequest):
    """POST /api/work-items/review/snooze/ - snooze a candidate."""
    candidate_id = request.data.get('candidate_id')
    project_id = request.data.get('project_id')
    snooze_days = request.data.get('snooze_days')

    if not all([candidate_id, project_id, snooze_days]):
        return StandardResponse.validation_error(
            detail="candidate_id, project_id, and snooze_days are required.", instance=request.path)

    try:
        snooze_days = int(snooze_days)
    except (TypeError, ValueError):
        return StandardResponse.validation_error(detail="snooze_days must be an integer.", instance=request.path)

    user_id = str(request.user.id)
    try:
        candidate = get_review_service().snooze_candidate(candidate_id, user_id, project_id, snooze_days)
    except ValueError as e:
        return StandardResponse.not_found(detail=str(e), instance=request.path)

    return StandardResponse.success(data={'candidate': candidate}, message="Candidate snoozed")


@handle_service_errors
def _candidate_merge(request: ApiRequest):
    """POST /api/work-items/review/merge/ - merge two candidates."""
    source_id = request.data.get('source_candidate_id')
    target_id = request.data.get('target_candidate_id')
    project_id = request.data.get('project_id')

    if not all([source_id, target_id, project_id]):
        return StandardResponse.validation_error(
            detail="source_candidate_id, target_candidate_id, and project_id are required.",
            instance=request.path)

    user_id = str(request.user.id)
    try:
        target = get_review_service().merge_candidates(source_id, target_id, user_id, project_id)
    except ValueError as e:
        return StandardResponse.not_found(detail=str(e), instance=request.path)

    return StandardResponse.success(data={'candidate': target}, message="Candidates merged")


@handle_service_errors
def _candidate_batch_approve(request: ApiRequest):
    """POST /api/work-items/review/batch-approve/ - approve multiple candidates."""
    candidate_ids = request.data.get('candidate_ids', [])
    project_id = request.data.get('project_id')

    if not candidate_ids or not project_id:
        return StandardResponse.validation_error(
            detail="candidate_ids and project_id are required.", instance=request.path)

    user_id = str(request.user.id)
    result = get_review_service().batch_approve(candidate_ids, user_id, project_id, auto_push=True)
    return StandardResponse.success(data=result, message=f"Batch approve complete: {result['approved']} approved")


@handle_service_errors
def _candidate_update(request: ApiRequest):
    """PUT /api/work-items/review/update/ - update fields without changing status."""
    candidate_id = request.data.get('candidate_id')
    project_id = request.data.get('project_id')
    updates = request.data.get('updates', {})

    if not candidate_id or not project_id:
        return StandardResponse.validation_error(
            detail="candidate_id and project_id are required.", instance=request.path)

    try:
        candidate = get_review_service().update_candidate_fields(candidate_id, project_id, updates)
    except ValueError as e:
        return StandardResponse.not_found(detail=str(e), instance=request.path)

    return StandardResponse.success(data={'candidate': candidate}, message="Candidate updated")


@handle_service_errors
def _candidate_retry_push(request: ApiRequest):
    """POST /api/work-items/review/retry-push/ - retry a failed push."""
    candidate_id = request.data.get('candidate_id')
    project_id = request.data.get('project_id')

    if not candidate_id or not project_id:
        return StandardResponse.validation_error(
            detail="candidate_id and project_id are required.", instance=request.path)

    user_id = str(request.user.id)
    try:
        candidate = get_review_service().retry_push(candidate_id, project_id, user_id)
    except ValueError as e:
        return StandardResponse.validation_error(detail=str(e), instance=request.path)

    return StandardResponse.success(data={'candidate': candidate}, message="Push retried successfully")


# ---------------------------------------------------------------------------
# Core work items (was views/work_item_views.py)
# ---------------------------------------------------------------------------

@handle_service_errors
async def _work_item_generation(request: ApiRequest):
    """Generate work items based on analysis data and template (Azure DevOps or Jira).

    Runs on a private event loop in a worker thread (see the route), exactly
    like the old ``async_to_sync`` view, so the blocking service calls below
    never stall the server's loop.
    """
    logger.info("WorkItemGenerationView called")

    from billing.quota import check_quota, record_usage, QuotaExceeded

    analysis_data = request.data.get("analysis_data")
    if isinstance(analysis_data, dict):
        top_keys = sorted(analysis_data.keys())
        has_narration = bool(analysis_data.get("narration"))
        cached_cands = analysis_data.get("work_item_candidates")
        cached_cands_len = len(cached_cands) if isinstance(cached_cands, list) else 0
        logger.debug(
            "Received analysis data for work item generation",
            extra={
                "top_level_key_count": len(top_keys),
                "has_narration": has_narration,
                "cached_candidate_count": cached_cands_len,
            },
        )
    # Default left as None on purpose: the per-provider override at
    # `get_default_process_template(provider_config.provider)` only fires
    # for falsy values, so defaulting to "Agile" here would make the
    # provider-aware fallback below dead code.
    process_template = request.data.get("process_template")
    incoming_project_id = request.data.get("project_id")
    platform = request.data.get("platform", "azure")
    company_name = request.data.get("company_name")
    project_metadata = request.data.get("project_metadata")
    comments = request.data.get("comments", [])

    user_id = _authed_user_id(request) or "anonymous"
    user_id_str = str(user_id)

    if not analysis_data:
        return StandardResponse.validation_error(detail="Analysis data is required.", instance=request.path)

    try:
        provider_config = get_provider_config(platform)
    except ValueError as exc:
        return StandardResponse.validation_error(
            detail=str(exc),
            instance=request.path,
        )

    process_template = process_template or get_default_process_template(
        provider_config.provider
    )

    # Validate project ID is provided
    if not incoming_project_id:
        return StandardResponse.validation_error(
            detail="Project ID is required. Please select or create a project first.",
            errors=[{"field": "project_id", "message": "This field is required."}],
            instance=request.path
        )

    # Get project context
    from feedback_analysis.services import get_analysis_service
    analysis_service = get_analysis_service()

    try:
        resolved_project_id, project_doc, is_draft = analysis_service.ensure_project_context(
            incoming_project_id,
            user_id_str,
        )
    except ValueError as e:
        return StandardResponse.validation_error(
            detail=str(e),
            instance=request.path
        )

    project_org_id = (project_doc or {}).get("organizationId") or (project_doc or {}).get("organization_id")
    try:
        check_quota(user_id_str, "work_item_gen", organization_id=project_org_id)
    except QuotaExceeded as exc:
        return StandardResponse.error(title="Quota exceeded", detail=str(exc), status_code=429, instance=request.path)

    # Generate work items using DevOps service
    devops_service = get_devops_service()
    try:
        result = await devops_service.generate_work_items_from_analysis(
            analysis_data=analysis_data,
            platform=provider_config.provider,
            process_template=process_template,
            company_name=company_name,
            project_metadata=project_metadata,
            comments=comments if isinstance(comments, list) else [],
            user_id=user_id_str,
        )
    except ConnectionError:
        raise
    except Exception as e:
        logger.exception("Failed to generate work items")
        return StandardResponse.internal_server_error(
            detail=f"Work item generation failed: {e}",
            instance=request.path
        )

    work_items = result.get("work_items") or []

    # Add project context to work items
    for item in work_items:
        item["project_id"] = resolved_project_id

    # Save work items if project exists
    if resolved_project_id and work_items:
        try:
            analysis_id = None
            if isinstance(analysis_data, dict):
                raw = analysis_data.get("analysis_id") or analysis_data.get("id")
                if raw is not None and str(raw).strip().lower() not in ("", "none"):
                    analysis_id = str(raw).strip()
            saved_work_items = devops_service.create_work_items(
                user_id=user_id_str,
                work_items=work_items,
                platform=provider_config.provider,
                project_id=resolved_project_id,
                analysis_id=analysis_id
            )
            result["saved_id"] = saved_work_items.get("id") if saved_work_items else None
        except Exception:
            logger.exception("Failed to save work items")

    # Add context information
    result["context"] = {
        "project_id": resolved_project_id,
        "project_status": project_doc.get("status", "draft" if is_draft else "active"),
        "config_state": project_doc.get("config_state", "unconfigured" if is_draft else "complete"),
        "is_draft": is_draft,
    }

    # Add grouped work items for frontend compatibility
    result["work_items_by_feature"] = devops_service.group_work_items_by_feature(work_items)

    record_usage(user_id_str, "work_item_gen", organization_id=project_org_id)

    return StandardResponse.success(data=result, message="Work items generated successfully")


@handle_service_errors
def _work_item_submission(request: ApiRequest):
    """Submit work items to external platforms (Azure DevOps/Jira/Asana/Linear)."""
    logger.info("WorkItemSubmissionView called")

    user_id = _authed_user_id(request)
    if not user_id:
        return StandardResponse.unauthorized(detail="Authentication required", instance=request.path)

    user_id_str = str(user_id)
    project_id = request.data.get("project_id")
    work_items = request.data.get("work_items", [])
    user_stories = request.data.get("user_stories", [])  # Also accept user_stories for compatibility
    platform = request.data.get("platform", "azure").lower()

    # Use work_items if provided, otherwise use user_stories for backward compatibility
    if not work_items and user_stories:
        work_items = user_stories

    if not all([project_id, work_items, platform]):
        return StandardResponse.validation_error(
            detail="project_id, work_items (or user_stories), and platform are required",
            instance=request.path
        )

    supported_platforms = get_supported_work_item_providers()
    if platform not in supported_platforms:
        return StandardResponse.validation_error(
            detail=f"platform must be one of {', '.join(repr(item) for item in supported_platforms)}",
            instance=request.path
        )

    # Get project configuration
    try:
        # Import here to avoid circular dependency
        from integrations.services import get_project_service
        project_service = get_project_service()
        project_config = project_service.get_project(project_id, user_id_str)
        if not project_config:
            return StandardResponse.not_found(
                detail=f"Project {project_id} not found",
                instance=request.path
            )
    except Exception:
        logger.exception("Failed to fetch project configuration", extra={"project_id": project_id})
        return StandardResponse.internal_server_error(
            detail="Failed to fetch project configuration",
            instance=request.path
        )

    # Quality gate validation (project-level rules)
    quality_gate = get_quality_gate_service()
    rules = quality_gate.get_rules_for_project(project_id)
    quality_report = quality_gate.evaluate_work_items(work_items, rules)

    if quality_report["items_with_issues"] > 0 and not rules.get("allow_push_with_warnings", False):
        return StandardResponse.validation_error(
            detail="Work items failed quality gate checks.",
            errors=quality_report["issues"],
            instance=request.path
        )

    # Submit work items using DevOps service
    try:
        devops_service = get_devops_service()
        submission_result = devops_service.submit_to_external_platform(
            user_id=user_id_str,
            work_items=work_items,
            platform=platform,
            project_config=project_config
        )

        # Persist push status on each submitted work item, including partial successes.
        # Any id that reaches the external tracker but fails to persist here is
        # recorded so the response can report it rather than claiming success.
        push_writeback_failures: list[str] = []
        if project_id:
            now_iso = datetime.now(timezone.utc).isoformat()
            results_by_story_id = {
                str(result.get("story_id")): result
                for result in (submission_result.get("results") or [])
                if result.get("story_id") is not None
            }
            for wi in work_items:
                wi_id = wi.get("id")
                if not wi_id:
                    continue
                # Match results strictly by story_id. Never fall back to a
                # positional lookup: the service may return results in a
                # different order/length, so an index-based match could
                # attach another work item's push status/external_id to the
                # wrong work item. A missing match yields an explicit
                # "unknown" status instead of a wrong-row write.
                result_entry = results_by_story_id.get(str(wi_id))
                if result_entry is None:
                    logger.warning(
                        "No submission result matched work item; marking push status unknown",
                        extra={"work_item_id": wi_id},
                    )
                    try:
                        devops_service.work_item_repo.update_candidate_status(
                            wi_id,
                            project_id,
                            {
                                "push_status": "unknown",
                                "external_platform": platform,
                                "push_error": (
                                    "No submission result returned for this "
                                    "work item."
                                ),
                            },
                        )
                    except Exception:
                        logger.exception(
                            "Failed to update push status",
                            extra={"work_item_id": wi_id},
                        )
                    continue
                if result_entry.get("success"):
                    push_updates = {
                        "status": "approved",
                        "push_status": "pushed",
                        "submitted": True,
                        "pushed_at": now_iso,
                        "external_id": result_entry.get("work_item_id") or result_entry.get("issue_key"),
                        "external_url": result_entry.get("url") or "",
                        "external_platform": platform,
                        "push_error": "",
                    }
                else:
                    push_updates = {
                        "push_status": "failed",
                        "external_platform": platform,
                        "push_error": result_entry.get("error") or "Push failed",
                    }
                try:
                    devops_service.work_item_repo.update_candidate_status(wi_id, project_id, push_updates)
                except Exception:
                    logger.exception("Failed to update push status", extra={"work_item_id": wi_id})
                    # Surface the failure instead of reporting a clean push:
                    # the caller must know the ticket exists but isn't tracked.
                    push_writeback_failures.append(str(wi_id))

        if quality_report["items_with_issues"] > 0:
            submission_result["quality_gate"] = quality_report
            submission_result["quality_gate"]["allow_push_with_warnings"] = True

        if push_writeback_failures:
            # The tickets exist externally but this app did not record them.
            # Saying "success" here is what let the same item be pushed twice.
            submission_result["push_writeback_failed"] = push_writeback_failures
            message = (
                f"Work items were created in {platform.title()}, but "
                f"{len(push_writeback_failures)} could not be recorded locally. "
                "Do not push them again — check the tracker before retrying."
            )
        elif submission_result.get("failed_count", 0) == 0:
            message = f"Work items submitted to {platform.title()} successfully"
        else:
            message = f"Work items submitted to {platform.title()} with partial failures"
        return StandardResponse.success(data=submission_result, message=message)

    except ValueError as e:
        return StandardResponse.validation_error(detail=str(e), instance=request.path)
    except Exception:
        logger.exception("Failed to submit work items", extra={"platform": platform})
        return StandardResponse.internal_server_error(
            detail=f"Failed to submit work items to {platform}",
            instance=request.path
        )


@handle_service_errors
def _work_items_list(request: ApiRequest):
    """Get work items for a specific project."""
    project_id = request.query_params.get("project_id")
    platform = request.query_params.get("platform")  # Optional filter

    if not project_id:
        return StandardResponse.validation_error(detail="Project ID is required.", instance=request.path)

    try:
        devops_service = get_devops_service()
        work_items_data = devops_service.get_work_items_by_project(project_id)

        # Filter by platform if specified
        if platform:
            work_items_data = [item for item in work_items_data if item.get('platform') == platform]

        if not work_items_data:
            return StandardResponse.success(
                data={
                    "work_items": [],
                    "work_items_by_feature": {},
                    "summary": {},
                    "message": "No work items found for this project"
                }
            )

        # Get the most recent work items data. get_work_items_by_project
        # orders newest-first, so the most recent story is index [0] (was [-1],
        # which returned the OLDEST story — often empty).
        latest_data = work_items_data[0] if isinstance(work_items_data, list) else work_items_data
        work_items = latest_data.get('work_items', [])
        summary = latest_data.get('summary', {})

        return StandardResponse.success(data={
            "success": True,
            "work_items": work_items,
            "work_items_by_feature": devops_service.group_work_items_by_feature(work_items),
            "summary": summary,
            "process_template": latest_data.get('process_template', 'Agile'),
            "platform": latest_data.get('platform', 'azure'),
            "generated_at": latest_data.get('generated_at'),
            "message": "Work items retrieved successfully"
        })

    except Exception:
        logger.exception("Failed to retrieve work items")
        return StandardResponse.internal_server_error(
            detail="Failed to retrieve work items",
            instance=request.path
        )


@handle_service_errors
def _work_item_update(request: ApiRequest, work_item_id: str):
    """Update a work item by ID."""
    user_id = _authed_user_id(request)
    if not user_id:
        return StandardResponse.unauthorized(detail="User authentication required.", instance=request.path)

    project_id = request.data.get("project_id")
    if not project_id:
        return StandardResponse.validation_error(detail="Project ID is required.", instance=request.path)

    try:
        updated_data = dict(request.data)
        updated_data.pop("project_id", None)

        if not updated_data.get('title'):
            return StandardResponse.validation_error(detail="Title is required.", instance=request.path)

        devops_service = get_devops_service()
        updated_work_item = devops_service.update_work_item(
            work_item_id=work_item_id,
            user_id=str(user_id),
            updated_data=updated_data,
            project_id=project_id
        )

        if not updated_work_item:
            return StandardResponse.not_found(detail="Work item not found or update failed.", instance=request.path)

        return StandardResponse.success(data={
            "success": True,
            "work_item": updated_work_item,
            "message": "Work item updated successfully"
        })

    except Exception:
        logger.exception("Failed to update work item", extra={"work_item_id": work_item_id})
        return StandardResponse.internal_server_error(detail="Failed to update work item.", instance=request.path)


@handle_service_errors
def _work_item_removal(request: ApiRequest):
    """Remove work items by IDs."""
    user_id = _authed_user_id(request)
    if not user_id:
        return StandardResponse.unauthorized(detail="User authentication required.", instance=request.path)

    try:
        project_id = request.data.get("project_id")
        ids = request.data.get('ids', [])
        user_story_id = request.data.get('user_story_id')

        if not project_id:
            return StandardResponse.validation_error(detail="Project ID is required.", instance=request.path)
        if not ids:
            return StandardResponse.validation_error(detail="IDs are required for removal.", instance=request.path)

        devops_service = get_devops_service()
        removal_result = devops_service.remove_work_items(
            work_item_ids=ids,
            user_id=str(user_id),
            user_story_id=user_story_id,
            project_id=project_id
        )

        return StandardResponse.success(data={
            "success": True,
            "removed_ids": ids,
            "user_story_id": user_story_id,
            "result": removal_result,
            "message": f"Successfully removed {len(ids)} work item(s)"
        })

    except Exception:
        logger.exception("Failed to remove work items")
        return StandardResponse.internal_server_error(detail="Failed to remove work items.", instance=request.path)


@handle_service_errors
def _quality_rules_get(request: ApiRequest):
    project_id = request.query_params.get("project_id")
    if not project_id:
        return StandardResponse.validation_error(detail="Project ID is required.", instance=request.path)

    quality_gate = get_quality_gate_service()
    rules = quality_gate.get_rules_for_project(project_id)
    return StandardResponse.success(data={
        "project_id": project_id,
        "rules": rules
    }, message="Quality gate rules retrieved successfully")


@handle_service_errors
def _quality_rules_post(request: ApiRequest):
    project_id = request.data.get("project_id")
    rules = request.data.get("rules") or {}
    if not project_id:
        return StandardResponse.validation_error(detail="Project ID is required.", instance=request.path)

    user_id = _authed_user_id(request)
    quality_gate = get_quality_gate_service()
    saved = quality_gate.save_rules_for_project(project_id, rules, str(user_id) if user_id else None)
    if not saved:
        return StandardResponse.internal_server_error(detail="Failed to save quality gate rules.", instance=request.path)

    return StandardResponse.success(data={
        "project_id": project_id,
        "rules": quality_gate.get_rules_for_project(project_id)
    }, message="Quality gate rules updated successfully")


@handle_service_errors
def _quality_check(request: ApiRequest):
    project_id = request.data.get("project_id")
    work_items = request.data.get("work_items", [])
    if not project_id:
        return StandardResponse.validation_error(detail="Project ID is required.", instance=request.path)
    if not isinstance(work_items, list) or len(work_items) == 0:
        return StandardResponse.validation_error(detail="work_items list is required.", instance=request.path)

    quality_gate = get_quality_gate_service()
    rules = quality_gate.get_rules_for_project(project_id)
    report = quality_gate.evaluate_work_items(work_items, rules)
    report["allow_push_with_warnings"] = rules.get("allow_push_with_warnings", False)
    return StandardResponse.success(data=report, message="Quality gate evaluation completed")


def _v2_generate_preview(request: ApiRequest):
    """POST /api/work-items/v2/generate-preview/

    Accepts either multipart with a `file` (.csv) or a JSON body
    {"rows": [...], "company_name": "..."}. Runs the experimental V2
    pipeline and returns the full PipelineResult. Nothing is persisted.
    """
    from .v2.pipeline import run_v2_pipeline

    rows = None

    uploaded = request.FILES.get("file")
    if uploaded is not None:
        if not uploaded.name.lower().endswith(".csv"):
            return StandardResponse.validation_error(
                detail="Only .csv files are supported.",
                instance=request.path,
            )
        try:
            uploaded.seek(0)
            text_stream = io.StringIO(uploaded.read().decode("utf-8-sig"))
            rows = list(csv.DictReader(text_stream))
        except Exception:
            logger.exception("v2 preview: failed to parse uploaded CSV")
            return StandardResponse.validation_error(
                detail="Could not parse the uploaded CSV file.",
                instance=request.path,
            )
    else:
        body_rows = request.data.get("rows") if isinstance(request.data, dict) else None
        if isinstance(body_rows, list):
            rows = [r for r in body_rows if isinstance(r, dict)]

    if not rows:
        return StandardResponse.validation_error(
            detail="Provide a CSV `file` (multipart) or a JSON body with a non-empty `rows` array.",
            instance=request.path,
        )
    if len(rows) > V2_PREVIEW_MAX_ROWS:
        return StandardResponse.validation_error(
            detail=f"Too many rows ({len(rows)}); maximum is {V2_PREVIEW_MAX_ROWS}.",
            instance=request.path,
        )

    company_name = "Company"
    if isinstance(request.data, dict) and request.data.get("company_name"):
        company_name = str(request.data.get("company_name"))

    user_id = getattr(request.user, "id", None)
    project_id = None
    if isinstance(request.data, dict) and request.data.get("project_id"):
        project_id = str(request.data.get("project_id"))

    try:
        result = run_v2_pipeline(
            rows,
            company_name=company_name,
            user_id=str(user_id) if user_id is not None else None,
            project_id=project_id,
        )
    except Exception as exc:
        logger.exception("v2 preview pipeline failed")
        return StandardResponse.validation_error(
            detail=f"V2 pipeline failed: {exc}",
            instance=request.path,
        )

    return StandardResponse.success(data=result.to_dict())


# ---------------------------------------------------------------------------
# Dependencies (old permission_classes / throttle_classes)
# ---------------------------------------------------------------------------

_viewer = api_request(permissions=[IsProjectViewer])
_editor = api_request(permissions=[IsProjectEditor])
_admin = api_request(permissions=[IsProjectAdmin])
_generation = api_request(permissions=[IsProjectEditor], throttles=[WorkItemGenerationThrottle])
_authenticated = api_request()


def _run_generation(request: ApiRequest):
    # The old view was ``async_to_sync(async def post)``: the coroutine ran on
    # its own loop off the request thread. Same here: this sync handler runs in
    # the thread pool and drives the coroutine on a private loop.
    return asyncio.run(_work_item_generation(request))


# ---------------------------------------------------------------------------
# /api/work-items  (old work_items/urls.py, same order)
# ---------------------------------------------------------------------------

# Review queue endpoints (Must come BEFORE generic <work_item_id> pattern)
@router.get("/review/")
def review_queue_list(request: ApiRequest = Depends(_viewer)):
    return _review_queue_list(request)


@router.get("/review/stats/")
def review_queue_stats(request: ApiRequest = Depends(_viewer)):
    return _review_queue_stats(request)


@router.post("/review/approve/")
def review_approve(request: ApiRequest = Depends(_editor)):
    return _candidate_approve(request)


@router.post("/review/dismiss/")
def review_dismiss(request: ApiRequest = Depends(_editor)):
    return _candidate_dismiss(request)


@router.post("/review/snooze/")
def review_snooze(request: ApiRequest = Depends(_editor)):
    return _candidate_snooze(request)


@router.post("/review/merge/")
def review_merge(request: ApiRequest = Depends(_editor)):
    return _candidate_merge(request)


@router.post("/review/batch-approve/")
def review_batch_approve(request: ApiRequest = Depends(_editor)):
    return _candidate_batch_approve(request)


@router.put("/review/update/")
def review_update(request: ApiRequest = Depends(_editor)):
    return _candidate_update(request)


@router.post("/review/retry-push/")
def review_retry_push(request: ApiRequest = Depends(_editor)):
    return _candidate_retry_push(request)


# Core work items endpoints
@router.post("/generate/")
def work_items_generate(request: ApiRequest = Depends(_generation)):
    return _run_generation(request)


@router.post("/submit/")
def work_items_submit(request: ApiRequest = Depends(_admin)):
    return _work_item_submission(request)


@router.get("/")
def work_items_list(request: ApiRequest = Depends(_viewer)):
    return _work_items_list(request)


@router.put("/remove/")
def work_items_remove(request: ApiRequest = Depends(_admin)):
    return _work_item_removal(request)


@router.get("/quality-rules/")
def work_item_quality_rules_get(request: ApiRequest = Depends(_admin)):
    return _quality_rules_get(request)


@router.post("/quality-rules/")
def work_item_quality_rules_post(request: ApiRequest = Depends(_admin)):
    return _quality_rules_post(request)


@router.post("/quality-check/")
def work_item_quality_check(request: ApiRequest = Depends(_admin)):
    return _quality_check(request)


# Experimental V2 pipeline (preview-only, see work_items/v2/CONTRACT.md)
@router.post("/v2/generate-preview/")
def work_items_v2_preview(request: ApiRequest = Depends(_authenticated)):
    return _v2_generate_preview(request)


# Generic patterns MUST come last
@router.put("/{work_item_id}/update/")
def work_item_update(work_item_id: str, request: ApiRequest = Depends(_editor)):
    return _work_item_update(request, work_item_id)


# ---------------------------------------------------------------------------
# /api/insights  (work-items entries of the old apis/insights_urls.py, same order)
# ---------------------------------------------------------------------------

@insights_router.post("/user-story-creation/")
def insights_user_story_creation(request: ApiRequest = Depends(_generation)):
    return _run_generation(request)


@insights_router.post("/user-story-submission/")
def insights_user_story_submission(request: ApiRequest = Depends(_admin)):
    return _work_item_submission(request)


@insights_router.put("/user-stories/remove-work-items/")
def insights_remove_work_items(request: ApiRequest = Depends(_admin)):
    return _work_item_removal(request)


@insights_router.get("/work-items/")
def insights_work_items_list(request: ApiRequest = Depends(_viewer)):
    return _work_items_list(request)


@insights_router.put("/work-items/{work_item_id}/update/")
def insights_work_item_update(work_item_id: str, request: ApiRequest = Depends(_editor)):
    return _work_item_update(request, work_item_id)
