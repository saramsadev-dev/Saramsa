"""FastAPI routers for feedback analysis.

Ported from the Django ``feedback_analysis/views/*`` + ``urls.py`` (mounted at
``/api/feedback``) and the feedback-analysis entries of the old
``apis/insights_urls.py`` (mounted at ``/api/insights``).

The view classes are kept (minus the DRF ``APIView`` base) so the handler
bodies stay byte-for-byte faithful; each route instantiates its view and
delegates to the matching method. Routes are registered in the same order as
the old ``urlpatterns``.

Exports:
- ``router``          -> ``/api/feedback``
- ``insights_router`` -> ``/api/insights`` (feedback_analysis views only; the
  work_items views of that prefix live in ``work_items.routers``)
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from http import HTTPStatus  # noqa: F401  (kept from file_upload_views)
from typing import Any, Dict, List, Optional

from asgiref.sync import async_to_sync, sync_to_async
from celery.result import AsyncResult
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from starlette import status

from aiCore.services.completion_service import generate_completions
from apis.core.error_handlers import handle_service_errors
from apis.core.exceptions import NotFound
from apis.core.request import ApiRequest, QueryDict, api_request
from apis.core.response import StandardResponse
from apis.db import session_scope
from apis.infrastructure.storage_service import storage_service
from apis.prompts import getSentAnalysisPrompt
from authentication.models import UserAccount
from authentication.permissions import (
    BasePermission,
    IsAdmin,
    IsAdminOrUser,
    IsAuthenticated,
    IsProjectAdmin,
    IsProjectEditor,
    IsProjectViewer,
    _get_role_from_user,  # noqa: F401
    user_has_project_access,
)
from billing.quota import QuotaExceeded, check_quota, record_usage

from .file_extractors import (
    decode_text,
    extract_comments_from_docx,
    extract_comments_from_pdf,
    extract_comments_from_text,
)
from .language_check import UnsupportedLanguage, assert_english
from .models import Analysis
from .serializers.analysis_list_serializer import AnalysisListSerializer
from .services import get_task_service, get_taxonomy_service  # noqa: F401
from .services.column_classifier_service import build_enriched_comments, classify_columns
from .services.ingestion_schedule_service import get_ingestion_schedule_service
from .services.task_service import process_feedback_task

logger = logging.getLogger(__name__)

router = APIRouter()
insights_router = APIRouter()


def _form_data(request) -> Dict[str, Any]:
    """Django's ``request.POST``: form fields of a form/multipart body, else empty."""
    data = getattr(request, "data", None)
    return data if isinstance(data, QueryDict) else {}


def _get_user_account(user_id) -> UserAccount:
    """Load a UserAccount by primary key (was a Django ORM get; 404 if missing)."""
    with session_scope() as s:
        user = s.get(UserAccount, user_id)
    if user is None:
        raise NotFound("UserAccount matching query does not exist.")
    return user


def _get_single_analysis(*where) -> Optional[Analysis]:
    """First Analysis matching ``where`` (was a Django ORM get); None when no row matches."""
    with session_scope() as s:
        return s.scalars(select(Analysis).where(*where).limit(1)).first()


# ---------------------------------------------------------------------------
# analysis_views
# ---------------------------------------------------------------------------

class AnalyzeCommentsView:
    permission_classes = [IsProjectEditor]
    throttle_classes = []

    def get_throttles(self):
        # Throttling disabled for local testing
        return []

    @handle_service_errors
    def post(self, request):
        logger.info("Starting feedback analysis (background mode)")

        comments = request.data.get("comments")
        incoming_project_id = request.data.get("project_id")
        file_name = request.data.get("file_name")

        if not comments or not isinstance(comments, list):
            return StandardResponse.validation_error(
                detail="A list of comments is required.",
                errors=[{"field": "comments", "message": "This field must be a list."}],
                instance=request.path
            )
        max_comments = int(os.getenv("MAX_COMMENTS_PER_ANALYSIS", "50000"))
        if len(comments) > max_comments:
            return StandardResponse.validation_error(
                detail=f"Too many comments for one analysis (max {max_comments}).",
                errors=[{"field": "comments", "message": "Max comments per analysis exceeded."}],
                instance=request.path
            )

        try:
            assert_english(comments)
        except UnsupportedLanguage as exc:
            return StandardResponse.validation_error(
                detail=str(exc),
                errors=[{"field": "comments", "message": str(exc)}],
                instance=request.path,
            )

        # Get user info and project context
        user_id = request.user.id if hasattr(request, 'user') and request.user.is_authenticated else "anonymous"
        user_id_str = str(user_id)
        
        # Validate project ID is provided
        if not incoming_project_id:
            return StandardResponse.validation_error(
                detail="Project ID is required. Please select or create a project first.",
                errors=[{"field": "project_id", "message": "This field is required."}],
                instance=request.path
            )
        
        analysis_service = get_analysis_service()

        company_name = None
        if hasattr(request, 'user') and request.user.is_authenticated:
            try:
                user_data = analysis_service.get_user_by_id(str(request.user.id))
                if user_data:
                    company_name = user_data.get('company_name')
            except Exception:
                logger.warning("Could not look up company name; proceeding without it")

        try:
            project_id, project_doc, _ = analysis_service.ensure_project_context(
                incoming_project_id,
                user_id_str,
            )
        except ValueError as e:
            return StandardResponse.validation_error(
                detail=str(e),
                errors=[{"field": "project_id", "message": str(e)}],
                instance=request.path
            )

        project_org_id = (project_doc or {}).get("organizationId") or (project_doc or {}).get("organization_id")
        try:
            check_quota(user_id_str, "analysis", organization_id=project_org_id)
        except QuotaExceeded as exc:
            return StandardResponse.error(title="Quota exceeded", detail=str(exc), status_code=429, instance=request.path)

        # Generate idempotency key for analysis
        analysis_id = str(uuid.uuid4())

        # Track task start for TTL safeguards
        cache = get_cache_service()

        # Trigger background task (requires Redis and Celery worker)
        try:
            task = process_feedback_task.delay(comments, company_name, user_id_str, project_id, analysis_id)
        except Exception as e:
            err_msg = str(e).lower()
            # Redis/Celery broker connection refused (e.g. Redis not running on localhost:6379)
            if "6379" in err_msg or "refused" in err_msg or "redis" in err_msg or (hasattr(e, "errno") and getattr(e, "errno") == 10061):
                logger.exception("Failed to enqueue analysis: Redis/Celery broker unavailable")
                return StandardResponse.error(
                    title="Service unavailable",
                    detail=(
                        "Redis is not reachable from this machine. Analysis requires Redis and a Celery worker. "
                        "If Redis runs in WSL, the Windows backend cannot connect to it. "
                        "Install Redis for Windows: choco install redis-64 -y then run redis-server (or start the Redis service)."
                    ),
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    error_type="service-unavailable",
                )
            raise

        started_at = datetime.now().isoformat()
        cache.set(f"task_start:{task.id}", started_at, ttl=3600)
        # Track task history (max 15) per user
        try:
            tasks_key = f"tasks:{user_id_str}"
            existing = cache.get(tasks_key, default=[])
            if not isinstance(existing, list):
                existing = []
            # Remove any duplicate entries for this task
            existing = [t for t in existing if t.get("task_id") != task.id]
            existing.insert(0, {
                "task_id": task.id,
                "analysis_id": analysis_id,
                "project_id": project_id,
                "file_name": file_name,
                "started_at": started_at,
                "comment_count": len(comments),
            })
            cache.set(tasks_key, existing[:15], ttl=86400)
        except Exception:
            logger.warning("Failed to record task history (best-effort)")
        hour_key = datetime.now().strftime("%Y-%m-%d-%H")
        cache.incr(f"analyses_hour:{project_id}:{hour_key}", 1, ttl=3600)

        # Record usage for quota tracking (fails gracefully if quota system unavailable)
        try:
            record_usage(user_id_str, "analysis", organization_id=project_org_id)
        except QuotaExceeded:
            # This should never happen since check_quota already enforced the limit,
            # but if it does (race condition), log it and let the analysis proceed
            # since the Celery task is already running.
            logger.warning(
                "Quota exceeded during record_usage after task was queued "
                "(user_id=%s, org_id=%s). Task will complete but quota overage occurred.",
                user_id_str, project_org_id,
            )
        except Exception:
            # Non-quota failures (DB unavailable, etc.) shouldn't block the response
            # since the analysis task is already running.
            logger.exception("record_usage failed after successful task enqueue")

        response = StandardResponse.success(
            data={
                "task_id": task.id,
                "analysis_id": analysis_id,
                "message": "Analysis started in background.",
                "status": "processing"
            }
        )
        response.status_code = status.HTTP_202_ACCEPTED
        return response


class UpdateKeywordsView:
    permission_classes = [IsProjectEditor]

    @handle_service_errors
    @async_to_sync
    async def post(self, request):
        """
        Update keywords for features and regenerate analysis
        """
        incoming_project_id = request.data.get("project_id")
        updated_keywords = request.data.get("updated_keywords", {})
        comments = request.data.get("comments", [])
        user_id = request.user.id if hasattr(request, 'user') and request.user.is_authenticated else "anonymous"
        user_id_str = str(user_id)

        if not updated_keywords or not comments:
            return StandardResponse.validation_error(detail="Updated keywords and comments are required.", instance=request.path)

        analysis_service = get_analysis_service()

        # ensure_project_context hits the Django ORM; @async_to_sync above puts us
        # inside a running event loop, so it must be wrapped (mirrors file_upload_views).
        project_id, project_doc, is_draft = await sync_to_async(
            analysis_service.ensure_project_context, thread_sensitive=True
        )(incoming_project_id, user_id_str)
        project_context = {
            'project_id': project_id,
            'project_status': project_doc.get("status", "draft" if is_draft else "active"),
            'config_state': project_doc.get("config_state", "unconfigured" if is_draft else "complete"),
            'is_draft': is_draft,
        }
        project_org_id = (project_doc or {}).get("organizationId") or (project_doc or {}).get("organization_id")

        try:
            await sync_to_async(check_quota, thread_sensitive=True)(
                user_id_str, "analysis", organization_id=project_org_id
            )
        except QuotaExceeded as exc:
            return StandardResponse.error(
                title="Quota exceeded",
                detail=str(exc),
                status_code=429,
                instance=request.path,
            )

        # Get company name from user profile for company-specific prompts
        company_name = None
        if hasattr(request, 'user') and request.user.is_authenticated:
            try:
                user_data = await sync_to_async(analysis_service.get_user_by_id, thread_sensitive=True)(str(request.user.id))
                if user_data:
                    company_name = user_data.get('company_name')
            except Exception:
                logger.warning("Could not look up company name; proceeding without it")

        # Add keyword context to the feedback data
        keyword_context = "UPDATED KEYWORDS:\n"
        for feature_name, keywords in updated_keywords.items():
            keyword_context += f"{feature_name}: {', '.join(keywords)}\n"
        
        # Build feedback data with keyword context
        feedback_data = f"{keyword_context}\n\nFEEDBACK DATA:\n" + "\n".join([str(c) for c in comments])
        
        # Create prompt using structured system. getSentAnalysisPrompt resolves
        # project prompt overrides via the ORM, so it must run on a sync thread
        # here — otherwise it raises in the async context and silently falls back
        # to the default (ignoring the override).
        prompt = await sync_to_async(getSentAnalysisPrompt, thread_sensitive=True)(
            company_name=company_name, feedback_data=feedback_data, project_id=project_id,
        )
        
        result, _usage = await generate_completions(
            prompt,
            user_id=user_id_str,
            project_id=project_id,
            task_type="keyword_update",
            organization_id=project_org_id,
        )

        try:
            await sync_to_async(record_usage, thread_sensitive=True)(
                user_id_str, "analysis", organization_id=project_org_id
            )
        except Exception:
            logger.exception("record_usage failed after successful keyword update")

        # Parse and normalize the result (same as AnalyzeCommentsView)
        try:
            parsed = json.loads(result) if isinstance(result, str) else (result or {})
        except Exception:
            parsed = {}

        sentiments = parsed.get('sentimentsummary') or parsed.get('sentiment_summary') or {}
        counts = parsed.get('counts') or {}
        features_input = parsed.get('features') or parsed.get('feature_asba') or parsed.get('featureasba') or []
        pos_keys = parsed.get('positive_keywords') or parsed.get('positivekeywords') or []
        neg_keys = parsed.get('negative_keywords') or parsed.get('negativekeywords') or []

        def to_num(v):
            try:
                return float(v)
            except Exception:
                try:
                    return int(v)
                except Exception:
                    return 0

        features_norm = []
        for f in features_input:
            if not isinstance(f, dict):
                continue
            name = f.get('feature') or f.get('name')
            if not name:
                continue
            sent = f.get('sentiment') or {}
            features_norm.append({
                'name': name,
                'description': f.get('description') or '',
                'sentiment': {
                    'positive': to_num(sent.get('positive')),
                    'negative': to_num(sent.get('negative')),
                    'neutral': to_num(sent.get('neutral')),
                },
                'keywords': f.get('keywords') or [],
                'comment_count': to_num(f.get('comment_count') or f.get('commentcount') or 0)
            })

        normalized = {
            'overall': {
                'positive': to_num(sentiments.get('positive')),
                'negative': to_num(sentiments.get('negative')),
                'neutral': to_num(sentiments.get('neutral')),
            },
            'counts': {
                'total': to_num(counts.get('total')),
                'positive': to_num(counts.get('positive')),
                'negative': to_num(counts.get('negative')),
                'neutral': to_num(counts.get('neutral')),
                'failed': to_num(counts.get('failed')),
            },
            'features': features_norm,
            'positive_keywords': pos_keys,
            'negative_keywords': neg_keys,
        }

        # Resolve taxonomy for versioned linkage. These hit the ORM, so they
        # must be wrapped (we're inside @async_to_sync).
        taxonomy_service = get_taxonomy_service()
        taxonomy = await sync_to_async(taxonomy_service.get_active_taxonomy, thread_sensitive=True)(project_id, comments=None)
        if not taxonomy and updated_keywords:
            taxonomy = await sync_to_async(taxonomy_service.create_initial_taxonomy, thread_sensitive=True)(
                project_id,
                list(updated_keywords.keys()),
                source="user"
            )

        # Save updated analysis to service layer
        try:
            analysis_id = str(uuid.uuid4())
            analysis_data = {
                'id': f'analysis_{analysis_id}',
                'projectId': project_id,
                'userId': user_id_str,
                'taxonomy_id': taxonomy.get('taxonomy_id') if taxonomy else None,
                'taxonomy_version': taxonomy.get('version') if taxonomy else None,
                'createdAt': datetime.now().isoformat(),
                'analysisType': 'commentSentiment',
                'rawLlm': result,
                'analysisData': {
                    'overall': normalized['overall'],
                    'counts': normalized['counts'],
                    'features': normalized['features'],
                    'positive_keywords': normalized['positive_keywords'],
                    'negative_keywords': normalized['negative_keywords']
                }
            }
            
            saved_analysis = await sync_to_async(analysis_service.save_analysis_data, thread_sensitive=True)(analysis_data)
            if saved_analysis:
                await sync_to_async(analysis_service.update_project_last_analysis, thread_sensitive=True)(project_id, saved_analysis['id'])
        except Exception:
            logger.exception("Failed to save updated analysis")

        # Format response in the new structure only
        formatted = {
            'success': True,
            'id': f'analysis_{str(uuid.uuid4())}',
            'projectId': project_id if project_id else 'unknown',
            'userId': user_id_str,
            'createdAt': datetime.now().isoformat(),
            'analysisType': 'commentSentiment',
            'rawLlm': result,
            'analysisData': {
                'overall': normalized['overall'],
                'counts': normalized['counts'],
                'features': normalized['features'],
                'positive_keywords': normalized['positive_keywords'],
                'negative_keywords': normalized['negative_keywords']
            },
            'context': project_context
        }
        
        return StandardResponse.success(data=formatted, message="Operation completed successfully")


class GetUserCommentsView:
    """Get user comments for regeneration"""
    permission_classes = [IsAdminOrUser]

    # Permissions are chosen per request by _UserCommentsPermission (was get_permissions).

    @handle_service_errors
    def get(self, request):
        """
        Get user comments for a specific project - Updated to get from analysis data
        """
        analysis_service = get_analysis_service()
        
        project_id = request.query_params.get('project_id')
        is_personal_param = request.query_params.get('is_personal')
        explicit_personal = str(is_personal_param).lower() in ('true', '1', 'yes')
        
        # Get user ID from request
        user_id = request.user.id if hasattr(request, 'user') and request.user.is_authenticated else None
        if not user_id:
            return StandardResponse.unauthorized(detail="User authentication required.", instance=request.path)
        user_id_str = str(user_id)
        
        # Try to get comments from analysis data first
        if project_id and not explicit_personal:
            logger.debug("Starting analysis data lookup for comments retrieval")

            # Check if there's a recent analysis ID in the request or session
            recent_analysis_id = request.query_params.get('analysis_id')

            try:
                # If we have a specific analysis ID, try to get that first
                if recent_analysis_id:
                    logger.debug("Looking up specific analysis by id")
                    try:
                        specific_analysis = analysis_service.get_analysis_by_id(recent_analysis_id, user_id_str)
                        if specific_analysis:
                            analysis_data = specific_analysis
                            logger.debug("Found specific analysis by id")
                        else:
                            logger.debug("Specific analysis id not found; falling back to latest")
                            analysis_data = analysis_service.get_latest_analysis_by_project(project_id, user_id_str)
                    except Exception:
                        logger.exception("Failed to get specific analysis; falling back to latest")
                        analysis_data = analysis_service.get_latest_analysis_by_project(project_id, user_id_str)
                else:
                    # Get latest analysis for the project
                    analysis_data = analysis_service.get_latest_analysis_by_project(project_id, user_id_str)

                if analysis_data:
                    # Extract comments from analysis data with comprehensive search
                    comments = []
                    source_field = None
                    
                    # Check all possible locations for comments
                    comment_sources = [
                        ('original_comments', analysis_data.get('original_comments')),
                        ('feedback', analysis_data.get('feedback')),
                        ('analysisData.original_comments', analysis_data.get('analysisData', {}).get('original_comments')),
                        ('analysisData.feedback', analysis_data.get('analysisData', {}).get('feedback')),
                        ('result.original_comments', analysis_data.get('result', {}).get('original_comments')),
                        ('result.feedback', analysis_data.get('result', {}).get('feedback'))
                    ]
                    
                    for field_name, field_value in comment_sources:
                        if field_value and isinstance(field_value, list) and len(field_value) > 0:
                            # Filter out empty strings and clean the data
                            cleaned_comments = [str(comment).strip().strip('"') for comment in field_value if comment and str(comment).strip() and str(comment).strip() != '""']
                            if cleaned_comments:
                                comments = cleaned_comments
                                source_field = field_name
                                logger.debug(
                                    "Found valid comments in analysis field",
                                    extra={"comment_count": len(comments), "source_field": field_name},
                                )
                                break
                    
                    if comments:
                        return StandardResponse.success(data={
                            "success": True,
                            "comments": comments,
                            "comments_count": len(comments),
                            "file_name": analysis_data.get('file_name'),
                            "upload_date": analysis_data.get('createdAt') or analysis_data.get('analysis_date'),
                            "is_personal": False,
                            "project_id": project_id,
                            "source": "analysis_data",
                            "source_field": source_field,
                            "analysis_id": analysis_data.get('id')
                        }, message="Comments retrieved from analysis data")
                    else:
                        logger.warning("Analysis data found but no valid comments in any expected field")

                        # Return empty result with helpful message
                        return StandardResponse.success(data={
                            "success": True,
                            "comments": [],
                            "comments_count": 0,
                            "file_name": analysis_data.get('file_name'),
                            "upload_date": analysis_data.get('createdAt') or analysis_data.get('analysis_date'),
                            "is_personal": False,
                            "project_id": project_id,
                            "source": "analysis_data",
                            "message": "Analysis found but no comments available. Please upload a feedback file first.",
                            "error_type": "no_comments_in_analysis",
                            "analysis_id": analysis_data.get('id')
                        }, message="Analysis found but no comments available")
                else:
                    logger.debug("No analysis data found")
                    # Return helpful message when no analysis is found
                    return StandardResponse.success(data={
                        "success": True,
                        "comments": [],
                        "comments_count": 0,
                        "file_name": None,
                        "upload_date": None,
                        "is_personal": False,
                        "project_id": project_id,
                        "source": "analysis_data",
                        "message": "No analysis found for this project. Please upload a feedback file or run an analysis first.",
                        "error_type": "no_analysis_found"
                    }, message="No analysis found for this project")
            except Exception:
                logger.exception("Failed to get comments from analysis data")
        
        # Fallback to original logic for user data
        if not project_id or explicit_personal:
            # Fall back to personal data when project not supplied
            personal_data = analysis_service.get_latest_personal_user_data(user_id_str)
            if not personal_data:
                return StandardResponse.success(data={
                    "success": True,
                    "comments": [],
                    "comments_count": 0,
                    "file_name": None,
                    "upload_date": None,
                    "message": "No comments found. Please upload a feedback file or run an analysis first.",
                    "is_personal": True,
                    "error_type": "no_data_available"
                }, message="No comments available - please upload data first")

            return StandardResponse.success(data={
                "success": True,
                "comments": personal_data.get('feedback', []),
                "comments_count": len(personal_data.get('feedback', [])),
                "file_name": personal_data.get('file_name'),
                "upload_date": personal_data.get('uploaded_date'),
                "is_personal": True,
                "project_id": personal_data.get('project_id'),
                "source": "personal_data"
            }, message="Operation completed successfully")

        # Project-specific user data path (original logic)
        user_data = analysis_service.get_user_data_by_project(user_id_str, project_id)
        
        if not user_data:
            return StandardResponse.success(data={
                "success": True,
                "comments": [],
                "comments_count": 0,
                "file_name": None,
                "upload_date": None,
                "message": "No comments found for this project. Please upload a feedback file or run an analysis first.",
                "is_personal": False,
                "project_id": project_id,
                "source": "user_data",
                "error_type": "no_project_data"
            }, message="No comments available for this project - please upload data first")
        
        return StandardResponse.success(data={
            "success": True,
            "comments": user_data.get('feedback', []),
            "comments_count": len(user_data.get('feedback', [])),
            "file_name": user_data.get('file_name'),
            "upload_date": user_data.get('uploaded_date'),
            "is_personal": bool(user_data.get('is_personal')),
            "project_id": project_id,
            "source": "user_data"
        }, message="Operation completed successfully")


class AnalysisByIdView:
    """Get analysis by ID (ensures user ownership)"""
    permission_classes = [IsAdminOrUser]

    @handle_service_errors
    def get(self, request, analysis_id: str):
        analysis_service = get_analysis_service()
        user_id = request.user.id if hasattr(request, 'user') and request.user.is_authenticated else None
        if not user_id:
            return StandardResponse.unauthorized(
                detail="Authentication required",
                instance=request.path
            )

        analysis = analysis_service.get_analysis_by_id(analysis_id, str(user_id))
        if not analysis:
            return StandardResponse.not_found(
                detail="Analysis not found",
                instance=request.path
            )

        include_comments_param = request.query_params.get("include_comments")
        include_comments = str(include_comments_param).lower() in ("true", "1", "yes")
        if not include_comments:
            # Avoid sending full comment lists by default
            analysis = dict(analysis)
            analysis.pop("original_comments", None)
            analysis.pop("feedback", None)

        project_id = analysis.get('projectId')
        if project_id and not user_has_project_access(request.user, project_id):
            return StandardResponse.forbidden(
                detail="You do not have permission to access this project.",
                instance=request.path
            )

        # Enrich with user stories and comments (mirrors latest-analysis response)
        from work_items.services import get_devops_service
        devops_service = get_devops_service()
        project_id = analysis.get('projectId')

        response_data = {
            'exists': True,
            'analysis': analysis
        }

        if project_id:
            # CRITICAL FIX: Get work items for THIS specific analysis, not the latest for the project
            analysis_user_stories = devops_service.get_work_items_by_analysis_id(analysis_id)

            # Fallback to project-level if no analysis-specific work items found
            if not analysis_user_stories:
                analysis_user_stories = devops_service.get_work_items_by_project(project_id)

            if analysis_user_stories:
                specific_stories = analysis_user_stories[0] if isinstance(analysis_user_stories, list) else analysis_user_stories
                work_items_with_submission_status = self._enrich_work_items_with_submission_status(
                    specific_stories.get('work_items', []),
                    user_id,
                    project_id
                )
                response_data['analysis']['userStories'] = {
                    'work_items': work_items_with_submission_status,
                    'work_items_by_feature': self._group_work_items_by_feature(work_items_with_submission_status),
                    'summary': specific_stories.get('summary', {}),
                    'process_template': specific_stories.get('process_template', 'Agile'),
                    'generated_at': specific_stories.get('generated_at'),
                    'comments_count': specific_stories.get('comments_count', 0),
                    'analysis_id': analysis_id  # Link work items back to this analysis
                }
            else:
                response_data['analysis']['userStories'] = None

            try:
                user_data = analysis_service.get_user_data_by_project(str(user_id), project_id)
                if user_data:
                    response_data['analysis']['comments'] = {
                        'comments': user_data.get('feedback', []),
                        'comments_count': len(user_data.get('feedback', [])),
                        'file_name': user_data.get('file_name'),
                        'upload_date': user_data.get('uploaded_date')
                    }
                else:
                    response_data['analysis']['comments'] = None
            except Exception:
                logger.exception("Failed to fetch comments for analysis")
                response_data['analysis']['comments'] = None

        return StandardResponse.success(
            data=response_data,
            message="Analysis retrieved successfully"
        )

    @handle_service_errors
    def delete(self, request, analysis_id: str):
        analysis_service = get_analysis_service()
        user_id = request.user.id if hasattr(request, 'user') and request.user.is_authenticated else None
        if not user_id:
            return StandardResponse.unauthorized(
                detail="Authentication required",
                instance=request.path
            )

        deleted = analysis_service.delete_analysis(analysis_id, str(user_id))
        if not deleted:
            return StandardResponse.not_found(
                detail="Analysis not found or you do not have permission to delete it.",
                instance=request.path
            )

        return StandardResponse.success(
            data={"id": analysis_id, "deleted": True},
            message="Analysis deleted successfully"
        )

    def _group_work_items_by_feature(self, work_items: list) -> dict:
        """Groups work items by their 'feature_area' or 'featurearea' attribute."""
        grouped_items = {}
        for item in work_items:
            feature_area = item.get('feature_area') or item.get('featurearea') or 'General'
            if feature_area not in grouped_items:
                grouped_items[feature_area] = []
            grouped_items[feature_area].append(item)
        return grouped_items

    def _enrich_work_items_with_submission_status(self, work_items: list, user_id: str, project_id: str) -> list:
        """Return work items as-is since they should already have submission status."""
        if not work_items:
            return work_items
        for item in work_items:
            if item.get('submitted'):
                logger.debug(
                    "Work item already submitted",
                    extra={"work_item_id": item.get('id'), "submitted_to": item.get('submitted_to')},
                )
        return work_items


class AnalysisRenameView:
    """Rename an analysis run and persist the name in storage."""
    permission_classes = [IsAdminOrUser]

    @handle_service_errors
    def post(self, request, analysis_id: str):
        user_id = getattr(request.user, "id", None) or getattr(request.user, "user_id", None)
        if not user_id:
            return StandardResponse.unauthorized(
                detail="Authentication required",
                instance=request.path
            )

        raw_name = request.data.get("name", "")
        if raw_name is not None and not isinstance(raw_name, str):
            return StandardResponse.validation_error(
                detail="Name must be a string.",
                errors=[{"field": "name", "message": "This field must be a string."}],
                instance=request.path
            )

        name = (raw_name or "").strip()
        if name and len(name) > 120:
            return StandardResponse.validation_error(
                detail="Name is too long (max 120 characters).",
                errors=[{"field": "name", "message": "Max length is 120 characters."}],
                instance=request.path
            )

        analysis_service = get_analysis_service()
        analysis = analysis_service.get_analysis_by_id(analysis_id, str(user_id))
        if not analysis:
            analysis = analysis_service.get_analysis_by_id_any(analysis_id)
            if not analysis:
                return StandardResponse.not_found(
                    detail="Analysis not found",
                    instance=request.path
                )

        project_id = analysis.get("projectId")
        analysis_owner_id = analysis.get("userId")
        if str(analysis_owner_id) != str(user_id):
            if project_id and not user_has_project_access(request.user, project_id):
                return StandardResponse.forbidden(
                    detail="You do not have permission to update this analysis.",
                    instance=request.path
                )

        updated = analysis_service.update_analysis_name_for_doc(analysis, str(user_id), name or None)
        if not updated:
            return StandardResponse.internal_server_error(
                detail="Failed to update analysis name.",
                instance=request.path
            )

        return StandardResponse.success(
            data={
                "id": updated.get("id") or analysis.get("id"),
                "name": updated.get("name"),
                "updatedAt": updated.get("updatedAt"),
            },
            message="Analysis name updated successfully"
        )


# ---------------------------------------------------------------------------
# task_status_views
# ---------------------------------------------------------------------------

class TaskStatusView:
    """View to check the status of a Celery task (JSON or SSE)."""
    permission_classes = [IsAdminOrUser]

    def _build_status(self, task_id):
        res = AsyncResult(task_id)
        cache = get_cache_service()
        max_runtime = int(os.getenv("ANALYSIS_TASK_MAX_RUNTIME_SECONDS", "1800"))
        started_at = cache.get(f"task_start:{task_id}")

        # Check if task was manually cancelled
        cancelled = cache.get(f"task_cancelled:{task_id}") if cache else None
        if cancelled:
            return {
                "task_id": task_id,
                "status": "CANCELLED",
                "ready": True,
            }, True

        # When Celery reports PENDING/STARTED it may simply have evicted the
        # result of a task that actually finished, which would otherwise read
        # "RUNNING" forever (the stuck-banner bug). Trust the durable Neon
        # status if it recorded a terminal outcome.
        if res.status in ("PENDING", "STARTED"):
            durable = self._durable_status(task_id)
            if durable is not None:
                return durable, True

        pipeline_health = cache.get(f"pipeline_health:{task_id}") if cache else None
        elapsed = None
        if started_at:
            try:
                started_dt = datetime.fromisoformat(started_at)
                if started_dt.tzinfo is None:
                    started_dt = started_dt.replace(tzinfo=timezone.utc)
                elapsed = (datetime.now(timezone.utc) - started_dt).total_seconds()
            except Exception:
                elapsed = None
        if res.status in ("PENDING", "STARTED") and elapsed is not None and elapsed > max_runtime:
            return {
                "task_id": task_id,
                "status": "FAILED",
                "ready": False,
                "pipeline_health": {
                    "status": "FAILED",
                    "errors": {"timeout": f"Exceeded max runtime {max_runtime}s"},
                    "started_at": started_at,
                },
            }, True
        response_data = {
            "task_id": task_id,
            "status": res.status,
            "ready": res.ready(),
        }
        if res.ready():
            if res.successful():
                result = res.result or {}
                response_data["result"] = result
                if result.get("pipeline_health"):
                    pipeline_health = result.get("pipeline_health")
                pipeline_status = result.get("pipeline_health", {}).get("status", "COMPLETE")
                if pipeline_status == "DEGRADED":
                    response_data["status"] = "PARTIAL"
                elif pipeline_status in ("COMPLETE", "SUCCESS"):
                    response_data["status"] = "SUCCESS"
                else:
                    response_data["status"] = pipeline_status
            else:
                response_data["error"] = str(res.result)
                response_data["status"] = "FAILED"
        else:
            response_data["status"] = "RUNNING"
        if pipeline_health:
            response_data["pipeline_health"] = pipeline_health
        terminal = response_data.get("ready", False) or response_data["status"] in ("SUCCESS", "PARTIAL", "FAILED")
        return response_data, terminal

    def _durable_status(self, task_id):
        """Map a durable Neon terminal status to the endpoint vocabulary, or None
        if there is no row yet or it is still in progress (let RUNNING stand)."""
        try:
            from feedback_analysis.services.analysis_service import get_analysis_service
            row = get_analysis_service().get_status_by_task_id(task_id)
        except Exception:
            return None
        if not row:
            return None
        status = (row.get("status") or "").lower()
        if status in ("completed", "successful"):
            return {"task_id": task_id, "status": "SUCCESS", "ready": True}
        if status == "partially_completed":
            return {"task_id": task_id, "status": "PARTIAL", "ready": True}
        if status == "failed":
            return {
                "task_id": task_id,
                "status": "FAILED",
                "ready": True,
                "error": row.get("error") or "Analysis failed",
            }
        return None

    def _user_owns_task(self, request, task_id):
        user_id = getattr(request.user, "id", None)
        if not user_id:
            return False
        cache = get_cache_service()
        tasks = cache.get(f"tasks:{user_id}", default=[])
        if not isinstance(tasks, list):
            return False
        return any(t.get("task_id") == task_id for t in tasks)

    def get(self, request, task_id):
        if not self._user_owns_task(request, task_id):
            return StandardResponse.error(
                title="Forbidden",
                detail="You do not have access to this task.",
                status_code=403,
                error_type="forbidden",
                instance=request.path,
            )
        accept = request.META.get("HTTP_ACCEPT", "")
        if "text/event-stream" in accept:
            return self._stream_sse(task_id)
        data, _ = self._build_status(task_id)
        return StandardResponse.success(data=data)

    def _stream_sse(self, task_id):
        # SSE events are intentionally NOT wrapped in StandardResponse — each
        # `data:` line is the raw status dict (same shape as _build_status
        # returns). The frontend EventSource handler expects this; the
        # non-streaming GET path is the one that wraps in StandardResponse.
        import json as _json
        import time

        def event_stream():
            poll_interval = 2
            max_polls = 450
            for _ in range(max_polls):
                data, terminal = self._build_status(task_id)
                yield f"data: {_json.dumps(data)}\n\n"
                if terminal:
                    return
                time.sleep(poll_interval)
            yield f"data: {_json.dumps({'task_id': task_id, 'status': 'TIMEOUT', 'ready': False})}\n\n"

        response = StreamingResponse(event_stream(), media_type="text/event-stream")
        response.headers["Cache-Control"] = "no-cache"
        response.headers["X-Accel-Buffering"] = "no"
        return response


class TaskListView:
    """List recent Celery tasks for the current user (max 15)."""
    permission_classes = [IsAdminOrUser]

    def get(self, request):
        user_id = request.user.id if hasattr(request, 'user') and request.user.is_authenticated else None
        if not user_id:
            return StandardResponse.unauthorized(detail="User authentication required.", instance=request.path)

        user_id_str = str(user_id)
        cache = get_cache_service()
        tasks_key = f"tasks:{user_id_str}"
        tasks = cache.get(tasks_key, default=[])
        if not isinstance(tasks, list):
            tasks = []

        def map_status(raw: str, health=None) -> str:
            if health:
                health_status = str(health.get("status") or "").upper()
                if health_status in ("DEGRADED", "PARTIAL"):
                    return "PARTIAL"
                if health_status in ("FAILED", "FAILURE"):
                    return "FAILED"
            if raw == "CANCELLED":
                return "CANCELLED"
            if raw in ("PENDING", "STARTED"):
                return "RUNNING"
            if raw == "SUCCESS":
                return "SUCCESS"
            if raw == "FAILURE":
                return "FAILED"
            return "UNKNOWN"

        # Stale-task threshold: tasks that look RUNNING (PENDING/STARTED at the
        # broker level) but have no pipeline_health recorded AND were started
        # more than this many seconds ago are treated as dead. Happens when a
        # celery worker registers `started_at` in the user's task cache and
        # dies before producing the first pipeline_health entry (e.g. broker
        # disconnect, container restart, OOM kill). Without this, the entries
        # show as RUNNING forever, the UI banner / placeholder selectedAnalysisId
        # never clear, and the user has to clear browser state to recover.
        stale_threshold_seconds = int(os.getenv("STALE_TASK_THRESHOLD_SECONDS", "1800"))
        now_utc = datetime.now(timezone.utc)

        def _is_stale(raw_status: str, started_at_str: Optional[str], health: Optional[dict]) -> bool:
            if raw_status not in ("PENDING", "STARTED"):
                return False
            if health:
                return False
            if not started_at_str:
                # No started_at and no health — treat as stale; this entry has
                # no signal at all that work is ongoing.
                return True
            try:
                started_dt = datetime.fromisoformat(str(started_at_str))
                if started_dt.tzinfo is None:
                    started_dt = started_dt.replace(tzinfo=timezone.utc)
                age_seconds = (now_utc - started_dt).total_seconds()
                return age_seconds > stale_threshold_seconds
            except Exception:
                # Unparseable timestamp — treat as stale rather than perpetual RUNNING.
                return True

        enriched = []
        stale_task_ids: list[str] = []
        for item in tasks[:15]:
            task_id = item.get("task_id")
            if not task_id:
                continue
            res = AsyncResult(task_id)
            cancelled = cache.get(f"task_cancelled:{task_id}") if cache else None
            if cancelled:
                enriched.append({
                    "task_id": task_id,
                    "analysis_id": item.get("analysis_id"),
                    "project_id": item.get("project_id"),
                    "file_name": item.get("file_name"),
                    "started_at": item.get("started_at"),
                    "status": "CANCELLED",
                    "ready": True,
                    "comment_count": item.get("comment_count"),
                    "duration_seconds": None,
                    "pipeline_health": None,
                })
                continue
            pipeline_health = cache.get(f"pipeline_health:{task_id}") if cache else None
            duration_seconds = None
            if pipeline_health:
                try:
                    started = pipeline_health.get("started_at")
                    updated = pipeline_health.get("updated_at")
                    if started and updated:
                        started_dt = datetime.fromisoformat(str(started))
                        updated_dt = datetime.fromisoformat(str(updated))
                        duration_seconds = (updated_dt - started_dt).total_seconds()
                except Exception:
                    duration_seconds = None

            raw_status = res.status
            if _is_stale(raw_status, item.get("started_at"), pipeline_health):
                # Materialize as FAILED so the UI can move on. Also collect for
                # the post-loop cache cleanup so subsequent polls don't redo
                # the same calculation forever.
                stale_task_ids.append(task_id)
                synthetic_health = {
                    "task_id": task_id,
                    "analysis_id": item.get("analysis_id"),
                    "status": "FAILED",
                    "errors": {"stale": f"No pipeline progress in {stale_threshold_seconds}s; worker likely died"},
                    "started_at": item.get("started_at"),
                    "updated_at": now_utc.isoformat(),
                }
                enriched.append({
                    "task_id": task_id,
                    "analysis_id": item.get("analysis_id"),
                    "project_id": item.get("project_id"),
                    "file_name": item.get("file_name"),
                    "started_at": item.get("started_at"),
                    "status": "FAILED",
                    "ready": True,
                    "comment_count": item.get("comment_count"),
                    "duration_seconds": None,
                    "pipeline_health": synthetic_health,
                    "stale": True,
                })
                continue

            enriched.append({
                "task_id": task_id,
                "analysis_id": item.get("analysis_id"),
                "project_id": item.get("project_id"),
                "file_name": item.get("file_name"),
                "started_at": item.get("started_at"),
                "status": map_status(raw_status, pipeline_health),
                "ready": res.ready(),
                "comment_count": item.get("comment_count"),
                "duration_seconds": duration_seconds,
                "pipeline_health": pipeline_health,
            })

        # Best-effort: drop stale task IDs from the user's cached task list so
        # future polls don't keep re-evaluating dead entries. The list is small
        # (max 15) and TTL is 24h, but this keeps the response fast and
        # prevents endless zombie reports. Cache failure is non-fatal.
        if stale_task_ids and cache:
            try:
                cleaned = [t for t in tasks if t.get("task_id") not in stale_task_ids]
                cache.set(tasks_key, cleaned[:15], ttl=86400)
                # Also mark each stale task's analysis as failed so the
                # task-status SSE endpoint sees them as terminal next time.
                stale_analysis_ids = {
                    t.get("task_id"): t.get("analysis_id")
                    for t in tasks
                    if t.get("task_id") in stale_task_ids
                }
                for tid, aid in stale_analysis_ids.items():
                    if aid:
                        cache.set(f"analysis_failed:{aid}", True, ttl=86400)
                logger.info(
                    "Marked stale tasks as failed",
                    extra={"stale_task_count": len(stale_task_ids)},
                )
            except Exception:
                logger.exception("Failed to clean stale tasks from cache")

        return StandardResponse.success(data={"tasks": enriched})


class TaskCancelView:
    """Revoke a running Celery task and mark it as cancelled in cache."""
    permission_classes = [IsAdminOrUser]

    def post(self, request, task_id):
        """Cancel a running Celery task owned by the requesting user."""
        user_id = getattr(request.user, "id", None)
        if not user_id:
            return StandardResponse.unauthorized(
                detail="User authentication required.",
                instance=request.path,
            )

        cache = get_cache_service()
        tasks_key = f"tasks:{user_id}"
        tasks = cache.get(tasks_key, default=[])
        if not isinstance(tasks, list):
            tasks = []

        # Verify user owns this task
        owned = any(t.get("task_id") == task_id for t in tasks)
        if not owned:
            return StandardResponse.error(
                title="Forbidden",
                detail="You do not have access to this task.",
                status_code=403,
                error_type="forbidden",
                instance=request.path,
            )

        # Revoke the Celery task
        try:
            from apis.infrastructure.celery import app as celery_app
            celery_app.control.revoke(task_id, terminate=True, signal="SIGTERM")
        except Exception:
            logger.exception("Failed to revoke Celery task")

        # Mark as cancelled in cache task list
        updated = []
        for t in tasks:
            if t.get("task_id") == task_id:
                t = dict(t)
                t["status"] = "CANCELLED"
                t["cancelled_at"] = datetime.now().isoformat()
            updated.append(t)
        cache.set(tasks_key, updated, ttl=86400)

        # Also store a cancel marker so task-status polling returns CANCELLED
        cache.set(f"task_cancelled:{task_id}", True, ttl=86400)

        # Persist a cancelled stub to the DB so history survives cache expiry
        task_meta = next((t for t in tasks if t.get("task_id") == task_id), {})
        analysis_id = task_meta.get("analysis_id")
        project_id = task_meta.get("project_id")
        if analysis_id and project_id:
            try:
                from apis.infrastructure.storage_service import storage_service
                storage_service.save_analysis_data({
                    "id": analysis_id,
                    "projectId": project_id,
                    "userId": str(user_id),
                    "type": "analysis",
                    "status": "cancelled",
                    "file_name": task_meta.get("file_name"),
                    "comment_count": task_meta.get("comment_count"),
                    "started_at": task_meta.get("started_at"),
                    "cancelled_at": datetime.now().isoformat(),
                    "result": {},
                })
            except Exception:
                logger.exception("Failed to persist cancelled analysis to database")

        return StandardResponse.success(data={"task_id": task_id, "status": "CANCELLED"})


class RetriggerAnalysisView:
    """Re-run a failed or partially-completed analysis from its durable record.

    The lightweight retrigger over the stored failure record (no separate
    dead-letter queue): re-processes the analysis's original comments in place,
    overwriting the same analysis. force_regenerate bypasses the idempotency
    guard so a partial/failed run is actually reprocessed.
    """
    permission_classes = [IsAdminOrUser]

    @handle_service_errors
    def post(self, request, analysis_id):
        from feedback_analysis.services.analysis_service import get_analysis_service
        from feedback_analysis.services.task_service import process_feedback_task
        from feedback_analysis.models import Analysis
        from billing.quota import check_quota, record_usage, QuotaExceeded

        user_id_str = str(getattr(request.user, "id", "") or "")
        analysis_service = get_analysis_service()
        # Scoped by user_id -> a user can only retrigger their own analysis.
        doc = analysis_service.get_analysis_by_id(analysis_id, user_id_str)
        if not doc:
            return StandardResponse.not_found(detail="Analysis not found", instance=request.path)

        comments = doc.get("original_comments") or doc.get("feedback") or doc.get("comments") or []
        if not comments:
            return StandardResponse.error(
                title="Cannot retrigger",
                detail="This analysis has no stored comments to re-run.",
                status_code=422,
                error_type="retrigger-no-comments",
                instance=request.path,
            )

        project_id = doc.get("projectId") or doc.get("project_id")
        company_name = doc.get("company_name")
        dimensions = doc.get("dimensions") or []
        project_org_id = doc.get("organizationId") or doc.get("organization_id")
        # The task builds the row id as insight_{analysis_id}; use the bare id the
        # run originally used (stored in the payload), falling back to the URL value.
        bare_analysis_id = doc.get("analysis_id") or analysis_id

        # A retrigger re-runs the full (paid) LLM pipeline, so it is quota-gated and
        # metered exactly like any other analysis — consistent with the other
        # enqueue paths and prevents an over-quota user from bypassing limits here.
        try:
            check_quota(user_id_str, "analysis", organization_id=project_org_id)
        except QuotaExceeded as exc:
            return StandardResponse.error(title="Quota exceeded", detail=str(exc), status_code=429, instance=request.path)

        try:
            task = process_feedback_task.delay(
                comments, company_name, user_id_str, project_id, bare_analysis_id,
                None, dimensions, True,  # suggested_aspects, dimensions, force_regenerate
            )
        except Exception:
            logger.exception("Failed to enqueue retrigger for analysis")
            return StandardResponse.error(
                title="Service unavailable",
                detail="Could not queue the re-run — the task broker is unreachable.",
                status_code=503,
                error_type="service-unavailable",
                instance=request.path,
            )

        cache = get_cache_service()
        started_at = datetime.now().isoformat()
        if cache:
            cache.set(f"task_start:{task.id}", started_at, ttl=3600)
            # Register in the per-user task list so the owner can poll status
            # (TaskStatusView gates on this list). Mirrors the other enqueue paths.
            try:
                tasks_key = f"tasks:{user_id_str}"
                existing = cache.get(tasks_key, default=[])
                if not isinstance(existing, list):
                    existing = []
                existing = [t for t in existing if t.get("task_id") != task.id]
                existing.insert(0, {
                    "task_id": task.id,
                    "analysis_id": bare_analysis_id,
                    "project_id": project_id,
                    "started_at": started_at,
                    "comment_count": len(comments),
                    "retrigger": True,
                })
                cache.set(tasks_key, existing[:15], ttl=86400)
            except Exception:
                logger.exception("Failed to record retrigger task history")

        analysis_service.mark_analysis_status(
            bare_analysis_id, Analysis.STATUS_IN_PROGRESS,
            task_id=task.id, project_id=project_id, user_id=user_id_str,
        )

        # Meter the re-run (fails gracefully if the quota system is unavailable).
        try:
            record_usage(user_id_str, "analysis", organization_id=project_org_id)
        except Exception:
            logger.exception("Failed to record retrigger usage")

        return StandardResponse.success(
            data={"task_id": task.id, "analysis_id": bare_analysis_id},
            message="Analysis re-run started",
        )


# ---------------------------------------------------------------------------
# insights_views
# ---------------------------------------------------------------------------

class InsightsListView:
    """Get all insights from PostgreSQL"""
    permission_classes = [IsAdmin]
    
    @handle_service_errors
    def get(self, request):
        analysis_service = get_analysis_service()
        
        # Get all insights from service layer
        insights = analysis_service.get_all_insights()
        
        return StandardResponse.success(data={
            "insights": insights,
            "count": len(insights)
        }, message="Insights retrieved successfully")


class InsightDetailView:
    """Get specific insight by ID from PostgreSQL"""
    permission_classes = [IsAdmin]
    
    @handle_service_errors
    def get(self, request, insight_id):
        analysis_service = get_analysis_service()
        
        insight_data = analysis_service.get_insight_by_id(insight_id)
        if not insight_data:
            return StandardResponse.not_found(detail="Insight not found", instance=request.path)
        
        return StandardResponse.success(data=insight_data, message="Insight retrieved successfully")


class InsightsByTypeView:
    """Get insights by analysis type"""
    permission_classes = [IsAdmin]
    
    @handle_service_errors
    def get(self, request, analysis_type):
        analysis_service = get_analysis_service()
        
        # Query insights by analysis type
        insights = analysis_service.get_insights_by_type(analysis_type)
        
        return StandardResponse.success(data={
            "insights": insights,
            "count": len(insights),
            "analysis_type": analysis_type
        }, message="Insights retrieved successfully")


class AnalysisHistoryView:
    """Get analysis history for a project"""
    permission_classes = [IsProjectViewer]
    
    @handle_service_errors
    def get(self, request):
        """Get all analyses for a specific project"""
        project_id = request.query_params.get('project_id')
        
        if not project_id:
            return StandardResponse.validation_error(detail="Project ID is required.", instance=request.path)
        
        analysis_service = get_analysis_service()
        history = analysis_service.get_analysis_history_for_project(project_id)
        
        return StandardResponse.success(data={
            "success": True,
            "project_id": project_id,
            "total_analyses": len(history),
            "analyses": history,
            "quarters": list(set(a.get('quarter', '') for a in history if a.get('quarter')))
        }, message="Analysis history retrieved successfully")


class AnalysisByQuarterView:
    """Get analysis for a specific quarter"""
    permission_classes = [IsProjectViewer]
    
    @handle_service_errors
    def get(self, request):
        """Get analysis for a specific project and quarter"""
        project_id = request.query_params.get('project_id')
        quarter = request.query_params.get('quarter')
        
        if not project_id or not quarter:
            return StandardResponse.validation_error(
                detail="Project ID and quarter are required.", 
                instance=request.path
            )
        
        analysis_service = get_analysis_service()
        analysis = analysis_service.get_analysis_by_quarter(project_id, quarter)
        
        if not analysis:
            return StandardResponse.not_found(
                detail=f"No analysis found for project {project_id} in quarter {quarter}",
                instance=request.path
            )
        
        return StandardResponse.success(data={
            "success": True,
            "project_id": project_id,
            "quarter": quarter,
            "analysis": analysis
        }, message="Quarter analysis retrieved successfully")


class CumulativeAnalysisView:
    """Get cumulative analysis combining all historical data"""
    permission_classes = [IsProjectViewer]
    
    @handle_service_errors
    def get(self, request):
        """Get cumulative analysis for a project"""
        project_id = request.query_params.get('project_id')
        
        if not project_id:
            return StandardResponse.validation_error(detail="Project ID is required.", instance=request.path)
        
        analysis_service = get_analysis_service()
        cumulative = analysis_service.get_cumulative_analysis_for_project(project_id)
        
        if not cumulative:
            return StandardResponse.not_found(
                detail=f"No data found for project {project_id}",
                instance=request.path
            )
        
        return StandardResponse.success(data={
            "success": True,
            "project_id": project_id,
            "cumulative_analysis": cumulative
        }, message="Cumulative analysis retrieved successfully")


class AnalysisComparisonView:
    """Compare analyses between quarters"""
    permission_classes = [IsProjectViewer]

    @handle_service_errors
    def get(self, request):
        """Compare analyses between two quarters"""
        project_id = request.query_params.get('project_id')
        quarter1 = request.query_params.get('quarter1')
        quarter2 = request.query_params.get('quarter2')
        
        if not all([project_id, quarter1, quarter2]):
            return StandardResponse.validation_error(
                detail="Project ID, quarter1, and quarter2 are required.", 
                instance=request.path
            )
        
        analysis_service = get_analysis_service()
        analysis1 = analysis_service.get_analysis_by_quarter(project_id, quarter1)
        analysis2 = analysis_service.get_analysis_by_quarter(project_id, quarter2)
        
        if not analysis1:
            return StandardResponse.not_found(
                detail=f"No analysis found for quarter {quarter1}",
                instance=request.path
            )
        
        if not analysis2:
            return StandardResponse.not_found(
                detail=f"No analysis found for quarter {quarter2}",
                instance=request.path
            )
        
        # Create comparison data
        comparison = {
            "project_id": project_id,
            "quarter1": {
                "quarter": quarter1,
                "analysis": analysis1,
                "sentiment_summary": analysis1.get('sentimentsummary', {}),
                "feature_count": len(analysis1.get('features') or analysis1.get('feature_asba') or analysis1.get('featureasba') or []),
                "total_comments": analysis1.get('counts', {}).get('total', 0)
            },
            "quarter2": {
                "quarter": quarter2,
                "analysis": analysis2,
                "sentiment_summary": analysis2.get('sentimentsummary', {}),
                "feature_count": len(analysis2.get('features') or analysis2.get('feature_asba') or analysis2.get('featureasba') or []),
                "total_comments": analysis2.get('counts', {}).get('total', 0)
            },
            "comparison": {
                "sentiment_change": self._calculate_sentiment_change(
                    analysis1.get('sentimentsummary', {}),
                    analysis2.get('sentimentsummary', {})
                ),
                "feature_change": len(analysis2.get('features') or analysis2.get('feature_asba') or analysis2.get('featureasba') or []) - len(analysis1.get('features') or analysis1.get('feature_asba') or analysis1.get('featureasba') or []),
                "comment_change": analysis2.get('counts', {}).get('total', 0) - analysis1.get('counts', {}).get('total', 0)
            }
        }
        
        return StandardResponse.success(data={
            "success": True,
            "comparison": comparison
        }, message="Analysis comparison completed successfully")
    
    def _calculate_sentiment_change(self, sentiment1, sentiment2):
        """Calculate sentiment change between two analyses"""
        return {
            "positive_change": sentiment2.get('positive', 0) - sentiment1.get('positive', 0),
            "negative_change": sentiment2.get('negative', 0) - sentiment1.get('negative', 0),
            "neutral_change": sentiment2.get('neutral', 0) - sentiment1.get('neutral', 0)
        }


class InsightReviewListView:
    """Get insights for review with current approve/ignore status."""
    permission_classes = [IsProjectViewer]

    def _build_insight_key(self, project_id: str, insight_text: str) -> str:
        base = f"{project_id}:{insight_text}".encode("utf-8")
        return hashlib.sha1(base).hexdigest()

    @handle_service_errors
    def get(self, request):
        project_id = request.query_params.get('project_id')
        if not project_id:
            return StandardResponse.validation_error(detail="Project ID is required.", instance=request.path)

        analysis_service = get_analysis_service()
        latest = analysis_service.get_latest_project_analysis(project_id)

        if not latest:
            return StandardResponse.success(data={
                "project_id": project_id,
                "insights": [],
                "count": 0
            }, message="No insights available for this project.")

        insights = (
            latest.get('insights')
            or latest.get('pipeline_insights')
            or latest.get('analysisData', {}).get('insights')
            or latest.get('analysisData', {}).get('pipeline_insights')
            or latest.get('result', {}).get('insights')
            or []
        )

        if not isinstance(insights, list):
            insights = []

        reviews = analysis_service.get_insight_reviews_for_project(project_id)
        review_map = {r.get('insightKey'): r for r in reviews}

        enriched = []
        for insight in insights:
            insight_text = str(insight).strip()
            if not insight_text:
                continue
            insight_key = self._build_insight_key(project_id, insight_text)
            review = review_map.get(insight_key, {})
            enriched.append({
                "insight_key": insight_key,
                "insight_text": insight_text,
                "status": review.get("status", "pending"),
                "updated_at": review.get("updatedAt"),
            })

        return StandardResponse.success(data={
            "project_id": project_id,
            "insights": enriched,
            "count": len(enriched)
        }, message="Insight review list retrieved successfully.")


class InsightReviewUpdateView:
    """Update insight review status (batch)."""
    permission_classes = [IsProjectEditor]

    @handle_service_errors
    def post(self, request):
        project_id = request.data.get('project_id')
        updates = request.data.get('updates') or []
        if not project_id:
            return StandardResponse.validation_error(detail="Project ID is required.", instance=request.path)
        if not isinstance(updates, list) or len(updates) == 0:
            return StandardResponse.validation_error(detail="Updates list is required.", instance=request.path)

        user_id = getattr(request.user, "id", None) or getattr(request.user, "user_id", None)
        analysis_service = get_analysis_service()
        updated = 0
        now = datetime.now(timezone.utc).isoformat()

        for item in updates:
            insight_key = item.get('insight_key')
            insight_text = item.get('insight_text', '')
            status = item.get('status')
            if not insight_key or status not in ("approved", "ignored", "pending"):
                continue

            data = {
                "id": f"insight_review:{project_id}:{insight_key}",
                "type": "insight_review",
                "projectId": project_id,
                "insightKey": insight_key,
                "insightText": insight_text,
                "status": status,
                "updatedAt": now,
                "updatedBy": str(user_id) if user_id else None,
            }
            if analysis_service.upsert_insight_review(project_id, data):
                updated += 1

        return StandardResponse.success(data={
            "project_id": project_id,
            "updated": updated
        }, message="Insight review statuses updated successfully.")


class InsightRulesView:
    """Get or update insight auto-approve/ignore rules."""
    permission_classes = [IsProjectAdmin]

    @handle_service_errors
    def get(self, request):
        project_id = request.query_params.get('project_id')
        if not project_id:
            return StandardResponse.validation_error(detail="Project ID is required.", instance=request.path)

        analysis_service = get_analysis_service()
        rules = analysis_service.get_insight_rules_for_project(project_id)

        if not rules:
            rules = {
                "project_id": project_id,
                "auto_approve": {
                    "min_confidence_level": "MEDIUM",
                    "min_evidence_count": 20,
                    "require_feature_match": False
                },
                "auto_ignore": {
                    "max_confidence_level": "LOW"
                }
            }

        return StandardResponse.success(data=rules, message="Insight rules retrieved successfully.")

    @handle_service_errors
    def post(self, request):
        project_id = request.data.get('project_id')
        rules = request.data.get('rules') or {}
        if not project_id:
            return StandardResponse.validation_error(detail="Project ID is required.", instance=request.path)

        user_id = getattr(request.user, "id", None) or getattr(request.user, "user_id", None)
        now = datetime.now(timezone.utc).isoformat()

        payload = {
            "id": f"insight_rule:{project_id}",
            "type": "insight_rule",
            "projectId": project_id,
            "auto_approve": rules.get("auto_approve", {}),
            "auto_ignore": rules.get("auto_ignore", {}),
            "updatedAt": now,
            "updatedBy": str(user_id) if user_id else None,
        }

        analysis_service = get_analysis_service()
        saved = analysis_service.upsert_insight_rules_for_project(project_id, payload)
        if not saved:
            return StandardResponse.internal_server_error(detail="Failed to save insight rules.", instance=request.path)

        return StandardResponse.success(data=saved, message="Insight rules updated successfully.")


class InsightRulesApplyView:
    """Apply auto-approve/ignore rules to the latest analysis insights."""
    permission_classes = [IsProjectAdmin]

    def _build_insight_key(self, project_id: str, insight_text: str) -> str:
        base = f"{project_id}:{insight_text}".encode("utf-8")
        return hashlib.sha1(base).hexdigest()

    def _confidence_rank(self, level: str) -> int:
        order = {"LOW": 1, "MEDIUM": 2, "HIGH": 3}
        return order.get(level.upper(), 2)

    def _feature_match(self, insight_text: str, features: list) -> bool:
        if not features:
            return False
        insight_lower = insight_text.lower()
        for feature in features:
            name = str(feature.get('name') or feature.get('feature') or feature.get('insight') or '').strip()
            if name and name.lower() in insight_lower:
                return True
        return False

    @handle_service_errors
    def post(self, request):
        project_id = request.data.get('project_id')
        if not project_id:
            return StandardResponse.validation_error(detail="Project ID is required.", instance=request.path)

        analysis_service = get_analysis_service()
        latest = analysis_service.get_latest_project_analysis(project_id)
        if not latest:
            return StandardResponse.success(data={
                "project_id": project_id,
                "approved": 0,
                "ignored": 0,
                "skipped": 0
            }, message="No insights available for this project.")

        insights = (
            latest.get('insights')
            or latest.get('pipeline_insights')
            or latest.get('analysisData', {}).get('insights')
            or latest.get('analysisData', {}).get('pipeline_insights')
            or latest.get('result', {}).get('insights')
            or []
        )
        if not isinstance(insights, list):
            insights = []

        features = (
            latest.get('analysisData', {}).get('features')
            or latest.get('result', {}).get('features')
            or latest.get('features')
            or []
        )

        pipeline_metadata = latest.get('analysisData', {}).get('pipeline_metadata') or latest.get('pipeline_metadata') or {}
        confidence_distribution = pipeline_metadata.get('confidence_distribution', {})
        if confidence_distribution:
            confidence_label = max(confidence_distribution.items(), key=lambda x: x[1])[0].upper()
        else:
            confidence_label = "MEDIUM"

        counts = latest.get('analysisData', {}).get('counts') or latest.get('counts') or {}
        evidence_count = int(counts.get('total', 0))

        rules_doc = analysis_service.get_insight_rules_for_project(project_id) or {}
        auto_approve = rules_doc.get("auto_approve", {})
        auto_ignore = rules_doc.get("auto_ignore", {})

        approve_min_conf = self._confidence_rank(auto_approve.get("min_confidence_level", "MEDIUM"))
        ignore_max_conf = self._confidence_rank(auto_ignore.get("max_confidence_level", "LOW"))
        min_evidence = int(auto_approve.get("min_evidence_count", 0))
        require_feature_match = bool(auto_approve.get("require_feature_match", False))

        existing_reviews = analysis_service.get_insight_reviews_for_project(project_id)
        existing_map = {r.get('insightKey'): r for r in existing_reviews}

        user_id = getattr(request.user, "id", None) or getattr(request.user, "user_id", None)
        now = datetime.now(timezone.utc).isoformat()

        approved = 0
        ignored = 0
        skipped = 0

        for insight in insights:
            insight_text = str(insight).strip()
            if not insight_text:
                continue
            insight_key = self._build_insight_key(project_id, insight_text)
            existing = existing_map.get(insight_key, {})
            if existing.get("status") in ("approved", "ignored"):
                skipped += 1
                continue

            feature_match = self._feature_match(insight_text, features)
            confidence_ok = self._confidence_rank(confidence_label) >= approve_min_conf
            evidence_ok = evidence_count >= min_evidence
            feature_ok = (feature_match if require_feature_match else True)

            status = None
            if confidence_ok and evidence_ok and feature_ok:
                status = "approved"
            elif self._confidence_rank(confidence_label) <= ignore_max_conf:
                status = "ignored"

            if not status:
                skipped += 1
                continue

            data = {
                "id": f"insight_review:{project_id}:{insight_key}",
                "type": "insight_review",
                "projectId": project_id,
                "insightKey": insight_key,
                "insightText": insight_text,
                "status": status,
                "updatedAt": now,
                "updatedBy": str(user_id) if user_id else None,
            }
            if analysis_service.upsert_insight_review(project_id, data):
                if status == "approved":
                    approved += 1
                else:
                    ignored += 1

        return StandardResponse.success(data={
            "project_id": project_id,
            "approved": approved,
            "ignored": ignored,
            "skipped": skipped
        }, message="Insight rules applied successfully.")


class UserStoriesView:
    """Get user stories by project and user"""
    permission_classes = [IsProjectViewer]
    
    @handle_service_errors
    def get(self, request):
        """Get user stories for a specific project and optionally filtered by user"""
        project_id = request.query_params.get('project_id')
        user_id = request.query_params.get('user_id')
        
        if not project_id:
            return StandardResponse.validation_error(
                detail="Project ID is required.", 
                instance=request.path
            )
        
        # Get user stories from PostgreSQL
        from apis.infrastructure.storage_service import storage_service
        
        if user_id:
            # Get user stories for specific user and project
            user_stories = storage_service.get_user_stories_by_user_and_project(user_id, project_id)
        else:
            # Get all user stories for the project
            user_stories = storage_service.get_user_stories_by_project(project_id)
        
        return StandardResponse.success(data={
            "user_stories": user_stories,
            "project_id": project_id,
            "user_id": user_id,
            "count": len(user_stories)
        }, message="User stories retrieved successfully")


class UserStoryUpdateView:
    """Update a single user story."""
    permission_classes = [IsProjectEditor]

    @handle_service_errors
    def put(self, request, user_story_id: str):
        user_id = request.user.id if hasattr(request, 'user') and request.user.is_authenticated else None
        if not user_id:
            return StandardResponse.unauthorized(detail="Authentication required.", instance=request.path)

        from apis.infrastructure.storage_service import storage_service
        story = storage_service.get_user_story_by_id(user_story_id)
        if not story:
            return StandardResponse.not_found(detail="User story not found.", instance=request.path)

        allowed_fields = {"title", "description", "status", "work_items", "payload"}
        updates = {k: v for k, v in request.data.items() if k in allowed_fields}
        if not updates:
            return StandardResponse.validation_error(detail="No updatable fields provided.", instance=request.path)

        # Validate field types before persisting to prevent mass assignment of
        # malformed data that would corrupt downstream consumers (the user story
        # is stored/serialized verbatim).
        if "work_items" in updates and not isinstance(updates["work_items"], list):
            return StandardResponse.validation_error(
                detail="'work_items' must be a list.", instance=request.path
            )
        if "payload" in updates and not isinstance(updates["payload"], dict):
            return StandardResponse.validation_error(
                detail="'payload' must be an object.", instance=request.path
            )
        if "status" in updates and not isinstance(updates["status"], str):
            return StandardResponse.validation_error(
                detail="'status' must be a string.", instance=request.path
            )

        story.update(updates)
        updated = storage_service.save_user_story(story)
        return StandardResponse.success(
            data={"user_story": updated},
            message="User story updated successfully"
        )


class UserStoryDeleteView:
    """Delete a single user story."""
    permission_classes = [IsProjectEditor]

    @handle_service_errors
    def delete(self, request, user_story_id: str):
        user_id = request.user.id if hasattr(request, 'user') and request.user.is_authenticated else None
        if not user_id:
            return StandardResponse.unauthorized(detail="Authentication required.", instance=request.path)

        from apis.infrastructure.storage_service import storage_service
        story = storage_service.get_user_story_by_id(user_story_id)
        if not story:
            return StandardResponse.not_found(detail="User story not found.", instance=request.path)

        project_id = story.get("projectId") or story.get("project_id")
        deleted = storage_service.delete_user_story(user_story_id, project_id=project_id)
        if not deleted:
            return StandardResponse.not_found(detail="User story not found.", instance=request.path)

        return StandardResponse.success(
            data={"deleted": True, "id": user_story_id},
            message="User story deleted successfully"
        )


class UserStoryBulkDeleteView:
    """Bulk delete user stories."""
    permission_classes = [IsProjectEditor]

    @handle_service_errors
    def delete(self, request):
        user_id = request.user.id if hasattr(request, 'user') and request.user.is_authenticated else None
        if not user_id:
            return StandardResponse.unauthorized(detail="Authentication required.", instance=request.path)

        ids = request.data.get("ids", [])
        if not ids or not isinstance(ids, list):
            return StandardResponse.validation_error(detail="'ids' must be a non-empty list.", instance=request.path)

        from apis.infrastructure.storage_service import storage_service
        stories = [storage_service.get_user_story_by_id(user_story_id) for user_story_id in ids]
        stories = [story for story in stories if isinstance(story, dict)]
        if not stories:
            return StandardResponse.not_found(detail="User stories not found.", instance=request.path)

        project_ids = {
            str(story.get("projectId") or story.get("project_id") or "")
            for story in stories
            if story.get("projectId") or story.get("project_id")
        }
        if len(project_ids) != 1:
            return StandardResponse.validation_error(
                detail="Bulk delete must target user stories from a single project.",
                instance=request.path,
            )

        project_id = next(iter(project_ids))
        result = storage_service.bulk_delete_user_stories(ids, project_id=project_id)

        return StandardResponse.success(
            data={
                "deleted": result["deleted"],
                "not_found": result["not_found"],
                "failed": [],
            },
            message=f"Deleted {result['deleted']} user story/stories"
        )


# ---------------------------------------------------------------------------
# analysis_list_view
# ---------------------------------------------------------------------------

class AnalysisHistoryListView:
    """
    Lightweight endpoint for analysis history list.

    Returns only essential fields for sidebar display:
    - id, name, created_at, status
    - comments_count, positive_pct

    Excludes heavy fields (comments, result, dimensions, full payload)
    to reduce payload size by ~95%.

    Query params:
        project_id (required): Project ID
        page (optional): Page number (default: 1)
        page_size (optional): Items per page (default: 20, max: 100)
    """

    permission_classes = [IsProjectViewer]

    @handle_service_errors
    def get(self, request):
        """Get paginated analysis history list."""
        project_id = request.query_params.get('project_id')

        if not project_id:
            return StandardResponse.validation_error(
                detail="Project ID is required.",
                instance=request.path
            )

        # Parse pagination params
        try:
            page = int(request.query_params.get('page', 1))
            page_size = int(request.query_params.get('page_size', 20))

            # Validate pagination params
            if page < 1:
                page = 1
            if page_size < 1 or page_size > 100:
                page_size = 20

        except (ValueError, TypeError):
            page = 1
            page_size = 20

        # Get analysis repository for optimized query
        from .repositories import AnalysisRepository
        from .models import Analysis

        repo = AnalysisRepository()

        # Calculate offset
        offset = (page - 1) * page_size

        # Get total count (for pagination metadata)
        with session_scope() as s:
            total_count = s.scalar(
                select(func.count()).select_from(Analysis).where(
                    Analysis.project_id == str(project_id),
                    Analysis.type.not_in({"slack_feedback", "slack_feedback_item"}),
                )
            )

        # Fetch lightweight data using optimized repository method
        # This uses .only() to fetch minimal fields, reducing payload by ~95%
        analyses = repo.get_analysis_history_list_lightweight(
            project_id=project_id,
            offset=offset,
            limit=page_size
        )

        # Serialize with minimal serializer
        serializer = AnalysisListSerializer(analyses, many=True)

        # Calculate pagination metadata
        total_pages = (total_count + page_size - 1) // page_size

        return StandardResponse.success(data={
            "analyses": serializer.data,
            "pagination": {
                "total": total_count,
                "page": page,
                "page_size": page_size,
                "total_pages": total_pages,
                "has_next": page < total_pages,
                "has_prev": page > 1,
            },
            "project_id": project_id,
        }, message="Analysis history list retrieved successfully")


# ---------------------------------------------------------------------------
# ingestion_schedule_views
# ---------------------------------------------------------------------------

class IngestionScheduleView:
    permission_classes = [IsProjectViewer]

    # POST requires IsProjectEditor (was get_permissions); see the route definitions.

    @handle_service_errors
    def get(self, request):
        project_id = request.query_params.get("project_id")
        if not project_id:
            return StandardResponse.validation_error(detail="Project ID is required.", instance=request.path)

        service = get_ingestion_schedule_service()
        schedule = service.get_schedule(project_id)
        if not schedule:
            return StandardResponse.success(data={
                "project_id": project_id,
                "schedule": None
            }, message="No ingestion schedule configured.")

        return StandardResponse.success(data={
            "project_id": project_id,
            "schedule": schedule
        }, message="Ingestion schedule retrieved successfully.")

    @handle_service_errors
    def post(self, request):
        project_id = request.data.get("project_id")
        if not project_id:
            return StandardResponse.validation_error(detail="Project ID is required.", instance=request.path)

        user_id = request.user.id if hasattr(request, "user") and request.user.is_authenticated else None
        if not user_id:
            return StandardResponse.unauthorized(detail="Authentication required.", instance=request.path)

        payload = request.data.get("schedule") or {}
        service = get_ingestion_schedule_service()
        saved = service.save_schedule(project_id, str(user_id), payload)
        return StandardResponse.success(data={
            "project_id": project_id,
            "schedule": saved
        }, message="Ingestion schedule saved successfully.")


class IngestionRunNowView:
    permission_classes = [IsProjectEditor]

    @handle_service_errors
    def post(self, request):
        project_id = request.data.get("project_id")
        if not project_id:
            return StandardResponse.validation_error(detail="Project ID is required.", instance=request.path)

        service = get_ingestion_schedule_service()
        schedule = service.get_schedule(project_id)
        if not schedule:
            return StandardResponse.validation_error(detail="No schedule configured for this project.", instance=request.path)

        success = service.run_schedule(schedule)
        if not success:
            return StandardResponse.validation_error(detail="Scheduled ingestion failed or was skipped.", instance=request.path)

        return StandardResponse.success(data={
            "project_id": project_id,
            "status": "queued"
        }, message="Ingestion run triggered successfully.")


# ---------------------------------------------------------------------------
# file_upload_views
# ---------------------------------------------------------------------------

class FeedbackFileUploadView:
    """Handle feedback file uploads and processing."""
    permission_classes = [IsProjectEditor]
    throttle_classes = []

    def get_throttles(self):
        from apis.core.throttling import UploadRateThrottle
        return [UploadRateThrottle()]
    
    def extract_comments_from_data(self, data, file_type):
        """Extract comments from uploaded data"""
        comments = []
        
        if file_type == 'json':
            if isinstance(data, list):
                # If data is a list of strings, treat as comments
                comments = [str(item) for item in data if item]
            elif isinstance(data, dict):
                # If data has a comments field
                if 'comments' in data and isinstance(data['comments'], list):
                    comments = [str(comment) for comment in data['comments'] if comment]
                # If data has feedback field
                elif 'feedback' in data and isinstance(data['feedback'], list):
                    comments = [str(feedback) for feedback in data['feedback'] if feedback]
                # If data has reviews field
                elif 'reviews' in data and isinstance(data['reviews'], list):
                    comments = [str(review) for review in data['reviews'] if review]
        
        # CSV is handled by the LLM-based column classifier in _process_csv_file;
        # this method is JSON-only now.
        return comments

    @async_to_sync
    async def post(self, request, *args, **kwargs):
        file = request.FILES.get('file')
        incoming_project_id = _form_data(request).get('project_id') or request.query_params.get('project_id')

        if not file:
            return StandardResponse.validation_error(
                detail='No file provided',
                errors=[{"field": "file", "message": "This field is required."}],
                instance=request.path
            )

        # Get user ID from request
        user_id = request.user.id if hasattr(request, 'user') and request.user.is_authenticated else None
        if not user_id:
            return StandardResponse.unauthorized(
                detail='User authentication required',
                instance=request.path
            )

        # Convert user_id to string for consistency
        user_id = str(user_id)

        # Validate project ID is provided
        if not incoming_project_id:
            return StandardResponse.validation_error(
                detail="Project ID is required. Please select or create a project first.",
                errors=[{"field": "project_id", "message": "This field is required."}],
                instance=request.path
            )

        # Get project context using analysis service.
        # ensure_project_context hits the Django ORM, so it has to be wrapped
        # in sync_to_async here — async_to_sync above puts us inside a running
        # event loop, and Django blocks bare sync ORM calls from that context.
        analysis_service = get_analysis_service()

        try:
            resolved_project_id, project_doc, is_draft = await sync_to_async(
                analysis_service.ensure_project_context, thread_sensitive=True
            )(incoming_project_id, user_id)
        except ValueError as e:
            return StandardResponse.validation_error(
                detail=str(e),
                errors=[{"field": "project_id", "message": str(e)}],
                instance=request.path
            )

        project_id = resolved_project_id
        project_context = {
            "project_id": project_id,
            "project_status": project_doc.get("status", "draft" if is_draft else "active"),
            "config_state": project_doc.get("config_state", "unconfigured" if is_draft else "complete"),
            "is_draft": is_draft,
        }
        project_org_id = (project_doc or {}).get("organizationId") or (project_doc or {}).get("organization_id")

        try:
            await sync_to_async(check_quota, thread_sensitive=True)(
                user_id, "analysis", organization_id=project_org_id
            )
        except QuotaExceeded as exc:
            return StandardResponse.error(
                title="Quota exceeded",
                detail=str(exc),
                status_code=429,
                instance=request.path,
            )

        ext = os.path.splitext(file.name or '')[1].lower()
        allowed_extensions = {'.json', '.csv'}
        if ext not in allowed_extensions:
            return StandardResponse.validation_error(
                detail='Unsupported file type. Please upload a .json or .csv file.',
                errors=[{"field": "file", "message": "Only .json and .csv files are supported."}],
                instance=request.path
            )

        file_type = file.content_type
        try:
            if ext == '.json' or file_type == 'application/json':
                response = await self._process_json_file(file, user_id, project_id, project_context, request)
            elif ext == '.csv' or file_type in ['text/csv', 'application/vnd.ms-excel']:
                response = await self._process_csv_file(file, user_id, project_id, project_context, request)
            else:
                return StandardResponse.validation_error(
                    detail='Unsupported file type. Please upload a JSON or CSV file.',
                    errors=[{"field": "file", "message": "Only JSON and CSV files are supported."}],
                    instance=request.path
                )

            if 200 <= response.status_code < 300:
                try:
                    await sync_to_async(record_usage, thread_sensitive=True)(
                        user_id, "analysis", organization_id=project_org_id
                    )
                except Exception:
                    logger.exception("record_usage failed after successful upload")
            return response

        except Exception as e:
            return StandardResponse.internal_server_error(
                detail=f'Server error: {str(e)}',
                instance=request.path
            )
    
    async def _process_json_file(self, file, user_id, project_id, project_context, request):
        """Process JSON feedback file."""
        try:
            data = json.load(file)
            
            # Extract original comments before processing
            original_comments = self.extract_comments_from_data(data, 'json')
            logger.info(
                "Extracted comments from JSON upload",
                extra={"comment_count": len(original_comments)},
            )

            try:
                assert_english(original_comments)
            except UnsupportedLanguage as exc:
                return StandardResponse.validation_error(
                    detail=str(exc),
                    errors=[{"field": "file", "message": str(exc)}],
                    instance=request.path,
                )

            # Step 2: Resolve project-owned taxonomy (Phase-1)
            taxonomy, aspect_suggestions = await self._resolve_taxonomy_for_upload(
                project_id, original_comments
            )
            frozen_aspects = [a.get("label") or a.get("key") for a in taxonomy.get("aspects", []) if isinstance(a, dict)]
            logger.info(
                "Using frozen aspect list",
                extra={"aspect_count": len(frozen_aspects)},
            )

            # Step 3: dispatch to Celery — same async contract as CSV (above)
            # and /api/insights/analyze/. Returns 202 with task_id immediately.
            return await self._dispatch_to_celery(
                user_id=user_id,
                project_id=project_id,
                project_context=project_context,
                file_name=file.name,
                file_type='json',
                original_comments=original_comments,
                frozen_aspects=frozen_aspects,
                aspect_suggestions=aspect_suggestions,
            )

        except json.JSONDecodeError:
            return StandardResponse.validation_error(
                detail='Invalid JSON file',
                errors=[{"field": "file", "message": "The uploaded file is not valid JSON."}],
                instance=request.path
            )
    
    async def _process_csv_file(self, file, user_id, project_id, project_context, request):
        """Process CSV feedback file."""
        try:
            csv_data = []
            decoded_file = decode_text(file.read()).splitlines()
            reader = csv.DictReader(decoded_file)
            csv_data = [row for row in reader]

            if not csv_data:
                return StandardResponse.validation_error(
                    detail='CSV file is empty.',
                    errors=[{"field": "file", "message": "No rows found."}],
                    instance=request.path,
                )

            # LLM-based column classification: figure out which column is the
            # feedback text vs. which are dimensions (Persona, Plan, Platform,
            # Feature, Rating, user-labeled sentiment). Each comment is structured
            # as {text, dimensions, enriched_text} so dimensions are preserved
            # for downstream querying while enriched_text provides context to LLM.
            # Feature-area-like column values are returned separately for taxonomy seeding.
            headers = list(csv_data[0].keys())
            classification = await sync_to_async(classify_columns, thread_sensitive=True)(headers, csv_data)
            if not classification.get("primary_text"):
                return StandardResponse.validation_error(
                    detail='Could not identify a feedback text column.',
                    errors=[{
                        "field": "file",
                        "message": (
                            "No column looks like free-form feedback text. "
                            f"Columns found: {headers}. "
                            "Rename the text column to something like 'feedback_text' or 'comment'."
                        ),
                    }],
                    instance=request.path,
                )

            from .services.column_classifier_service import build_structured_comments
            from .services.pii_masking_service import mask_texts
            structured_comments, seed_values = await sync_to_async(
                build_structured_comments, thread_sensitive=True
            )(csv_data, classification, mask_texts)

            # Extract enriched_text for LLM processing (backward compat with existing pipeline)
            original_comments = [c["enriched_text"] for c in structured_comments]
            # Plain feedback text (no [Persona: ...|Plan: ...] bracket prefix) for
            # the language check. Running assert_english on enriched_text dilutes
            # the language signal with metadata and risks a false "non-English"
            # rejection — the ingest view checks plain sc['text'] for this reason.
            plain_comments = [c["text"] for c in structured_comments]
            # Extract dimensions for storage
            comment_dimensions = [c["dimensions"] for c in structured_comments]
            logger.info(
                "Classified CSV upload columns",
                extra={
                    "classifier": classification.get('source'),
                    "comment_count": len(original_comments),
                    "seed_value_count": len(seed_values) if seed_values else 0,
                },
            )

            try:
                assert_english(plain_comments)
            except UnsupportedLanguage as exc:
                return StandardResponse.validation_error(
                    detail=str(exc),
                    errors=[{"field": "file", "message": str(exc)}],
                    instance=request.path,
                )

            # Step 2: Resolve project-owned taxonomy (Phase-1).
            # Pass the LLM-detected feature column values as taxonomy seeds —
            # this keeps the unmapped rate low on rich CSVs that carry an
            # explicit feature_area / category column.
            taxonomy, aspect_suggestions = await self._resolve_taxonomy_for_upload(
                project_id, original_comments, seed_aspects=seed_values
            )
            frozen_aspects = [a.get("label") or a.get("key") for a in taxonomy.get("aspects", []) if isinstance(a, dict)]
            logger.info(
                "Using frozen aspect list",
                extra={"aspect_count": len(frozen_aspects)},
            )

            # Step 3: dispatch the heavy LLM processing to Celery and return
            # 202 immediately. Doing the analysis inline would push the
            # request past Azure's 240s gateway timeout for a real 200-row CSV.
            # Same shape and contract as /api/insights/analyze/.
            return await self._dispatch_to_celery(
                user_id=user_id,
                project_id=project_id,
                project_context=project_context,
                file_name=file.name,
                file_type='csv',
                original_comments=original_comments,
                frozen_aspects=frozen_aspects,
                aspect_suggestions=aspect_suggestions,
                dimensions=comment_dimensions,
            )

        except Exception as e:
            return StandardResponse.error(
                title='CSV Processing Error',
                detail=f'Error processing CSV file: {str(e)}',
                status_code=400,
                error_type='csv-processing-error',
                instance=request.path
            )
    
    async def _dispatch_to_celery(self, user_id, project_id, project_context,
                                  file_name, file_type, original_comments,
                                  frozen_aspects, aspect_suggestions, dimensions=None):
        """Queue the long-running analysis on Celery and return HTTP 202.

        Mirrors the contract of POST /api/insights/analyze/. Running the LLM
        pipeline inline within the synchronous request would blow through
        Azure App Service's 240s gateway timeout for real CSVs.

        The client should poll GET /api/insights/task-status/<task_id>/ for
        completion, then fetch the analysis via
        GET /api/feedback/analysis/<analysis_id>/.
        """
        from .services.task_service import process_feedback_task
        from apis.infrastructure.cache_service import get_cache_service

        analysis_id = str(uuid.uuid4())
        company_name = os.path.splitext(file_name or '')[0] or None
        comments_count = len(original_comments)

        def _enqueue_and_index():
            # .delay() pushes the message to the Celery broker (Redis). Even
            # though it's fast, treat it as blocking I/O so we don't stall
            # the asyncio event loop on slow broker round-trips.
            result = process_feedback_task.delay(
                original_comments,
                company_name,
                user_id,
                project_id,
                analysis_id,
                frozen_aspects,
                dimensions,
            )
            task_id = result.id

            # Mirror the bookkeeping POST /api/insights/analyze/ does so the
            # task-status endpoint can authorize this user against the task,
            # and so the tasks-list endpoint surfaces it in history.
            try:
                cache = get_cache_service()
                started_at = datetime.now().isoformat()
                cache.set(f"task_start:{task_id}", started_at, ttl=3600)
                tasks_key = f"tasks:{user_id}"
                existing = cache.get(tasks_key, default=[])
                if not isinstance(existing, list):
                    existing = []
                existing = [t for t in existing if t.get("task_id") != task_id]
                existing.insert(0, {
                    "task_id": task_id,
                    "analysis_id": analysis_id,
                    "project_id": project_id,
                    "file_name": file_name,
                    "started_at": started_at,
                    "comment_count": comments_count,
                })
                cache.set(tasks_key, existing[:15], ttl=86400)
            except Exception:
                logger.exception("Failed to record task history")
            return task_id

        try:
            task_id = await sync_to_async(_enqueue_and_index, thread_sensitive=True)()
        except Exception as exc:
            logger.exception("Failed to queue process_feedback_task on Celery")
            return StandardResponse.error(
                title='Task dispatch failed',
                detail=f'Could not queue analysis: {exc}',
                status_code=500,
                error_type='task-dispatch-error',
            )

        logger.info(
            "Upload dispatched to Celery",
            extra={"task_id": task_id, "file_type": file_type, "comment_count": comments_count},
        )

        return StandardResponse.success(
            data={
                "task_id": task_id,
                "analysis_id": analysis_id,
                "project_id": project_id,
                "comments_count": len(original_comments),
                "aspect_suggestions": aspect_suggestions,
                "context": project_context,
                "status": "processing",
                "message": "Analysis started in background.",
            },
            message='Analysis started in background.',
            status_code=202,
        )

    async def _resolve_taxonomy_for_upload(self, project_id, original_comments, seed_aspects=None):
        """
        Resolve project-owned taxonomy for uploads.

        If no taxonomy exists, bootstrap once and persist version=1. When
        ``seed_aspects`` is provided (from the CSV column classifier — e.g.
        distinct ``feature_area`` values), those are used directly as the
        taxonomy and we skip the GPT bootstrap call entirely. This keeps the
        unmapped rate low for well-labeled CSVs.
        """
        # taxonomy_service.get_active_taxonomy / create_initial_taxonomy hit
        # the Django ORM through the taxonomy repository. The post() handler
        # is wrapped with @async_to_sync which puts us inside a running
        # event loop, so every sync ORM call needs to go through
        # sync_to_async to avoid "You cannot call this from an async context".
        from .services import get_taxonomy_service
        from .services.aspect_discovery_factory import get_aspect_discovery_service
        taxonomy_service = get_taxonomy_service()
        taxonomy = await sync_to_async(
            taxonomy_service.get_active_taxonomy, thread_sensitive=True
        )(project_id, comments=None)
        aspect_suggestions = None

        if not taxonomy:
            if seed_aspects:
                # Customer-provided categories beat anything an LLM would
                # guess from prose. Use them as-is for v1 of the taxonomy.
                logger.info(
                    "Bootstrapping taxonomy from CSV classifier seed aspects",
                    extra={"seed_aspect_count": len(seed_aspects)},
                )
                taxonomy = await sync_to_async(
                    taxonomy_service.create_initial_taxonomy, thread_sensitive=True
                )(project_id, list(seed_aspects), source="csv_seed")
                aspect_suggestions = {
                    "identified_domain": "csv_seed",
                    "suggested_aspects": list(seed_aspects),
                }
            else:
                aspect_service = get_aspect_discovery_service()
                aspect_suggestions = await aspect_service.suggest_aspects(original_comments)
                logger.info(
                    "Generated aspect suggestions",
                    extra={
                        "identified_domain": aspect_suggestions['identified_domain'],
                        "aspect_count": len(aspect_suggestions['suggested_aspects']),
                    },
                )
                taxonomy = await sync_to_async(
                    taxonomy_service.create_initial_taxonomy, thread_sensitive=True
                )(project_id, aspect_suggestions.get("suggested_aspects", []), source="gpt")
        else:
            aspects = [a.get("label") or a.get("key") for a in taxonomy.get("aspects", []) if isinstance(a, dict)]
            aspect_suggestions = {
                "identified_domain": "taxonomy",
                "suggested_aspects": aspects
            }

        return taxonomy, aspect_suggestions


# ---------------------------------------------------------------------------
# file_ingest_views
# ---------------------------------------------------------------------------

SUPPORTED_EXTENSIONS = {".pdf", ".txt", ".docx", ".csv", ".xlsx", ".xls", ".json"}


def get_analysis_service():
    from .services import get_analysis_service as _impl
    return _impl()


def get_cache_service():
    from apis.infrastructure.cache_service import get_cache_service as _impl
    return _impl()


def get_process_feedback_task():
    """Return the Celery task callable. Indirection lets tests patch without
    importing the heavy task module."""
    from .services.task_service import process_feedback_task as _task
    return _task


class FeedbackFileIngestView:
    """Accept a .pdf, .txt, or .docx upload, extract comments, and enqueue analysis."""

    permission_classes = [IsProjectEditor]
    throttle_classes = []

    def get_throttles(self):
        # Throttling disabled for local testing
        return []

    def post(self, request, *args, **kwargs):
        upload = request.FILES.get("file")
        if not upload:
            return StandardResponse.validation_error(
                detail="No file provided",
                errors=[{"field": "file", "message": "This field is required."}],
                instance=request.path,
            )

        incoming_project_id = (
            _form_data(request).get("project_id")
            or request.query_params.get("project_id")
            or (request.data.get("project_id") if hasattr(request, "data") else None)
        )
        if not incoming_project_id:
            return StandardResponse.validation_error(
                detail="Project ID is required. Please select or create a project first.",
                errors=[{"field": "project_id", "message": "This field is required."}],
                instance=request.path,
            )

        ext = os.path.splitext(upload.name or "")[1].lower()
        if ext not in SUPPORTED_EXTENSIONS:
            return StandardResponse.validation_error(
                detail="Unsupported file type. Please upload a .pdf, .txt, .docx, .csv, .json, or Excel file.",
                errors=[{
                    "field": "file",
                    "message": "Only .pdf, .txt, .docx, .csv, .xlsx, .xls, and .json files are supported.",
                }],
                instance=request.path,
            )

        user = getattr(request, "user", None)
        if not user or not getattr(user, "is_authenticated", False):
            return StandardResponse.unauthorized(
                detail="User authentication required",
                instance=request.path,
            )
        user_id_str = str(user.id)

        analysis_service = get_analysis_service()
        try:
            project_id, project_doc, _is_draft = analysis_service.ensure_project_context(
                incoming_project_id,
                user_id_str,
            )
        except ValueError as exc:
            return StandardResponse.validation_error(
                detail=str(exc),
                errors=[{"field": "project_id", "message": str(exc)}],
                instance=request.path,
            )

        project_org_id = (project_doc or {}).get("organizationId") or (project_doc or {}).get("organization_id")
        try:
            check_quota(user_id_str, "analysis", organization_id=project_org_id)
        except QuotaExceeded as exc:
            return StandardResponse.error(
                title="Quota exceeded",
                detail=str(exc),
                status_code=429,
                instance=request.path,
            )

        # Extract comments and dimensions (CSV/Excel/JSON)
        dimensions = []
        try:
            if ext == ".pdf":
                comments = extract_comments_from_pdf(upload)
            elif ext == ".docx":
                comments = extract_comments_from_docx(upload)
            elif ext in [".csv", ".xlsx", ".xls", ".json"]:
                # Tabular/structured data processing with dimension extraction
                import pandas as pd
                import io
                import json as json_lib
                from .services.column_classifier_service import classify_columns, build_structured_comments
                from .services.pii_masking_service import mask_texts

                # Read file into structured format
                content = upload.read()

                # Handle JSON separately (can be plain text or structured)
                if ext == ".json":
                    # Parse JSON - support both array of objects and object with array
                    json_data = json_lib.loads(decode_text(content))
                    if isinstance(json_data, dict):
                        # Try to find an array in the top-level keys
                        for key, value in json_data.items():
                            if isinstance(value, list) and len(value) > 0:
                                json_data = value
                                break
                    if not isinstance(json_data, list):
                        return StandardResponse.validation_error(
                            detail='JSON must be an array of objects or contain an array field',
                            errors=[{"field": "file", "message": "Invalid JSON structure"}],
                            instance=request.path,
                        )

                    # Check if it's an array of strings (plain text) or array of objects (structured)
                    if len(json_data) > 0 and isinstance(json_data[0], str):
                        # Plain text JSON array - treat like TXT file
                        comments = [line.strip() for line in json_data if line and line.strip()]
                        dimensions = []
                        logger.info(
                            "Processed plain text JSON upload",
                            extra={"comment_count": len(comments)},
                        )
                    else:
                        # Structured JSON - process with column classification
                        df = pd.DataFrame(json_data)
                        # Replace pandas NaN (blank cells) with None so empty
                        # dimensions don't serialize to the literal string "nan".
                        df = df.where(pd.notna(df), None)
                        csv_data = df.to_dict('records')
                        headers = list(df.columns)

                        # Classify columns
                        classification = classify_columns(
                            headers, csv_data, project_id=project_id,
                            user_id=user_id_str, organization_id=project_org_id,
                        )
                        if not classification.get("primary_text"):
                            return StandardResponse.validation_error(
                                detail='Could not identify a feedback text column in the file.',
                                errors=[{"field": "file", "message": "No text column found"}],
                                instance=request.path,
                            )

                        # Build structured comments with dimensions (masking the
                        # analyzed text only when PII masking is enabled).
                        structured_comments, seed_values = build_structured_comments(
                            csv_data, classification, masker=mask_texts
                        )

                        # Extract plain text comments for processing
                        comments = [sc['text'] for sc in structured_comments]

                        # Extract dimensions for each comment
                        dimensions = [sc['dimensions'] for sc in structured_comments]

                        logger.info(
                            "Processed structured JSON upload",
                            extra={"comment_count": len(comments), "dimension_count": len(dimensions)},
                        )
                else:
                    # CSV/Excel files - always structured
                    # Detect actual file type by content (magic bytes) instead of extension
                    # Excel files (.xlsx) are ZIP files starting with 'PK' (0x50 0x4B)
                    is_excel_by_content = content[:2] == b'PK'

                    if ext == ".csv":
                        # If file has .csv extension but content is Excel, treat as Excel
                        if is_excel_by_content:
                            logger.info("Detected Excel content in .csv file; reading as Excel")
                            try:
                                df = pd.read_excel(io.BytesIO(content), engine='openpyxl')
                            except Exception as exc:
                                return StandardResponse.validation_error(
                                    detail=f'File appears to be Excel format but has .csv extension. Please rename to .xlsx and try again, or convert to CSV format.',
                                    errors=[{"field": "file", "message": f"Excel file with .csv extension: {str(exc)}"}],
                                    instance=request.path,
                                )
                        else:
                            df = pd.read_csv(io.StringIO(decode_text(content)))
                    elif ext == ".xlsx":
                        df = pd.read_excel(io.BytesIO(content), engine='openpyxl')
                    elif ext == ".xls":
                        # Old .xls support is brittle: xlrd may be missing
                        # (ImportError), xlrd>=2.0 dropped .xls and raises a
                        # non-ImportError, and a corrupt file raises
                        # xlrd.XLRDError/ValueError. Treat all of these as a
                        # friendly "convert to .xlsx" validation error rather
                        # than letting them fall through to a generic 500.
                        try:
                            df = pd.read_excel(io.BytesIO(content), engine='xlrd')
                        except Exception:
                            logger.exception("Failed to read .xls upload via xlrd")
                            return StandardResponse.validation_error(
                                detail='.xls files are not supported. Please convert to .xlsx or .csv format.',
                                errors=[{"field": "file", "message": "Old Excel format (.xls) could not be read. Convert to .xlsx or .csv."}],
                                instance=request.path,
                            )

                    # Replace pandas NaN (blank cells) with None so empty
                    # dimensions don't serialize to the literal string "nan".
                    df = df.where(pd.notna(df), None)
                    csv_data = df.to_dict('records')
                    headers = list(df.columns)

                    # Classify columns
                    classification = classify_columns(
                        headers, csv_data, project_id=project_id,
                        user_id=user_id_str, organization_id=project_org_id,
                    )
                    if not classification.get("primary_text"):
                        return StandardResponse.validation_error(
                            detail='Could not identify a feedback text column in the file.',
                            errors=[{"field": "file", "message": "No text column found"}],
                            instance=request.path,
                        )

                    # Build structured comments with dimensions (masking the
                    # analyzed text only when PII masking is enabled).
                    structured_comments, seed_values = build_structured_comments(
                        csv_data, classification, masker=mask_texts
                    )

                    # Extract plain text comments for processing
                    comments = [sc['text'] for sc in structured_comments]

                    # Extract dimensions for each comment
                    dimensions = [sc['dimensions'] for sc in structured_comments]

                    logger.info(
                        "Processed structured file upload",
                        extra={"file_ext": ext, "comment_count": len(comments), "dimension_count": len(dimensions)},
                    )
            else:
                comments = extract_comments_from_text(upload)
        except ValueError as exc:
            return StandardResponse.validation_error(
                detail=str(exc),
                errors=[{"field": "file", "message": str(exc)}],
                instance=request.path,
            )
        except Exception as exc:
            logger.exception("Failed to process uploaded file")
            # Provide user-friendly error message for common pandas parsing errors
            error_msg = str(exc)
            if "Expected" in error_msg and "fields" in error_msg:
                error_msg = "File format error: The file has inconsistent columns. Please ensure all rows have the same number of columns, or check if the file extension matches its actual format (.csv vs .xlsx)."
            elif "tokenizing" in error_msg.lower():
                error_msg = "File parsing error: Unable to read the file. Please check the file format and try again."

            return StandardResponse.validation_error(
                detail=error_msg,
                errors=[{"field": "file", "message": error_msg}],
                instance=request.path,
            )

        max_comments = int(os.getenv("MAX_COMMENTS_PER_ANALYSIS", "50000"))
        if len(comments) > max_comments:
            return StandardResponse.validation_error(
                detail=f"Too many comments for one analysis (max {max_comments}).",
                errors=[{"field": "file", "message": "Max comments per analysis exceeded."}],
                instance=request.path,
            )

        try:
            assert_english(comments)
        except UnsupportedLanguage as exc:
            return StandardResponse.validation_error(
                detail=str(exc),
                errors=[{"field": "file", "message": str(exc)}],
                instance=request.path,
            )

        company_name = None
        try:
            user_data = analysis_service.get_user_by_id(user_id_str)
            if user_data:
                company_name = user_data.get("company_name")
        except Exception:
            logger.exception("Failed to look up company name for ingest")

        analysis_id = str(uuid.uuid4())
        # Phase 1: Accept force_regenerate flag to override locked taxonomy
        force_regenerate = str(
            _form_data(request).get("force_regenerate")
            or request.query_params.get("force_regenerate")
            or ""
        ).lower() in ("true", "1", "yes")

        task_callable = get_process_feedback_task()
        try:
            task = task_callable.delay(
                comments, company_name, user_id_str, project_id, analysis_id,
                suggested_aspects=None, dimensions=dimensions if dimensions else [],
                force_regenerate=force_regenerate
            )
        except Exception as exc:
            err_msg = str(exc).lower()
            if (
                "6379" in err_msg
                or "refused" in err_msg
                or "redis" in err_msg
                or getattr(exc, "errno", None) == 10061
            ):
                logger.exception("Failed to enqueue ingest: Redis/Celery broker unavailable")
                return StandardResponse.error(
                    title="Service unavailable",
                    detail=(
                        "Analysis requires Redis and a Celery worker. "
                        "Start them and try again."
                    ),
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    error_type="service-unavailable",
                )
            raise

        # Record usage for quota tracking (fails gracefully if quota system unavailable)
        try:
            record_usage(user_id_str, "analysis", organization_id=project_org_id)
        except QuotaExceeded:
            # This should never happen since check_quota already enforced the limit,
            # but if it does (race condition), log it and let the analysis proceed
            # since the Celery task is already running.
            logger.warning(
                "Quota exceeded during record_usage after task was queued "
                "(user_id=%s, org_id=%s). Task will complete but quota overage occurred.",
                user_id_str, project_org_id,
            )
        except Exception:
            # Non-quota failures (DB unavailable, etc.) shouldn't block the response
            # since the analysis task is already running.
            logger.exception("record_usage failed after successful ingest")

        cache = get_cache_service()
        started_at = datetime.now().isoformat()
        try:
            cache.set(f"task_start:{task.id}", started_at, ttl=3600)
            tasks_key = f"tasks:{user_id_str}"
            existing = cache.get(tasks_key, default=[])
            if not isinstance(existing, list):
                existing = []
            existing = [t for t in existing if t.get("task_id") != task.id]
            existing.insert(0, {
                "task_id": task.id,
                "analysis_id": analysis_id,
                "project_id": project_id,
                "file_name": upload.name,
                "started_at": started_at,
                "comment_count": len(comments),
            })
            cache.set(tasks_key, existing[:15], ttl=86400)
        except Exception:
            logger.exception("Failed to record ingest task in cache")

        response = StandardResponse.success(
            data={
                "task_id": task.id,
                "analysis_id": analysis_id,
                "file_name": upload.name,
                "comment_count": len(comments),
                "comments": comments,
                "status": "processing",
                "message": "File ingested and analysis started.",
            },
        )
        response.status_code = status.HTTP_202_ACCEPTED
        return response


# ---------------------------------------------------------------------------
# digest_views
# ---------------------------------------------------------------------------

class DigestPreferenceView:
    """
    GET  — return the current user's weekly digest preference.
    PATCH — update it (body: { "enabled": true/false }).
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = _get_user_account(request.user.id)
        prefs = user.extra or {}
        return StandardResponse.success(
            data={"weekly_digest_enabled": prefs.get("weekly_digest_enabled", True)},
        )

    def patch(self, request):
        enabled = request.data.get("enabled")
        if enabled is None:
            return StandardResponse.validation_error(
                detail="'enabled' field is required.",
            )

        with session_scope() as s:
            user = s.get(UserAccount, request.user.id)
            if user is None:
                raise NotFound("UserAccount matching query does not exist.")
            extra = dict(user.extra or {})
            extra["weekly_digest_enabled"] = bool(enabled)
            user.extra = extra

        return StandardResponse.success(
            data={"weekly_digest_enabled": bool(enabled)},
        )


class DigestPreviewView:
    """
    GET — return the digest payload for the current user (preview, no email sent).
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from feedback_analysis.services.digest_service import gather_user_digest, _week_bounds

        user = _get_user_account(request.user.id)
        since, until = _week_bounds()
        digest = gather_user_digest(user, since, until)
        return StandardResponse.success(data=digest)


class DigestSendNowView:
    """
    POST — immediately send the weekly digest to the current user.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        from feedback_analysis.services.digest_service import (
            gather_user_digest,
            send_digest_email,
            _week_bounds,
        )

        user = _get_user_account(request.user.id)
        since, until = _week_bounds()
        digest = gather_user_digest(user, since, until)

        if not any(digest["totals"].values()):
            return StandardResponse.success(
                data={"sent": False, "reason": "No activity in the last 7 days."},
            )

        ok = send_digest_email(user, digest)
        return StandardResponse.success(
            data={"sent": ok},
        )


# ---------------------------------------------------------------------------
# dimensions_views
# ---------------------------------------------------------------------------

class DimensionDiscoveryView:
    """
    GET /api/feedback/projects/<project_id>/dimensions/

    Returns all available dimensions and their unique values for a project.
    Schema-agnostic: works with any CSV structure (Tickertape, hotels, hospitals, etc.)

    Response format:
    {
      "dimensions": {
        "persona": {
          "type": "categorical",
          "values": ["P1-Fundamental Analyst", "P2-Technical Trader", ...],
          "count": 5
        },
        "platform": {
          "type": "categorical",
          "values": ["Web", "Android", "iOS"],
          "count": 3
        },
        "rating": {
          "type": "numeric",
          "min": 1,
          "max": 5,
          "values": [1, 2, 3, 4, 5]
        }
      },
      "total_analyses": 3,
      "total_comments": 200
    }
    """
    permission_classes = [IsProjectViewer]

    def get(self, request, project_id):
        try:
            # Get all analyses for this project that have dimensions
            with session_scope() as s:
                analyses = [
                    {'dimensions': row.dimensions, 'id': row.id}
                    for row in s.execute(
                        select(Analysis.dimensions, Analysis.id).where(
                            Analysis.project_id == str(project_id),
                            Analysis.type == 'insight',
                        )
                    )
                ]

            # Filter out analyses without dimensions in Python (PostgreSQL array comparison is tricky)
            analyses = [a for a in analyses if a.get('dimensions') and len(a.get('dimensions', [])) > 0]

            if not analyses:
                return StandardResponse.success(
                    data={
                        "dimensions": {},
                        "total_analyses": 0,
                        "total_comments": 0,
                        "message": "No analyses with dimensions found for this project"
                    }
                )

            # Collect all dimension keys and values across all analyses
            dimension_map: Dict[str, Dict[str, Any]] = {}
            total_comments = 0

            for analysis in analyses:
                dimensions_list = analysis.get('dimensions', [])
                if not dimensions_list:
                    continue

                total_comments += len(dimensions_list)

                # Process each comment's dimensions
                for dim_dict in dimensions_list:
                    if not isinstance(dim_dict, dict):
                        continue

                    for key, value in dim_dict.items():
                        if value is None or value == '':
                            continue

                        # Initialize dimension tracking
                        if key not in dimension_map:
                            dimension_map[key] = {
                                'values': set(),
                                'numeric_values': []
                            }

                        # Track unique values
                        dimension_map[key]['values'].add(str(value))

                        # Track numeric values for type detection
                        try:
                            numeric_val = float(value)
                            dimension_map[key]['numeric_values'].append(numeric_val)
                        except (ValueError, TypeError):
                            pass

            # Build response with type detection
            dimensions_response = {}
            for key, data in dimension_map.items():
                values_list = sorted(list(data['values']))

                # Detect if dimension is numeric
                # Check if all unique values can be converted to numbers
                is_numeric = (
                    len(data['numeric_values']) > 0 and
                    len(set(data['numeric_values'])) == len(data['values'])
                )

                if is_numeric:
                    dimensions_response[key] = {
                        'type': 'numeric',
                        'values': [float(v) for v in values_list],
                        'min': min(data['numeric_values']),
                        'max': max(data['numeric_values']),
                        'count': len(values_list)
                    }
                else:
                    dimensions_response[key] = {
                        'type': 'categorical',
                        'values': values_list,
                        'count': len(values_list)
                    }

            return StandardResponse.success(
                data={
                    'dimensions': dimensions_response,
                    'total_analyses': len(analyses),
                    'total_comments': total_comments
                }
            )

        except Exception as e:
            logger.exception("Failed to discover dimensions for project")
            return StandardResponse.error(
                title='Dimension Discovery Failed',
                detail=str(e),
                status_code=500,
                error_type='dimension-discovery-error'
            )


class DimensionQueryView:
    """
    GET /api/feedback/analysis/query/?project_id=<id>&dimensions__<key>=<value>&dimensions__<key>__<op>=<value>

    Query analyses with dimension filters. Schema-agnostic operators:
    - dimensions__platform=Android (exact match)
    - dimensions__rating__gte=4 (greater than or equal)
    - dimensions__rating__lte=2 (less than or equal)
    - dimensions__persona__in=P1,P2 (multiple values)

    Returns matching analyses with their results.
    """
    permission_classes = [IsProjectViewer]

    def get(self, request):
        try:
            project_id = request.GET.get('project_id')
            if not project_id:
                return StandardResponse.validation_error(
                    detail='project_id query parameter is required',
                    errors=[{'field': 'project_id', 'message': 'This field is required'}]
                )

            # Start with base queryset
            base_query = select(Analysis).where(
                Analysis.project_id == str(project_id),
                Analysis.type == 'insight',
            )

            # Parse dimension filters from query params
            dimension_filters = {}
            for param, value in request.GET.items():
                if param.startswith('dimensions__') and param != 'dimensions__':
                    filter_key = param[12:]  # Remove 'dimensions__' prefix
                    dimension_filters[filter_key] = value

            if not dimension_filters:
                # No filters - return all analyses
                with session_scope() as s:
                    analyses = [
                        {'id': row.id, 'created_at': row.created_at, 'result': row.result, 'dimensions': row.dimensions}
                        for row in s.execute(
                            select(Analysis.id, Analysis.created_at, Analysis.result, Analysis.dimensions)
                            .where(Analysis.project_id == str(project_id), Analysis.type == 'insight')
                        )
                    ]
                return StandardResponse.success(
                    data={
                        'analyses': list(analyses),
                        'count': len(analyses),
                        'filters_applied': {}
                    }
                )

            # Apply filters manually (since JSONB querying requires raw SQL or custom logic)
            filtered_results = []
            with session_scope() as s:
                queryset = s.scalars(base_query).all()
            for analysis in queryset:
                if self._matches_filters(analysis.dimensions, dimension_filters):
                    filtered_results.append({
                        'id': analysis.id,
                        'created_at': analysis.created_at.isoformat(),
                        'result': analysis.result,
                        'dimensions_count': len(analysis.dimensions) if analysis.dimensions else 0
                    })

            return StandardResponse.success(
                data={
                    'analyses': filtered_results,
                    'count': len(filtered_results),
                    'filters_applied': dimension_filters
                }
            )

        except Exception as e:
            logger.exception("Failed to query analyses with dimensions")
            return StandardResponse.error(
                title='Dimension Query Failed',
                detail=str(e),
                status_code=500,
                error_type='dimension-query-error'
            )

    def _matches_filters(self, dimensions_list: List[Dict], filters: Dict[str, str]) -> bool:
        """Check if any comment in the analysis matches all filters."""
        if not dimensions_list:
            return False

        for dim_dict in dimensions_list:
            if not isinstance(dim_dict, dict):
                continue

            # Check if this comment matches all filters
            matches_all = True
            for filter_key, filter_value in filters.items():
                # Parse operator from key (e.g., "rating__gte" -> key="rating", op="gte")
                if '__' in filter_key:
                    parts = filter_key.split('__')
                    key = parts[0]
                    op = parts[1] if len(parts) > 1 else 'eq'
                else:
                    key = filter_key
                    op = 'eq'

                dim_value = dim_dict.get(key)
                if dim_value is None:
                    matches_all = False
                    break

                # Apply operator
                if not self._apply_operator(str(dim_value), op, filter_value):
                    matches_all = False
                    break

            # If this comment matches all filters, the analysis matches
            if matches_all:
                return True

        return False

    def _apply_operator(self, value: str, operator: str, target: str) -> bool:
        """Apply comparison operator."""
        try:
            if operator == 'eq':
                return value == target
            elif operator == 'in':
                target_values = target.split(',')
                return value in target_values
            elif operator in ['gte', 'lte', 'gt', 'lt']:
                # Numeric comparison
                val_num = float(value)
                target_num = float(target)
                if operator == 'gte':
                    return val_num >= target_num
                elif operator == 'lte':
                    return val_num <= target_num
                elif operator == 'gt':
                    return val_num > target_num
                elif operator == 'lt':
                    return val_num < target_num
            return False
        except (ValueError, TypeError):
            return False


class DimensionBreakdownView:
    """
    GET /api/feedback/insights/breakdown/?project_id=<id>&analysis_id=<id>&group_by=<dimension>

    Get feature sentiment breakdown segmented by any dimension.
    Schema-agnostic: works with platform, persona, rating, or any other dimension.

    Response format:
    {
      "group_by": "platform",
      "segments": {
        "Android": {
          "features": [...],
          "overall_sentiment": {...},
          "comment_count": 45
        },
        "iOS": {
          "features": [...],
          "overall_sentiment": {...},
          "comment_count": 32
        }
      }
    }
    """
    permission_classes = [IsProjectViewer]

    def get(self, request):
        try:
            project_id = request.GET.get('project_id')
            analysis_id = request.GET.get('analysis_id')
            group_by = request.GET.get('group_by')

            if not all([project_id, analysis_id, group_by]):
                return StandardResponse.validation_error(
                    detail='project_id, analysis_id, and group_by parameters are required',
                    errors=[
                        {'field': 'project_id', 'message': 'This field is required'},
                        {'field': 'analysis_id', 'message': 'This field is required'},
                        {'field': 'group_by', 'message': 'This field is required'}
                    ]
                )

            # Get the analysis
            analysis = _get_single_analysis(
                Analysis.id == str(analysis_id),
                Analysis.project_id == str(project_id),
                Analysis.type == 'insight',
            )
            if analysis is None:
                return StandardResponse.not_found(
                    detail=f'Analysis {analysis_id} not found'
                )

            if not analysis.dimensions:
                return StandardResponse.validation_error(
                    detail='This analysis does not have dimension data',
                    errors=[{'field': 'analysis_id', 'message': 'No dimensions available for this analysis'}]
                )

            # Group comments by dimension value
            segments: Dict[str, List[int]] = {}
            for idx, dim_dict in enumerate(analysis.dimensions):
                if not isinstance(dim_dict, dict):
                    continue

                value = dim_dict.get(group_by)
                if value is not None:
                    value_str = str(value)
                    if value_str not in segments:
                        segments[value_str] = []
                    segments[value_str].append(idx)

            if not segments:
                return StandardResponse.validation_error(
                    detail=f'Dimension "{group_by}" not found in this analysis',
                    errors=[{'field': 'group_by', 'message': f'No data for dimension: {group_by}'}]
                )

            # Build segment breakdowns
            result = analysis.result or {}
            features = result.get('features', [])

            segment_data = {}
            for segment_value, comment_indices in segments.items():
                # Filter features that have comments in this segment
                segment_features = self._filter_features_by_indices(features, comment_indices)

                segment_data[segment_value] = {
                    'comment_count': len(comment_indices),
                    'features': segment_features,
                    'comment_indices': comment_indices[:10]  # Sample for debugging
                }

            return StandardResponse.success(
                data={
                    'group_by': group_by,
                    'segments': segment_data,
                    'total_segments': len(segments)
                }
            )

        except Exception as e:
            logger.exception("Failed to generate dimension breakdown")
            return StandardResponse.error(
                title='Dimension Breakdown Failed',
                detail=str(e),
                status_code=500,
                error_type='dimension-breakdown-error'
            )

    def _filter_features_by_indices(self, features: List[Dict], indices: List[int]) -> List[Dict]:
        """Filter features to only include comments from specified indices."""
        # This is a simplified version - in production you'd need to track
        # which comments map to which features in the analysis result
        # For now, return all features with counts adjusted
        return features[:10]  # Top 10 features per segment


# ---------------------------------------------------------------------------
# filtered_analysis_views
# ---------------------------------------------------------------------------

class FilteredAnalysisView:
    """
    POST /api/feedback/analysis/filtered/

    Body:
    {
        "analysis_id": "insight_xxx",
        "filters": [
            {"key": "platform", "operator": "eq", "value": "Android"},
            {"key": "rating", "operator": "gte", "value": "4"}
        ]
    }

    Returns analysis results filtered by dimensions.
    """
    permission_classes = [IsProjectViewer]

    def post(self, request):
        try:
            analysis_id = request.data.get('analysis_id')
            filters = request.data.get('filters', [])

            if not analysis_id:
                return StandardResponse.validation_error(
                    detail='analysis_id is required',
                    errors=[{'field': 'analysis_id', 'message': 'This field is required'}]
                )

            # Get analysis
            analysis = _get_single_analysis(
                Analysis.id == str(analysis_id),
                Analysis.type == 'insight',
            )
            if analysis is None:
                return StandardResponse.not_found(
                    detail=f'Analysis {analysis_id} not found'
                )

            if not analysis.dimensions or len(analysis.dimensions) == 0:
                return StandardResponse.validation_error(
                    detail='This analysis does not have dimension data',
                    errors=[{'field': 'analysis_id', 'message': 'No dimensions available'}]
                )

            # Filter comments by dimensions
            filtered_indices = []
            for idx, dim_dict in enumerate(analysis.dimensions):
                if not isinstance(dim_dict, dict):
                    continue

                if self._matches_all_filters(dim_dict, filters):
                    filtered_indices.append(idx)

            if len(filtered_indices) == 0:
                return StandardResponse.success(
                    data={
                        'analysis_id': analysis_id,
                        'total_comments': len(analysis.dimensions),
                        'filtered_comments': 0,
                        'filters_applied': len(filters),
                        'message': 'No comments match the applied filters'
                    }
                )

            # Get filtered comments
            comments = analysis.comments or []
            filtered_comments = [comments[i] for i in filtered_indices if i < len(comments)]

            # Recalculate feature sentiments based on filtered comments
            # For now, just return counts - full recalculation would require re-analysis
            result = analysis.result or {}
            features = result.get('features', [])

            # Simple approach: return same features but with filtered comment info
            return StandardResponse.success(
                data={
                    'analysis_id': analysis_id,
                    'total_comments': len(analysis.dimensions),
                    'filtered_comments': len(filtered_indices),
                    'filtered_percentage': round(len(filtered_indices) / len(analysis.dimensions) * 100, 1),
                    'filters_applied': len(filters),
                    'features': features,  # Same features, but note they're from full dataset
                    'note': 'Feature sentiments are from full dataset. Filtered feature calculation requires re-analysis.',
                    'filtered_comment_sample': filtered_comments[:10]  # First 10 for preview
                }
            )

        except Exception as e:
            logger.exception("Failed to filter analysis")
            return StandardResponse.error(
                title='Filtered Analysis Failed',
                detail=str(e),
                status_code=500,
                error_type='filtered-analysis-error'
            )

    def _matches_all_filters(self, dim_dict: Dict, filters: List[Dict]) -> bool:
        """Check if dimension dict matches all filters"""
        for filter_obj in filters:
            key = filter_obj.get('key')
            operator = filter_obj.get('operator', 'eq')
            value = filter_obj.get('value')

            if key not in dim_dict:
                return False

            dim_value = dim_dict[key]
            if dim_value is None:
                return False

            if not self._apply_operator(str(dim_value), operator, value):
                return False

        return True

    def _apply_operator(self, dim_value: str, operator: str, filter_value: Any) -> bool:
        """Apply comparison operator"""
        try:
            if operator == 'eq':
                return dim_value == str(filter_value)
            elif operator == 'in':
                if isinstance(filter_value, list):
                    return dim_value in [str(v) for v in filter_value]
                elif isinstance(filter_value, str):
                    return dim_value in filter_value.split(',')
            elif operator in ['gte', 'lte', 'gt', 'lt']:
                val_num = float(dim_value)
                target_num = float(filter_value)
                if operator == 'gte':
                    return val_num >= target_num
                elif operator == 'lte':
                    return val_num <= target_num
                elif operator == 'gt':
                    return val_num > target_num
                elif operator == 'lt':
                    return val_num < target_num
            return False
        except (ValueError, TypeError):
            return False



# ---------------------------------------------------------------------------
# Route registration (same order as the old urlpatterns)
# ---------------------------------------------------------------------------


class _UserCommentsPermission(BasePermission):
    """GetUserCommentsView.get_permissions: IsProjectViewer for a project-scoped
    request, otherwise the view's IsAdminOrUser."""

    message = None

    def has_permission(self, request, view):
        project_id = request.query_params.get('project_id')
        is_personal_param = request.query_params.get('is_personal')
        explicit_personal = str(is_personal_param).lower() in ('true', '1', 'yes')
        inner = IsProjectViewer() if project_id and not explicit_personal else IsAdminOrUser()
        allowed = inner.has_permission(request, view)
        self.message = getattr(inner, "message", None)
        return allowed


def _req(view_cls=None, *, permissions=None, throttles=None):
    """Request dependency built from a view's old permission/throttle classes."""
    if permissions is None:
        permissions = [p for p in getattr(view_cls, "permission_classes", []) if p is not IsAuthenticated]
    return Depends(api_request(permissions=permissions, throttles=throttles))


def _upload_throttles():
    from apis.core.throttling import UploadRateThrottle
    return [UploadRateThrottle]


# --- /api/feedback/ (feedback_analysis/urls.py) -----------------------------

@router.get("/analysis/{analysis_id}/")
def analysis_by_id(analysis_id: str, request: ApiRequest = _req(AnalysisByIdView)):
    return AnalysisByIdView().get(request, analysis_id)


@router.delete("/analysis/{analysis_id}/")
def analysis_delete(analysis_id: str, request: ApiRequest = _req(AnalysisByIdView)):
    return AnalysisByIdView().delete(request, analysis_id)


@router.post("/analysis/{analysis_id}/rename/")
def analysis_rename(analysis_id: str, request: ApiRequest = _req(AnalysisRenameView)):
    return AnalysisRenameView().post(request, analysis_id)


@router.post("/keywords/update/")
def update_keywords(request: ApiRequest = _req(UpdateKeywordsView)):
    return UpdateKeywordsView().post(request)


@router.get("/insights/")
def insights_list(request: ApiRequest = _req(InsightsListView)):
    return InsightsListView().get(request)


# Specific insights/* routes MUST come before the '{insight_id}' catch-all,
# otherwise 'breakdown'/'type' get captured as an insight id and 404.
@router.get("/insights/breakdown/")
def dimension_breakdown(request: ApiRequest = _req(DimensionBreakdownView)):
    return DimensionBreakdownView().get(request)


@router.get("/insights/type/{analysis_type}/")
def insights_by_type(analysis_type: str, request: ApiRequest = _req(InsightsByTypeView)):
    return InsightsByTypeView().get(request, analysis_type)


@router.get("/insights/{insight_id}/")
def insight_detail(insight_id: str, request: ApiRequest = _req(InsightDetailView)):
    return InsightDetailView().get(request, insight_id)


@router.get("/history/")
def analysis_history(request: ApiRequest = _req(AnalysisHistoryView)):
    return AnalysisHistoryView().get(request)


@router.get("/history/list/")
def analysis_history_list(request: ApiRequest = _req(AnalysisHistoryListView)):
    return AnalysisHistoryListView().get(request)


@router.get("/history/quarter/")
def analysis_by_quarter(request: ApiRequest = _req(AnalysisByQuarterView)):
    return AnalysisByQuarterView().get(request)


@router.get("/history/cumulative/")
def cumulative_analysis(request: ApiRequest = _req(CumulativeAnalysisView)):
    return CumulativeAnalysisView().get(request)


@router.get("/history/compare/")
def analysis_comparison(request: ApiRequest = _req(AnalysisComparisonView)):
    return AnalysisComparisonView().get(request)


@router.get("/digest/preferences/")
def digest_preferences_get(request: ApiRequest = _req(DigestPreferenceView)):
    return DigestPreferenceView().get(request)


@router.patch("/digest/preferences/")
def digest_preferences_patch(request: ApiRequest = _req(DigestPreferenceView)):
    return DigestPreferenceView().patch(request)


@router.get("/digest/preview/")
def digest_preview(request: ApiRequest = _req(DigestPreviewView)):
    return DigestPreviewView().get(request)


@router.post("/digest/send-now/")
def digest_send_now(request: ApiRequest = _req(DigestSendNowView)):
    return DigestSendNowView().post(request)


@router.get("/projects/{project_id}/dimensions/")
def dimension_discovery(project_id: str, request: ApiRequest = _req(DimensionDiscoveryView)):
    return DimensionDiscoveryView().get(request, project_id)


@router.get("/analysis/query/")
def dimension_query(request: ApiRequest = _req(DimensionQueryView)):
    # Shadowed for GET (as it was in Django): 'analysis/{analysis_id}/' is registered first.
    return DimensionQueryView().get(request)


@router.post("/analysis/filtered/")
def filtered_analysis(request: ApiRequest = _req(FilteredAnalysisView)):
    return FilteredAnalysisView().post(request)


# --- /api/insights/ (feedback_analysis entries of apis/insights_urls.py) ----

@insights_router.post("/analyze/")
def insights_analyze(request: ApiRequest = _req(AnalyzeCommentsView, throttles=[])):
    # AnalyzeCommentsView.get_throttles() returned [] (throttling disabled).
    return AnalyzeCommentsView().post(request)


@insights_router.get("/task-status/{task_id}/")
def insights_task_status(task_id: str, request: ApiRequest = _req(TaskStatusView)):
    return TaskStatusView().get(request, task_id)


@insights_router.post("/task-cancel/{task_id}/")
def insights_task_cancel(task_id: str, request: ApiRequest = _req(TaskCancelView)):
    return TaskCancelView().post(request, task_id)


@insights_router.post("/analyses/{analysis_id}/retrigger/")
def insights_analysis_retrigger(analysis_id: str, request: ApiRequest = _req(RetriggerAnalysisView)):
    return RetriggerAnalysisView().post(request, analysis_id)


@insights_router.get("/tasks/")
def insights_tasks(request: ApiRequest = _req(TaskListView)):
    return TaskListView().get(request)


@insights_router.get("/comments/")
def insights_comments(request: ApiRequest = _req(permissions=[_UserCommentsPermission])):
    return GetUserCommentsView().get(request)


@insights_router.post("/upload/")
def insights_upload(request: ApiRequest = _req(FeedbackFileUploadView, throttles=_upload_throttles())):
    return FeedbackFileUploadView().post(request)


@insights_router.post("/ingest/")
def insights_ingest(request: ApiRequest = _req(FeedbackFileIngestView, throttles=[])):
    # FeedbackFileIngestView.get_throttles() returned [] (throttling disabled).
    return FeedbackFileIngestView().post(request)


@insights_router.delete("/user-stories/delete-items/")
def insights_user_stories_bulk_delete(request: ApiRequest = _req(UserStoryBulkDeleteView)):
    return UserStoryBulkDeleteView().delete(request)


@insights_router.get("/user-stories/all/")
def insights_user_stories_all(request: ApiRequest = _req(UserStoriesView)):
    return UserStoriesView().get(request)


@insights_router.delete("/user-stories/{user_story_id}/delete/")
def insights_user_story_delete(user_story_id: str, request: ApiRequest = _req(UserStoryDeleteView)):
    return UserStoryDeleteView().delete(request, user_story_id)


@insights_router.put("/user-stories/{user_story_id}/")
def insights_user_story_update(user_story_id: str, request: ApiRequest = _req(UserStoryUpdateView)):
    return UserStoryUpdateView().put(request, user_story_id)


@insights_router.get("/user-stories/")
def insights_user_stories(request: ApiRequest = _req(UserStoriesView)):
    return UserStoriesView().get(request)


@insights_router.post("/review/update/")
def insights_review_update(request: ApiRequest = _req(InsightReviewUpdateView)):
    return InsightReviewUpdateView().post(request)


@insights_router.get("/review/")
def insights_review(request: ApiRequest = _req(InsightReviewListView)):
    return InsightReviewListView().get(request)


@insights_router.post("/rules/apply/")
def insights_rules_apply(request: ApiRequest = _req(InsightRulesApplyView)):
    return InsightRulesApplyView().post(request)


@insights_router.get("/rules/")
def insights_rules_get(request: ApiRequest = _req(InsightRulesView)):
    return InsightRulesView().get(request)


@insights_router.post("/rules/")
def insights_rules_post(request: ApiRequest = _req(InsightRulesView)):
    return InsightRulesView().post(request)


@insights_router.get("/ingestion/schedule/")
def insights_ingestion_schedule_get(request: ApiRequest = _req(permissions=[IsProjectViewer])):
    return IngestionScheduleView().get(request)


@insights_router.post("/ingestion/schedule/")
def insights_ingestion_schedule_post(request: ApiRequest = _req(permissions=[IsProjectEditor])):
    return IngestionScheduleView().post(request)


@insights_router.post("/ingestion/run-now/")
def insights_ingestion_run_now(request: ApiRequest = _req(IngestionRunNowView)):
    return IngestionRunNowView().post(request)
