"""
Integrations API (mounted at /api/integrations).

Ported from the Django ``integrations/urls.py`` + ``integrations/views/*``.
The view bodies are kept as plain functions / classes below; the FastAPI
routes at the bottom of this module are registered in the same order as the
old ``urlpatterns`` and delegate to them.
"""

import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from apis.config import settings
from apis.core.error_handlers import handle_service_errors
from apis.core.request import ApiRequest, api_request
from apis.core.response import StandardResponse
from apis.db import session_scope
from apis.infrastructure.cache_service import get_cache_service
from apis.infrastructure.storage_service import storage_service
from authentication.permissions import IsProjectAdmin, IsProjectEditor, IsProjectViewer

from .models import IntegrationAccount, Project
from .services import (
    get_asana_service,
    get_integration_service,
    get_organization_service,
    get_project_service,
)
from .services.slack_service import get_slack_service
from .services.source_service import get_source_service

logger = logging.getLogger(__name__)

router = APIRouter()


def _get_active_organization_id(request):
    profile = getattr(request.user, "profile", {}) or {}
    if isinstance(profile, dict):
        return profile.get("active_organization_id")
    return None


# ----------------------------------------------------------------------
# integration_views (was integrations/views/integration_views.py)
# ----------------------------------------------------------------------
def _get_account_organization_id(account_id):
    with session_scope() as s:
        record = s.execute(
            select(IntegrationAccount.organization_id).where(IntegrationAccount.id == account_id)
        ).first()
    if not record:
        return None
    organization_id = record[0]
    return str(organization_id) if organization_id else None


@handle_service_errors
def get_integration_accounts(request):
    """Get all integration accounts for the authenticated user."""
    user_id = request.user.id
    organization_id = _get_active_organization_id(request)
    logger.debug("Getting integration accounts", extra={"user_id": user_id})

    if not organization_id:
        return StandardResponse.success(
            data={'accounts': []},
            message="Integration accounts retrieved successfully"
        )

    integration_service = get_integration_service()
    accounts = integration_service.get_integration_accounts_by_user(user_id, organization_id=organization_id)

    return StandardResponse.success(
        data={'accounts': accounts},
        message="Integration accounts retrieved successfully"
    )


@handle_service_errors
def create_azure_integration(request):
    """
    Azure DevOps integration endpoint (POST only).
    - action=fetch_projects in body: Fetch Azure DevOps projects
    - create_integration=true in body: Create integration account
    - Default (POST without flags): Fetch projects
    """
    organization = request.data.get('organization', '').strip()
    pat_token = request.data.get('pat_token', '').strip()
    organization_id = _get_active_organization_id(request)

    if not organization_id or not organization or not pat_token:
        return StandardResponse.validation_error(
            detail='Active organization, organization, and PAT token are required',
            errors=[
                {"field": "organization_id", "message": "Active organization is required."} if not organization_id else None,
                {"field": "organization", "message": "This field is required."} if not organization else None,
                {"field": "pat_token", "message": "This field is required."} if not pat_token else None
            ],
            instance=request.path
        )
    
    # Check if this is a request to fetch projects
    # Default behavior: GET fetches projects, POST with only credentials fetches projects
    # To create integration via POST, pass create_integration=true
    create_integration = (
        request.data.get('create_integration') == 'true' or
        request.data.get('create_integration') is True
    )
    
    fetch_projects = (
        request.data.get('action') == 'fetch_projects' or
        not create_integration
    )
    
    # If fetching projects (GET or POST without create_integration flag)
    if fetch_projects:
        try:
            integration_service = get_integration_service()
            projects = integration_service.get_external_projects(
                request.user.id,
                "azure",
                organization_id=organization_id,
                organization=organization,
                pat_token=pat_token,
            )
            
            return StandardResponse.success(
                data={
                    'projects': projects,
                    'organization': organization
                },
                message='Azure DevOps projects retrieved successfully'
            )
        except Exception as e:
            return StandardResponse.error(
                title="Failed to fetch projects",
                detail=str(e),
                status_code=400,
                error_type="project-fetch-failed",
                instance=request.path
            )
    
    # If POST request without fetch_projects flag, create integration account
    user_id = request.user.id
    
    try:
        integration_service = get_integration_service()
        account = integration_service.create_azure_integration(user_id, organization_id, organization, pat_token)
        
        return StandardResponse.created(
            data={'account': account},
            message='Azure DevOps integration configured successfully'
        )
        
    except ValueError as e:
        return StandardResponse.error(
            title="Connection test failed",
            detail=str(e),
            status_code=400,
            error_type="connection-test-failed",
            instance=request.path
        )


@handle_service_errors
def create_jira_integration(request):
    """Create Jira integration account."""
    user_id = request.user.id
    organization_id = _get_active_organization_id(request)
    data = request.data
    
    domain = data.get('domain', '').strip()
    email = data.get('email', '').strip()
    api_token = data.get('api_token', '').strip()
    
    if not organization_id or not domain or not email or not api_token:
        return StandardResponse.validation_error(
            detail='Active organization, domain, email, and API token are required',
            errors=[
                {"field": "organization_id", "message": "Active organization is required."} if not organization_id else None,
                {"field": "domain", "message": "This field is required."} if not domain else None,
                {"field": "email", "message": "This field is required."} if not email else None,
                {"field": "api_token", "message": "This field is required."} if not api_token else None
            ],
            instance=request.path
        )
    
    try:
        integration_service = get_integration_service()
        account = integration_service.create_jira_integration(user_id, organization_id, domain, email, api_token)
        
        return StandardResponse.created(
            data={'account': account},
            message='Jira integration configured successfully'
        )
        
    except ValueError as e:
        return StandardResponse.error(
            title="Connection test failed",
            detail=str(e),
            status_code=400,
            error_type="connection-test-failed",
            instance=request.path
        )


@handle_service_errors
def create_asana_integration(request):
    """Create Asana integration account via PAT."""
    user_id = request.user.id
    organization_id = _get_active_organization_id(request)
    data = request.data

    pat_token = data.get('pat_token', '').strip()
    workspace_gid = data.get('workspace_gid', '').strip()
    workspace_name = data.get('workspace_name', '').strip()

    if not organization_id or not pat_token or not workspace_gid:
        return StandardResponse.validation_error(
            detail='Active organization, PAT token, and workspace GID are required',
            errors=[
                {"field": "organization_id", "message": "Active organization is required."} if not organization_id else None,
                {"field": "pat_token", "message": "This field is required."} if not pat_token else None,
                {"field": "workspace_gid", "message": "This field is required."} if not workspace_gid else None,
            ],
            instance=request.path,
        )

    try:
        integration_service = get_integration_service()
        account = integration_service.create_asana_integration(
            user_id, organization_id, pat_token, workspace_gid, workspace_name,
        )
        return StandardResponse.created(
            data={'account': account},
            message='Asana integration configured successfully',
        )
    except ValueError as e:
        return StandardResponse.error(
            title="Connection test failed",
            detail=str(e),
            status_code=400,
            error_type="connection-test-failed",
            instance=request.path,
        )


@handle_service_errors
def create_linear_integration(request):
    """Create Linear integration account via personal API key."""
    user_id = request.user.id
    organization_id = _get_active_organization_id(request)
    data = request.data

    api_key = data.get('api_key', '').strip()
    workspace_name = data.get('workspace_name', '').strip()

    if not organization_id or not api_key:
        return StandardResponse.validation_error(
            detail='Active organization and API key are required',
            errors=[
                {"field": "organization_id", "message": "Active organization is required."} if not organization_id else None,
                {"field": "api_key", "message": "This field is required."} if not api_key else None,
            ],
            instance=request.path,
        )

    try:
        integration_service = get_integration_service()
        account = integration_service.create_linear_integration(
            user_id, organization_id, api_key, workspace_name,
        )
        return StandardResponse.created(
            data={'account': account},
            message='Linear integration configured successfully',
        )
    except ValueError as e:
        return StandardResponse.error(
            title="Connection test failed",
            detail=str(e),
            status_code=400,
            error_type="connection-test-failed",
            instance=request.path,
        )


@handle_service_errors
def test_integration_connection(request, account_id):
    """Test connection for an existing integration account."""
    user_id = request.user.id
    organization_id = _get_account_organization_id(account_id)

    if not organization_id:
        return StandardResponse.not_found(
            detail='Integration account not found',
            instance=request.path
        )

    try:
        integration_service = get_integration_service()
        test_result = integration_service.test_integration_connection(user_id, account_id, organization_id=organization_id)
        
        if test_result['success']:
            return StandardResponse.success(
                data=test_result,
                message='Connection test successful'
            )
        else:
            return StandardResponse.error(
                title="Connection test failed",
                detail=test_result.get('error', 'Connection test failed'),
                status_code=400,
                error_type="connection-test-failed",
                instance=request.path
            )
            
    except ValueError as e:
        return StandardResponse.not_found(
            detail=str(e),
            instance=request.path
        )


@handle_service_errors
def delete_integration_account(request, account_id):
    """Delete an integration account."""
    user_id = request.user.id
    organization_id = _get_account_organization_id(account_id)

    if not organization_id:
        return StandardResponse.not_found(
            detail='Integration account not found',
            instance=request.path
        )

    integration_service = get_integration_service()
    success = integration_service.delete_integration_account(user_id, account_id, organization_id=organization_id)

    if success:
        return StandardResponse.success(
            data={},
            message='Integration account deleted successfully'
        )
    else:
        return StandardResponse.not_found(
            detail='Integration account not found',
            instance=request.path
        )


# ----------------------------------------------------------------------
# project_views (was integrations/views/project_views.py)
# ----------------------------------------------------------------------
class ProjectCreateView:

    @handle_service_errors
    def get(self, request):
        """Get all projects for the authenticated user."""
        user_id = getattr(request.user, 'id', None)
        organization_id = _get_active_organization_id(request)
        if not user_id:
            return StandardResponse.unauthorized(
                detail="Authentication required",
                instance=request.path
            )
        if not organization_id:
            return StandardResponse.validation_error(
                detail="Active organization context is required.",
                instance=request.path
            )
        
        # Use project service to get projects
        project_service = get_project_service()
        projects = project_service.get_projects_by_user(user_id, organization_id=organization_id)
        
        return StandardResponse.success(
            data={'projects': projects, 'count': len(projects)},
            message="Projects retrieved successfully"
        )

    @handle_service_errors
    def post(self, request):
        user_id = getattr(request.user, 'id', None)
        organization_id = _get_active_organization_id(request)
        project_name = request.data.get('project_name')
        description = request.data.get('description', '')
        platform = request.data.get('platform', 'standalone')
        external_project_id = request.data.get('external_project_id')
        integration_account_id = request.data.get('integration_account_id')

        if not user_id or not organization_id or not project_name:
            return StandardResponse.validation_error(
                detail="Authenticated user, active organization, and project_name are required",
                errors=[
                    {"field": "user_id", "message": "Authentication required."} if not user_id else None,
                    {"field": "organization_id", "message": "Active organization is required."} if not organization_id else None,
                    {"field": "project_name", "message": "This field is required."} if not project_name else None
                ],
                instance=request.path
            )

        # Create external links if importing from external platform
        external_links = []
        if platform != 'standalone' and external_project_id:
            platform_to_provider = {
                'azure_devops': 'azure',
                'jira': 'jira',
                'asana': 'asana',
                'linear': 'linear',
            }
            provider = platform_to_provider.get(platform)
            if not provider:
                return StandardResponse.validation_error(
                    detail=f'Unsupported platform: {platform}',
                    errors=[{"field": "platform", "message": f"'{platform}' is not a supported platform."}],
                    instance=request.path,
                )
            external_url = request.data.get('external_url', '')
            if provider == 'jira':
                external_key = request.data.get('jira_project_key')
            elif provider == 'linear':
                external_key = request.data.get('linear_team_key')
            else:
                external_key = None

            external_links.append({
                'provider': provider,
                'integrationAccountId': integration_account_id or 'legacy',
                'externalId': external_project_id,
                'externalKey': external_key,
                'url': external_url,
                'status': 'ok',
                'lastSyncedAt': None,
                'syncMetadata': {}
            })

        # Create project using project service
        project_service = get_project_service()
        project_data = {
            'userId': user_id,
            'organizationId': organization_id,
            'name': project_name.strip(),
            'description': description or "",
            'externalLinks': external_links
        }
        
        try:
            project = project_service.create_project(project_data)
            
            return StandardResponse.created(
                data=project,
                message="Project created successfully",
                instance=f"/api/integrations/projects/{project.get('id')}"
            )
            
        except ValueError as e:
            if "already imported" in str(e):
                return StandardResponse.error(
                    title="Conflict",
                    detail=str(e),
                    status_code=409,
                    error_type="duplicate-project",
                    instance=request.path
                )
            else:
                return StandardResponse.validation_error(
                    detail=str(e),
                    instance=request.path
                )


class ProjectListView:

    @handle_service_errors
    def get(self, request):
        user_id = getattr(request.user, 'id', None)
        organization_id = _get_active_organization_id(request)
        if not user_id:
            return StandardResponse.unauthorized(
                detail="Authentication required",
                instance=request.path
            )
        if not organization_id:
            return StandardResponse.validation_error(
                detail="Active organization context is required.",
                instance=request.path
            )
        
        # Use project service to get projects
        project_service = get_project_service()
        projects = project_service.get_projects_by_user(user_id, organization_id=organization_id)
        
        return StandardResponse.success(
            data={'projects': projects, 'count': len(projects)},
            message="Projects retrieved successfully"
        )


class ProjectDetailView:

    # GET: IsProjectViewer; DELETE / PATCH: IsProjectAdmin (see the routes below).

    @handle_service_errors
    def get(self, request, project_id: str):
        user_id = getattr(request.user, 'id', None)
        if not user_id:
            return StandardResponse.unauthorized(
                detail="Authentication required",
                instance=request.path
            )
        
        # Use project service to get project
        project_service = get_project_service()
        project = project_service.get_project(project_id, user_id)
        
        if not project:
            return StandardResponse.not_found(
                detail=f"Project with ID '{project_id}' was not found",
                instance=request.path
            )
            
        return StandardResponse.success(
            data=project,
            message="Project retrieved successfully"
        )

    @handle_service_errors
    def delete(self, request, project_id: str):
        """Delete a project."""
        user_id = getattr(request.user, 'id', None)
        if not user_id:
            return StandardResponse.unauthorized(
                detail="Authentication required",
                instance=request.path
            )
        
        # Delete the project using the project service
        project_service = get_project_service()
        success = project_service.delete_project(project_id, user_id)
        
        if success:
            return StandardResponse.success(
                data={},
                message='Project deleted successfully'
            )
        else:
            return StandardResponse.not_found(
                detail='Project not found or you do not have permission to delete it',
                instance=request.path
            )

    @handle_service_errors
    def patch(self, request, project_id: str):
        user_id = getattr(request.user, 'id', None)
        if not user_id:
            return StandardResponse.unauthorized(
                detail="Authentication required",
                instance=request.path
            )

        project_service = get_project_service()
        update_data = {}

        if 'project_name' in request.data:
            update_data['name'] = (request.data.get('project_name') or '').strip()
        if 'description' in request.data:
            update_data['description'] = request.data.get('description') or ""
        if 'status' in request.data:
            update_data['status'] = request.data.get('status')
        if 'externalLinks' in request.data:
            update_data['externalLinks'] = request.data.get('externalLinks') or []

        if not update_data:
            return StandardResponse.validation_error(
                detail="At least one updatable field is required.",
                instance=request.path
            )

        project = project_service.update_project(project_id, user_id, update_data)
        return StandardResponse.success(
            data=project,
            message="Project updated successfully"
        )


class ProjectMarkViewedView:

    @handle_service_errors
    def post(self, request, project_id: str):
        """Record that the authenticated user just opened this project.

        Used to order the projects list by most-recently-viewed. The frontend
        calls this fire-and-forget on navigation, so it stays lightweight.
        """
        user_id = getattr(request.user, 'id', None)
        if not user_id:
            return StandardResponse.unauthorized(
                detail="Authentication required",
                instance=request.path
            )

        project_service = get_project_service()
        marked = project_service.mark_project_viewed(project_id, user_id)

        if not marked:
            return StandardResponse.not_found(
                detail=f"Project with ID '{project_id}' was not found",
                instance=request.path
            )

        return StandardResponse.success(
            data={'projectId': project_id},
            message="Project view recorded"
        )


class LatestAnalysisView:

    @handle_service_errors
    def get(self, request, project_id: str):
        # Use the project_id as-is since projects are created with UUID only (no prefix)
        stored_project_id = project_id

        # Get services
        from feedback_analysis.services import get_analysis_service
        from work_items.services import get_devops_service

        analysis_service = get_analysis_service()
        devops_service = get_devops_service()

        logger.debug("Getting latest analysis", extra={"project_id": project_id, "user_id": getattr(request.user, 'id', None)})

        # Get the latest comment analysis using analysis service
        latest_analysis = analysis_service.get_latest_analysis_for_project(stored_project_id)
        logger.debug("Latest analysis lookup completed", extra={"found": latest_analysis is not None, "analysis_id": latest_analysis.get('id') if latest_analysis else None})

        # Get the latest user story collection (work items) using work items service
        latest_user_stories = devops_service.get_work_items_by_project(stored_project_id)
        logger.debug("Work items lookup completed", extra={"count": len(latest_user_stories) if isinstance(latest_user_stories, list) else (1 if latest_user_stories else 0)})

        if not latest_analysis:
            return StandardResponse.success(
                data={'exists': False},
                message="No analysis found for this project"
            )

        # Get user ID for submission status lookup
        user_id = request.user.id if hasattr(request, 'user') and request.user.is_authenticated else None

        # Combine the data
        response_data = {
            'exists': True,
            'analysis': latest_analysis
        }

        # Add user stories if available
        if latest_user_stories:
            # Get the most recent user story collection
            latest_stories = latest_user_stories[0] if isinstance(latest_user_stories, list) else latest_user_stories

            logger.debug("Enriching work items")
            # Get submission status for work items
            work_items_with_submission_status = self._enrich_work_items_with_submission_status(
                latest_stories.get('work_items', []),
                user_id,
                stored_project_id
            )

            response_data['analysis']['userStories'] = {
                'work_items': work_items_with_submission_status,
                'work_items_by_feature': self._group_work_items_by_feature(work_items_with_submission_status),
                'summary': latest_stories.get('summary', {}),
                'process_template': latest_stories.get('process_template', 'Agile'),
                'generated_at': latest_stories.get('generated_at'),
                'comments_count': latest_stories.get('comments_count', 0)
            }
        else:
            response_data['analysis']['userStories'] = None

        # Add comments data using analysis service
        if user_id:
            try:
                logger.debug("Fetching user data", extra={"project_id": stored_project_id, "user_id": user_id})
                user_data = analysis_service.get_user_data_by_project(str(user_id), stored_project_id)
                if user_data:
                    response_data['analysis']['comments'] = {
                        'comments': user_data.get('feedback', []),
                        'comments_count': len(user_data.get('feedback', [])),
                        'file_name': user_data.get('file_name'),
                        'upload_date': user_data.get('uploaded_date')
                    }
                else:
                    response_data['analysis']['comments'] = None
            except Exception as e:
                logger.exception("Failed to fetch comments")
                response_data['analysis']['comments'] = None

        logger.debug("Returning latest analysis", extra={"project_id": project_id})
        return StandardResponse.success(
            data=response_data,
            message="Latest analysis retrieved successfully"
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
                logger.debug("Work item is submitted", extra={"work_item_id": item.get('id'), "submitted_to": item.get('submitted_to'), "submitted_at": item.get('submitted_at')})
        return work_items


class ProjectTrendsView:

    @handle_service_errors
    def get(self, request, project_id: str):
        limit = int(request.query_params.get("limit", 20))
        from feedback_analysis.services import get_trend_service
        trend_service = get_trend_service()
        data = trend_service.get_project_trends(project_id, limit=limit)
        return StandardResponse.success(data=data, message="Project trends retrieved successfully")


class ProjectAspectTrendView:

    @handle_service_errors
    def get(self, request, project_id: str, aspect_key: str):
        limit = int(request.query_params.get("limit", 20))
        from feedback_analysis.services import get_trend_service
        trend_service = get_trend_service()
        data = trend_service.get_aspect_trend(project_id, aspect_key, limit=limit)
        return StandardResponse.success(data=data, message="Aspect trend retrieved successfully")


class ProjectRolesView:

    @handle_service_errors
    def get(self, request, project_id: str):
        project = storage_service.get_project_by_id_any(project_id)
        if not project:
            return StandardResponse.not_found(
                detail=f"Project with ID '{project_id}' was not found",
                instance=request.path
            )

        owner_id = project.get("owner_user_id") or project.get("userId")
        roles = storage_service.get_project_roles_for_project(project_id)
        role_entries = []

        if owner_id:
            role_entries.append({
                "user_id": str(owner_id),
                "role": "owner",
                "is_owner": True
            })

        for role in roles:
            user_id = role.get("userId")
            if not user_id or str(user_id) == str(owner_id):
                continue
            role_entries.append({
                "user_id": str(user_id),
                "role": role.get("role"),
                "is_owner": False,
                "updated_at": role.get("updatedAt")
            })

        current_user_id = getattr(request.user, "id", None)
        current_role = "owner" if current_user_id and owner_id and str(current_user_id) == str(owner_id) else None
        if current_role is None and current_user_id:
            membership = get_organization_service().get_membership(project.get("organizationId"), str(current_user_id))
            if membership and membership.get("role") in ("owner", "admin"):
                current_role = membership.get("role")
            else:
                role_doc = storage_service.get_project_role_for_user(project_id, str(current_user_id))
                current_role = role_doc.get("role") if isinstance(role_doc, dict) else role_doc

        return StandardResponse.success(
            data={
                "project_id": project_id,
                "roles": role_entries,
                "current_user_role": current_role
            },
            message="Project roles retrieved successfully"
        )

    @handle_service_errors
    def post(self, request, project_id: str):
        user_id = request.data.get("user_id")
        role = request.data.get("role")

        if not user_id or role not in ("viewer", "editor", "admin"):
            return StandardResponse.validation_error(
                detail="user_id and a valid role (viewer/editor/admin) are required.",
                instance=request.path
            )

        project = storage_service.get_project_by_id_any(project_id)
        if not project:
            return StandardResponse.not_found(
                detail=f"Project with ID '{project_id}' was not found",
                instance=request.path
            )

        owner_id = project.get("owner_user_id") or project.get("userId")
        if owner_id and str(owner_id) == str(user_id):
            return StandardResponse.validation_error(
                detail="Owner role cannot be modified.",
                instance=request.path
            )

        project_org_id = project.get("organizationId")
        if not project_org_id:
            return StandardResponse.validation_error(
                detail="Project is missing organization context.",
                instance=request.path
            )


        membership = get_organization_service().get_membership(str(project_org_id), str(user_id))
        if not membership:
            return StandardResponse.validation_error(
                detail="Project roles can only be granted to members of this workspace.",
                instance=request.path
            )

        actor_id = getattr(request.user, "id", None)
        saved = storage_service.upsert_project_role(project_id, str(user_id), role, actor_id=str(actor_id) if actor_id else None)
        if not saved:
            return StandardResponse.internal_server_error(
                detail="Failed to save project role.",
                instance=request.path
            )

        return StandardResponse.success(
            data=saved,
            message="Project role updated successfully"
        )

    @handle_service_errors
    def delete(self, request, project_id: str):
        user_id = request.data.get("user_id") or request.query_params.get("user_id")
        if not user_id:
            return StandardResponse.validation_error(
                detail="user_id is required.",
                instance=request.path
            )

        project = storage_service.get_project_by_id_any(project_id)
        if not project:
            return StandardResponse.not_found(
                detail=f"Project with ID '{project_id}' was not found",
                instance=request.path
            )

        owner_id = project.get("owner_user_id") or project.get("userId")
        if owner_id and str(owner_id) == str(user_id):
            return StandardResponse.validation_error(
                detail="Owner role cannot be removed.",
                instance=request.path
            )

        if not storage_service.delete_project_role(project_id, str(user_id)):
            return StandardResponse.not_found(
                detail="Project role not found.",
                instance=request.path
            )

        return StandardResponse.success(
            data={},
            message="Project role removed successfully"
        )


# ----------------------------------------------------------------------
# external_views (was integrations/views/external_views.py)
# ----------------------------------------------------------------------
def _require_org_admin(request, organization_id):
    """Reject non-admin users. Returns a forbidden response, or None if allowed.

    organization_id=None is treated as a hard reject: these endpoints
    forward customer-supplied PATs to third parties, so a caller with
    no active org context has no business hitting them.
    """
    if not organization_id:
        return StandardResponse.forbidden(
            detail='An active workspace is required to call this endpoint.',
            instance=request.path,
        )
    membership = get_organization_service().get_membership(organization_id, str(request.user.id))
    if not membership or membership.get('role') not in ('owner', 'admin'):
        return StandardResponse.forbidden(
            detail='Only workspace owners or admins can perform this action.',
            instance=request.path,
        )
    return None


@handle_service_errors
def get_azure_projects(request):
    """Get Azure DevOps projects directly from Azure API (for config page)."""
    organization = request.data.get('organization')
    pat_token = request.data.get('pat_token')
    organization_id = _get_active_organization_id(request)

    forbidden = _require_org_admin(request, organization_id)
    if forbidden is not None:
        return forbidden

    if not organization or not pat_token:
        return StandardResponse.validation_error(
            detail='Organization and PAT token are required',
            errors=[
                {"field": "organization", "message": "This field is required."} if not organization else None,
                {"field": "pat_token", "message": "This field is required."} if not pat_token else None
            ],
            instance=request.path
        )
    
    integration_service = get_integration_service()
    projects = integration_service.get_external_projects(
        request.user.id,
        "azure",
        organization_id=organization_id,
        organization=organization,
        pat_token=pat_token,
    )
    
    return StandardResponse.success(
        data={
            'projects': projects,
            'organization': organization
        },
        message='Azure DevOps projects retrieved successfully'
    )


@handle_service_errors
def get_jira_projects(request):
    """Get Jira projects directly from Jira API (for config page)."""
    domain = request.data.get('domain')
    email = request.data.get('email')
    api_token = request.data.get('api_token')
    organization_id = _get_active_organization_id(request)

    forbidden = _require_org_admin(request, organization_id)
    if forbidden is not None:
        return forbidden

    if not domain or not email or not api_token:
        return StandardResponse.validation_error(
            detail='Domain, email, and API token are required',
            errors=[
                {"field": "domain", "message": "This field is required."} if not domain else None,
                {"field": "email", "message": "This field is required."} if not email else None,
                {"field": "api_token", "message": "This field is required."} if not api_token else None
            ],
            instance=request.path
        )
    
    integration_service = get_integration_service()
    projects = integration_service.get_external_projects(
        request.user.id,
        "jira",
        organization_id=organization_id,
        domain=domain,
        email=email,
        api_token=api_token,
    )
    
    return StandardResponse.success(
        data={
            'projects': projects,
            'domain': domain
        },
        message='Jira projects retrieved successfully'
    )


@handle_service_errors
def get_asana_workspaces(request):
    """List Asana workspaces visible to the supplied PAT (for config page)."""
    pat_token = request.data.get('pat_token')
    organization_id = _get_active_organization_id(request)

    forbidden = _require_org_admin(request, organization_id)
    if forbidden is not None:
        return forbidden

    if not pat_token:
        return StandardResponse.validation_error(
            detail='PAT token is required',
            errors=[{"field": "pat_token", "message": "This field is required."}],
            instance=request.path,
        )

    integration_service = get_integration_service()
    workspaces = integration_service.external_api_service.fetch_asana_workspaces(pat_token)

    return StandardResponse.success(
        data={'workspaces': workspaces},
        message='Asana workspaces retrieved successfully',
    )


@handle_service_errors
def get_asana_projects(request):
    """List Asana projects in a workspace (for config page)."""
    pat_token = request.data.get('pat_token')
    workspace_gid = request.data.get('workspace_gid')
    organization_id = _get_active_organization_id(request)

    forbidden = _require_org_admin(request, organization_id)
    if forbidden is not None:
        return forbidden

    if not pat_token or not workspace_gid:
        return StandardResponse.validation_error(
            detail='PAT token and workspace GID are required',
            errors=[
                {"field": "pat_token", "message": "This field is required."} if not pat_token else None,
                {"field": "workspace_gid", "message": "This field is required."} if not workspace_gid else None,
            ],
            instance=request.path,
        )

    integration_service = get_integration_service()
    projects = integration_service.get_external_projects(
        request.user.id,
        "asana",
        organization_id=organization_id,
        pat_token=pat_token,
        workspace_gid=workspace_gid,
    )

    return StandardResponse.success(
        data={'projects': projects, 'workspace_gid': workspace_gid},
        message='Asana projects retrieved successfully',
    )


@handle_service_errors
def get_dashboard_asana_projects(request):
    """Get user's imported Asana projects from database (for dashboard)."""
    user_id = request.user.id
    organization_id = _get_active_organization_id(request)

    project_service = get_project_service()
    asana_projects = project_service.get_projects_by_provider(
        str(user_id), 'asana', organization_id=organization_id,
    )

    return StandardResponse.success(
        data={'projects': asana_projects},
        message='Asana projects retrieved from database',
    )


@handle_service_errors
def get_dashboard_azure_projects(request):
    """Get user's imported Azure DevOps projects from database (for dashboard)."""
    user_id = request.user.id
    organization_id = _get_active_organization_id(request)
    
    # Get user's projects filtered by Azure DevOps provider
    project_service = get_project_service()
    azure_projects = project_service.get_projects_by_provider(str(user_id), 'azure', organization_id=organization_id)
    
    return StandardResponse.success(
        data={'projects': azure_projects},
        message='Azure DevOps projects retrieved from database'
    )


@handle_service_errors
def get_linear_projects(request):
    """List Linear teams visible to the supplied API key (for config page)."""
    api_key = request.data.get('api_key')
    organization_id = _get_active_organization_id(request)

    forbidden = _require_org_admin(request, organization_id)
    if forbidden is not None:
        return forbidden

    if not api_key:
        return StandardResponse.validation_error(
            detail='API key is required',
            errors=[{"field": "api_key", "message": "This field is required."}],
            instance=request.path,
        )

    integration_service = get_integration_service()
    projects = integration_service.get_external_projects(
        request.user.id,
        "linear",
        organization_id=organization_id,
        api_key=api_key,
    )

    return StandardResponse.success(
        data={'projects': projects},
        message='Linear teams retrieved successfully',
    )


@handle_service_errors
def get_dashboard_linear_projects(request):
    """Get user's imported Linear projects from database (for dashboard)."""
    user_id = request.user.id
    organization_id = _get_active_organization_id(request)

    project_service = get_project_service()
    linear_projects = project_service.get_projects_by_provider(
        str(user_id), 'linear', organization_id=organization_id,
    )

    return StandardResponse.success(
        data={'projects': linear_projects},
        message='Linear projects retrieved from database',
    )


@handle_service_errors
def get_dashboard_jira_projects(request):
    """Get user's imported Jira projects from database (for dashboard)."""
    user_id = request.user.id
    organization_id = _get_active_organization_id(request)
    
    # Get user's projects filtered by Jira provider
    project_service = get_project_service()
    jira_projects = project_service.get_projects_by_provider(str(user_id), 'jira', organization_id=organization_id)
    
    return StandardResponse.success(
        data={'projects': jira_projects},
        message='Jira projects retrieved from database'
    )


@handle_service_errors
def get_external_projects(request):
    """Get external projects from various providers.
    
    GET  with accountId: Fetches credentials from stored integration account.
    POST with credentials: Uses provided credentials (for initial setup).
    """
    if request.method == 'POST':
        provider = request.data.get('provider')
        account_id = request.data.get('accountId')
    else:
        provider = request.GET.get('provider')
        account_id = request.GET.get('accountId')

    user_id = request.user.id
    organization_id = _get_active_organization_id(request)
    
    if not provider:
        return StandardResponse.validation_error(
            detail='Provider is required',
            errors=[{"field": "provider", "message": "This parameter is required."}],
            instance=request.path
        )
    
    try:
        integration_service = get_integration_service()
        
        if account_id:
            projects = integration_service.get_external_projects(
                user_id, provider, organization_id=organization_id, accountId=account_id
            )
        elif request.method == 'POST':
            if provider == 'azure':
                organization = request.data.get('organization')
                pat_token = request.data.get('pat_token')
                projects = integration_service.get_external_projects(
                    user_id, provider, organization_id=organization_id, organization=organization, pat_token=pat_token
                )
            elif provider == 'jira':
                domain = request.data.get('domain')
                email = request.data.get('email')
                api_token = request.data.get('api_token')
                projects = integration_service.get_external_projects(
                    user_id, provider, organization_id=organization_id, domain=domain, email=email, api_token=api_token
                )
            elif provider == 'asana':
                pat_token = request.data.get('pat_token')
                workspace_gid = request.data.get('workspace_gid')
                projects = integration_service.get_external_projects(
                    user_id, provider, organization_id=organization_id, pat_token=pat_token, workspace_gid=workspace_gid
                )
            elif provider == 'linear':
                api_key = request.data.get('api_key')
                projects = integration_service.get_external_projects(
                    user_id, provider, organization_id=organization_id, api_key=api_key
                )
            else:
                return StandardResponse.validation_error(
                    detail=f'Unsupported provider: {provider}',
                    instance=request.path
                )
        else:
            return StandardResponse.validation_error(
                detail='accountId is required for GET requests. Use POST for direct credentials.',
                instance=request.path
            )
        
        return StandardResponse.success(
            data={'projects': projects, 'provider': provider},
            message=f'{provider.title()} projects retrieved successfully'
        )
        
    except ValueError as e:
        return StandardResponse.validation_error(
            detail=str(e),
            instance=request.path
        )


@handle_service_errors
def check_external_project(request):
    """Check if an external project is already imported."""
    provider = request.GET.get('provider')
    external_id = request.GET.get('externalId')
    user_id = request.user.id
    organization_id = _get_active_organization_id(request)
    
    if not provider or not external_id:
        return StandardResponse.validation_error(
            detail='Provider and externalId are required',
            errors=[
                {"field": "provider", "message": "This parameter is required."} if not provider else None,
                {"field": "externalId", "message": "This parameter is required."} if not external_id else None
            ],
            instance=request.path
        )
    
    integration_service = get_integration_service()
    existing = integration_service.check_external_project_exists(
        provider,
        external_id,
        user_id,
        organization_id=organization_id,
    )
    
    return StandardResponse.success(
        data={
            'exists': existing is not None,
            'project': existing
        },
        message='External project check completed'
    )


# ----------------------------------------------------------------------
# slack_views (was integrations/views/slack_views.py)
# ----------------------------------------------------------------------
@handle_service_errors
def slack_oauth_start(request):
    """Return OAuth URL for Slack bot installation."""
    user_id = request.user.id
    organization_id = _get_active_organization_id(request)
    slack_service = get_slack_service()
    oauth_url = slack_service.start_oauth(str(user_id), organization_id=organization_id)
    return StandardResponse.success(
        data={"oauth_url": oauth_url},
        message="Redirect user to this URL to install Slack bot",
    )


def slack_oauth_callback(request):
    """Handle Slack OAuth callback – exchanges code for token, redirects to frontend."""
    code = request.GET.get("code", "")
    state = request.GET.get("state", "")

    if not code or not state:
        frontend = getattr(settings, "FRONTEND_BASE_URL", "http://localhost:3000")
        return RedirectResponse(status_code=302, url=f"{frontend}/settings?slack_error=missing_params")

    try:
        slack_service = get_slack_service()
        slack_service.complete_oauth(code, state)
        frontend = getattr(settings, "FRONTEND_BASE_URL", "http://localhost:3000")
        return RedirectResponse(status_code=302, url=f"{frontend}/settings?slack_connected=true")
    except Exception as e:
        logger.exception("Failed to complete Slack OAuth callback")
        frontend = getattr(settings, "FRONTEND_BASE_URL", "http://localhost:3000")
        return RedirectResponse(status_code=302, url=f"{frontend}/settings?slack_error={e}")


@handle_service_errors
def slack_list_channels(request):
    """List channels for a connected Slack workspace."""
    user_id = request.user.id
    organization_id = _get_active_organization_id(request)
    account_id = request.GET.get("account_id", "")
    if not account_id:
        return StandardResponse.validation_error(
            detail="account_id query parameter is required"
        )

    slack_service = get_slack_service()
    channels = slack_service.list_channels(str(user_id), account_id, organization_id=organization_id)
    return StandardResponse.success(
        data={"channels": channels},
        message="Slack channels retrieved successfully",
    )


@handle_service_errors
def slack_test_connection(request):
    """Test stored Slack connection."""
    user_id = request.user.id
    organization_id = _get_active_organization_id(request)
    account_id = request.data.get("account_id", "")
    if not account_id:
        return StandardResponse.validation_error(detail="account_id is required")

    slack_service = get_slack_service()
    result = slack_service.test_connection(str(user_id), account_id, organization_id=organization_id)

    if result.get("success"):
        return StandardResponse.success(data=result, message="Connection test successful")
    return StandardResponse.error(
        title="Connection test failed",
        detail=result.get("error", "Unknown error"),
        status_code=400,
        error_type="connection-test-failed",
        instance=request.path,
    )


# ----------------------------------------------------------------------
# source_views (was integrations/views/source_views.py)
# ----------------------------------------------------------------------
@handle_service_errors
def create_feedback_source(request):
    """Create a new feedback source (e.g. Slack channels for a project)."""
    user_id = str(request.user.id)
    data = request.data

    project_id = data.get("project_id", "")
    provider = data.get("provider", "")
    account_id = data.get("account_id", "")
    channels = data.get("channels", [])
    sync_frequency = data.get("sync_frequency", "hourly")

    if not project_id or not provider or not account_id or not channels:
        return StandardResponse.validation_error(
            detail="project_id, provider, account_id, and channels are required"
        )
    if provider != "slack":
        return StandardResponse.validation_error(
            detail="Only Slack feedback sources are supported.",
            instance=request.path,
        )

    source_service = get_source_service()
    source = source_service.create_slack_source(
        user_id, project_id, account_id, channels, sync_frequency
    )
    return StandardResponse.created(
        data={"source": source}, message="Feedback source created successfully"
    )


@handle_service_errors
def list_feedback_sources(request):
    """List feedback sources for a project."""
    project_id = request.GET.get("project_id", "")
    if not project_id:
        return StandardResponse.validation_error(
            detail="project_id query parameter is required"
        )

    source_service = get_source_service()
    sources = source_service.get_sources_by_project(project_id, str(request.user.id))
    return StandardResponse.success(
        data={"sources": sources}, message="Feedback sources retrieved"
    )


@handle_service_errors
def feedback_source_detail(request, source_id):
    """GET / PUT / DELETE a single feedback source."""
    user_id = str(request.user.id)
    source_service = get_source_service()

    if request.method == "GET":
        source = source_service.get_source(source_id, user_id)
        if not source:
            return StandardResponse.not_found(
                detail="Feedback source not found", instance=request.path
            )
        return StandardResponse.success(data={"source": source})

    if request.method == "PUT":
        channels = request.data.get("channels", [])
        if not channels:
            return StandardResponse.validation_error(detail="channels are required")
        updated = source_service.update_source_channels(source_id, user_id, channels)
        if not updated:
            return StandardResponse.not_found(
                detail="Feedback source not found", instance=request.path
            )
        return StandardResponse.success(
            data={"source": updated}, message="Source updated"
        )

    # DELETE
    deleted = source_service.delete_source(source_id, user_id)
    if not deleted:
        return StandardResponse.not_found(
            detail="Feedback source not found", instance=request.path
        )
    return StandardResponse.success(data={}, message="Source deleted")


@handle_service_errors
def feedback_source_sync_now(request, source_id):
    """Trigger an immediate sync for a single source."""
    user_id = str(request.user.id)
    source_service = get_source_service()
    source = source_service.get_source_for_sync(source_id, user_id)
    if not source:
        return StandardResponse.not_found(
            detail="Feedback source not found", instance=request.path
        )

    from feedback_analysis.tasks import sync_single_slack_source

    task = sync_single_slack_source.delay(source_id, user_id)
    try:
        cache = get_cache_service()
        started_at = datetime.now().isoformat()
        cache.set(f"task_start:{task.id}", started_at, ttl=3600)
        tasks_key = f"tasks:{user_id}"
        existing = cache.get(tasks_key, default=[])
        if not isinstance(existing, list):
            existing = []
        existing = [t for t in existing if t.get("task_id") != task.id]
        existing.insert(0, {
            "task_id": task.id,
            "analysis_id": None,
            "project_id": source.get("projectId"),
            "file_name": "Slack sync",
            "started_at": started_at,
            "comment_count": None,
        })
        cache.set(tasks_key, existing[:15], ttl=86400)
    except Exception:
        logger.warning("Failed to record Slack sync task history", exc_info=True)

    return StandardResponse.success(
        data={"source_id": source_id, "task_id": task.id},
        message="Slack sync and analysis started",
    )


# ----------------------------------------------------------------------
# asana_views (was integrations/views/asana_views.py)
# ----------------------------------------------------------------------
def _get_project_organization_id(project_id: str) -> str | None:
    with session_scope() as s:
        project = s.execute(select(Project.organization_id).where(Project.id == str(project_id))).first()
    if not project:
        return None
    organization_id = project[0]
    return str(organization_id) if organization_id else None


@handle_service_errors
def configure_asana_target(request, project_id):
    """Bind a Saramsa project to an Asana project.

    Body: { "asana_project_gid": "..." }

    Bootstraps the saramsa_insight_id custom field if missing and
    persists the binding on the IntegrationAccount.config.
    """
    organization_id = _get_project_organization_id(project_id)
    asana_project_gid = (request.data.get("asana_project_gid") or "").strip()

    if not organization_id or not asana_project_gid:
        return StandardResponse.validation_error(
            detail="Project organization and asana_project_gid are required",
            errors=[
                {"field": "organization_id", "message": "Project organization is required."}
                if not organization_id
                else None,
                {"field": "asana_project_gid", "message": "This field is required."}
                if not asana_project_gid
                else None,
            ],
            instance=request.path,
        )

    try:
        target = get_asana_service().configure_target(
            user_id=request.user.id,
            organization_id=organization_id,
            saramsa_project_id=project_id,
            asana_project_gid=asana_project_gid,
        )
        return StandardResponse.success(
            data={"target": target},
            message="Asana target configured",
        )
    except ValueError as e:
        return StandardResponse.error(
            title="Failed to configure Asana target",
            detail=str(e),
            status_code=400,
            error_type="asana-target-config-failed",
            instance=request.path,
        )


@handle_service_errors
def push_insight_to_asana(request, insight_id):
    """Manually trigger a push of one Insight to Asana.

    Auto-trigger from feedback processing is intentionally deferred —
    this endpoint exists so customers can sync individual insights on
    demand and the C2 work is independently exercisable.

    Permission: IsProjectEditor resolves the project from `insight_id`
    via authentication.permissions._get_project_id_from_request, then
    enforces editor-or-higher membership. Missing insights surface as
    403 (the project lookup returns None) rather than 404 — acceptable
    since the ID space is opaque.
    """
    try:
        result = get_asana_service().push_insight(insight_id=insight_id)
        return StandardResponse.success(
            data={"result": result},
            message=f"Insight pushed to Asana ({result.get('action', 'synced')})",
        )
    except ValueError as e:
        return StandardResponse.error(
            title="Failed to push insight",
            detail=str(e),
            status_code=400,
            error_type="asana-push-failed",
            instance=request.path,
        )


# ======================================================================
# Routes: same order as the old integrations/urls.py urlpatterns.
# ======================================================================

_auth = api_request()
_viewer = api_request(permissions=[IsProjectViewer])
_editor = api_request(permissions=[IsProjectEditor])
_admin = api_request(permissions=[IsProjectAdmin])


# Slack OAuth & channel endpoints
@router.get("/slack/oauth/start/")
def slack_oauth_start_route(request: ApiRequest = Depends(_auth)):
    return slack_oauth_start(request)


@router.get("/slack/oauth/callback/")
def slack_oauth_callback_route(request: ApiRequest = Depends(api_request(auth="optional"))):
    return slack_oauth_callback(request)


@router.get("/slack/channels/")
def slack_list_channels_route(request: ApiRequest = Depends(_auth)):
    return slack_list_channels(request)


@router.post("/slack/test/")
def slack_test_connection_route(request: ApiRequest = Depends(_auth)):
    return slack_test_connection(request)


# Feedback source endpoints
@router.post("/sources/create/")
def create_feedback_source_route(request: ApiRequest = Depends(_admin)):
    return create_feedback_source(request)


@router.get("/sources/")
def list_feedback_sources_route(request: ApiRequest = Depends(_auth)):
    return list_feedback_sources(request)


@router.post("/sources/{source_id}/sync/")
def feedback_source_sync_now_route(source_id: str, request: ApiRequest = Depends(_auth)):
    return feedback_source_sync_now(request, source_id)


@router.api_route("/sources/{source_id}/", methods=["GET", "PUT", "DELETE"])
def feedback_source_detail_route(source_id: str, request: ApiRequest = Depends(_auth)):
    return feedback_source_detail(request, source_id)


# External provider project fetching (for configuration) - most specific first
@router.post("/azure/projects/")
def get_azure_projects_route(request: ApiRequest = Depends(_auth)):
    return get_azure_projects(request)


@router.post("/jira/projects/")
def get_jira_projects_route(request: ApiRequest = Depends(_auth)):
    return get_jira_projects(request)


@router.post("/asana/workspaces/")
def get_asana_workspaces_route(request: ApiRequest = Depends(_auth)):
    return get_asana_workspaces(request)


@router.post("/asana/projects/")
def get_asana_projects_route(request: ApiRequest = Depends(_auth)):
    return get_asana_projects(request)


@router.post("/linear/projects/")
def get_linear_projects_route(request: ApiRequest = Depends(_auth)):
    return get_linear_projects(request)


@router.post("/asana/projects/{project_id}/target/")
def configure_asana_target_route(project_id: str, request: ApiRequest = Depends(_admin)):
    return configure_asana_target(request, project_id)


@router.post("/asana/insights/{insight_id}/push/")
def push_insight_to_asana_route(insight_id: str, request: ApiRequest = Depends(_editor)):
    return push_insight_to_asana(request, insight_id)


# Dashboard endpoints (fetch imported projects from database)
@router.get("/dashboard/azure/projects/")
def get_dashboard_azure_projects_route(request: ApiRequest = Depends(_auth)):
    return get_dashboard_azure_projects(request)


@router.get("/dashboard/jira/projects/")
def get_dashboard_jira_projects_route(request: ApiRequest = Depends(_auth)):
    return get_dashboard_jira_projects(request)


@router.get("/dashboard/asana/projects/")
def get_dashboard_asana_projects_route(request: ApiRequest = Depends(_auth)):
    return get_dashboard_asana_projects(request)


@router.get("/dashboard/linear/projects/")
def get_dashboard_linear_projects_route(request: ApiRequest = Depends(_auth)):
    return get_dashboard_linear_projects(request)


# External project utilities
@router.get("/external/projects/check/")
def check_external_project_route(request: ApiRequest = Depends(_auth)):
    return check_external_project(request)


@router.api_route("/external/projects/", methods=["GET", "POST"])
def get_external_projects_route(request: ApiRequest = Depends(_auth)):
    return get_external_projects(request)


# Project CRUD operations - MOST SPECIFIC FIRST
@router.get("/projects/create/")
def project_create_get_route(request: ApiRequest = Depends(_auth)):
    return ProjectCreateView().get(request)


@router.post("/projects/create/")
def project_create_post_route(request: ApiRequest = Depends(_auth)):
    return ProjectCreateView().post(request)


@router.get("/projects/list/")
def project_list_route(request: ApiRequest = Depends(_auth)):
    return ProjectListView().get(request)


@router.get("/projects/{project_id}/analysis/latest/")
def project_latest_analysis_route(project_id: str, request: ApiRequest = Depends(_viewer)):
    return LatestAnalysisView().get(request, project_id)


@router.get("/projects/{project_id}/trends/")
def project_trends_route(project_id: str, request: ApiRequest = Depends(_viewer)):
    return ProjectTrendsView().get(request, project_id)


@router.get("/projects/{project_id}/trends/aspects/{aspect_key}/")
def project_aspect_trends_route(project_id: str, aspect_key: str, request: ApiRequest = Depends(_viewer)):
    return ProjectAspectTrendView().get(request, project_id, aspect_key)


@router.get("/projects/{project_id}/roles/")
def project_roles_get_route(project_id: str, request: ApiRequest = Depends(_admin)):
    return ProjectRolesView().get(request, project_id)


@router.post("/projects/{project_id}/roles/")
def project_roles_post_route(project_id: str, request: ApiRequest = Depends(_admin)):
    return ProjectRolesView().post(request, project_id)


@router.delete("/projects/{project_id}/roles/")
def project_roles_delete_route(project_id: str, request: ApiRequest = Depends(_admin)):
    return ProjectRolesView().delete(request, project_id)


@router.post("/projects/{project_id}/viewed/")
def project_mark_viewed_route(project_id: str, request: ApiRequest = Depends(_viewer)):
    return ProjectMarkViewedView().post(request, project_id)


@router.get("/projects/{project_id}/")
def project_detail_get_route(project_id: str, request: ApiRequest = Depends(_viewer)):
    return ProjectDetailView().get(request, project_id)


@router.delete("/projects/{project_id}/")
def project_detail_delete_route(project_id: str, request: ApiRequest = Depends(_admin)):
    return ProjectDetailView().delete(request, project_id)


@router.patch("/projects/{project_id}/")
def project_detail_patch_route(project_id: str, request: ApiRequest = Depends(_admin)):
    return ProjectDetailView().patch(request, project_id)


@router.get("/projects/")
def project_list_root_route(request: ApiRequest = Depends(_auth)):
    return ProjectListView().get(request)


# Integration account management - SPECIFIC ROUTES MUST COME BEFORE PARAMETERIZED ROUTES
@router.post("/azure/")
def create_azure_integration_route(request: ApiRequest = Depends(_auth)):
    return create_azure_integration(request)


@router.post("/jira/")
def create_jira_integration_route(request: ApiRequest = Depends(_auth)):
    return create_jira_integration(request)


@router.post("/asana/")
def create_asana_integration_route(request: ApiRequest = Depends(_auth)):
    return create_asana_integration(request)


@router.post("/linear/")
def create_linear_integration_route(request: ApiRequest = Depends(_auth)):
    return create_linear_integration(request)


# PARAMETERIZED ROUTES MUST COME LAST
@router.get("/{account_id}/test/")
def test_integration_connection_route(account_id: str, request: ApiRequest = Depends(_auth)):
    return test_integration_connection(request, account_id)


@router.delete("/{account_id}/")
def delete_integration_account_route(account_id: str, request: ApiRequest = Depends(_auth)):
    return delete_integration_account(request, account_id)


# Root path
@router.get("/")
def get_integration_accounts_route(request: ApiRequest = Depends(_auth)):
    return get_integration_accounts(request)
