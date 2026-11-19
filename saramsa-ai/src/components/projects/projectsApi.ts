import { apiRequest } from '@/lib/apiRequest';
import { endpoints } from '@/lib/endpoints';
import type { WorkProvider } from '@/lib/providers';
import type { ApiProject, ExternalProject, Page, ProjectExternalLink, ProjectSummary } from '@/types/api';

export const PAGE_SIZE = 20;

export async function listProjectsPage(q: string, offset: number): Promise<Page<ApiProject>> {
  const params: Record<string, string | number> = { limit: PAGE_SIZE, offset };
  if (q) params.q = q;
  const response = await apiRequest('get', endpoints.projects.list(), params);
  return response.data as Page<ApiProject>;
}

export async function listRecentProjects(limit = 8): Promise<ApiProject[]> {
  const response = await apiRequest('get', endpoints.projects.list(), { limit, offset: 0 });
  return (response.data as Page<ApiProject>).items;
}

export async function getProject(projectId: string): Promise<ApiProject> {
  const response = await apiRequest('get', endpoints.projects.detail(projectId));
  return response.data as ApiProject;
}

export async function getProjectSummaries(projectIds: string[]): Promise<Record<string, ProjectSummary>> {
  if (projectIds.length === 0) return {};
  // `projectIds=a&projectIds=b`: the API reads a repeated parameter, not axios' default `projectIds[]=`.
  const response = await apiRequest('get', endpoints.projects.summaries(), { projectIds }, true, false, {
    paramsSerializer: { indexes: null },
  });
  const byId: Record<string, ProjectSummary> = {};
  for (const summary of (response.data as Page<ProjectSummary>).items) byId[summary.projectId] = summary;
  return byId;
}

export interface ProjectInput {
  name: string;
  description: string;
  link: { provider: WorkProvider; accountId: string; project: ExternalProject } | null;
}

function linksBody(link: ProjectInput['link']): ProjectExternalLink[] {
  if (!link) return [];
  return [
    {
      provider: link.provider,
      externalId: link.project.id,
      externalKey: link.project.key ?? null,
      url: link.project.url ?? '',
      integrationAccountId: link.accountId,
    },
  ];
}

export async function createProject(input: ProjectInput): Promise<ApiProject> {
  const response = await apiRequest('post', endpoints.projects.create(), {
    name: input.name,
    description: input.description,
    externalLinks: linksBody(input.link),
  });
  return response.data as ApiProject;
}

export async function updateProject(projectId: string, input: ProjectInput): Promise<ApiProject> {
  const response = await apiRequest('patch', endpoints.projects.detail(projectId), {
    name: input.name,
    description: input.description,
    externalLinks: linksBody(input.link),
  });
  return response.data as ApiProject;
}

export async function deleteProject(projectId: string): Promise<void> {
  await apiRequest('delete', endpoints.projects.detail(projectId));
}
