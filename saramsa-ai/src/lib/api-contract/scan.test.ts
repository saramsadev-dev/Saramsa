// @vitest-environment node
import { describe, expect, test } from 'vitest';

import { endpointTemplates, normaliseRoute, rawApiRequests, scanSource } from './scan';

describe('api-contract scanner', () => {
  test('resolves endpoint helpers to /api/v1 templates with {} parameters', () => {
    const enc = encodeURIComponent;
    const templates = endpointTemplates({
      me: () => '/me',
      workItems: { detail: (p: string, w: string) => `/projects/${enc(p)}/work-items/${enc(w)}` },
    });
    expect(templates.get('me')).toBe('/api/v1/me');
    expect(templates.get('workItems.detail')).toBe('/api/v1/projects/{}/work-items/{}');
  });

  test('normalises OpenAPI parameter names', () => {
    expect(normaliseRoute('get /api/v1/projects/{project_id}/runs/{run_id}')).toBe('GET /api/v1/projects/{}/runs/{}');
  });

  test('recognises apiRequest, fetch and axios call forms, across lines', () => {
    const source = `
      await apiRequest('get', endpoints.projects.list(), { limit });
      await apiRequest(
        "put",
        endpoints.prompts.detail(key),
        body,
      );
      fetch(buildApiUrl(endpoints.auth.login()), {
        method: 'POST',
      });
      fetch(buildApiUrl(endpoints.me()), { headers: {} });
      axiosInstance.get<Page<Workspace>>(endpoints.workspaces.list(), {});
    `;
    const { calls, unrecognised } = scanSource(source, 'x.ts');
    expect(calls.map((c) => `${c.method} ${c.key}`).sort()).toEqual([
      'GET me',
      'GET projects.list',
      'GET workspaces.list',
      'POST auth.login',
      'PUT prompts.detail',
    ]);
    expect(unrecognised).toEqual([]);
  });

  test('flags endpoint uses it cannot attribute to a method', () => {
    const { unrecognised } = scanSource('const url = endpoints.projects.detail(id);\n', 'y.ts');
    expect(unrecognised).toEqual(['y.ts:1 endpoints.projects.detail(']);
  });

  test('flags apiRequest calls with a hand-written path', () => {
    expect(rawApiRequests("apiRequest('get', `/projects/${id}`)", 'z.ts')).toEqual(['z.ts:1']);
    expect(rawApiRequests("apiRequest('get', endpoints.me())", 'z.ts')).toEqual([]);
  });
});
