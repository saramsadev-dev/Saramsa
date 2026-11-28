/**
 * Backend routes the frontend intentionally does not call. Every other route
 * in backend-routes.json must be called from `src/` (api-contract.test.ts).
 *
 * Adding a route here needs a one-line reason. When the UI starts calling one,
 * delete its entry: the check fails on allowlisted routes that are called.
 */
export const INTERNAL_ROUTES: Record<string, string> = {
  // Infrastructure: probes and developer docs.
  'GET /health/live': 'Liveness probe for the App Service health check.',
  'GET /health/ready': 'Readiness probe (database reachable).',
  'GET /api/v1/health/live': 'Liveness probe under the API prefix (same handler).',
  'GET /api/v1/health/ready': 'Readiness probe under the API prefix (same handler).',
  'GET /health/llm': 'Opt-in deep LLM probe for ops and the real-AI preflight (X-Health-Token).',
  'GET /api/v1/health/llm': 'Deep LLM probe under the API prefix (same handler).',
  'GET /api/v1/docs': 'Swagger UI, served outside production only.',
  'GET /api/v1/openapi.json': 'OpenAPI schema, served outside production only.',
  'GET /docs/oauth2-redirect': "Swagger UI's OAuth redirect helper (FastAPI default).",

  // Called by third parties, not the browser app.
  'POST /api/v1/billing/stripe-webhook': 'Stripe posts subscription events here (signature-verified).',
  'GET /api/v1/integrations/slack/oauth/callback': 'Slack redirects the browser here after OAuth consent.',

  // Built and tested in the backend, not wired into a screen yet.
  'GET /api/v1/projects/{}/trends': 'Trends API; no trends screen yet.',
  'GET /api/v1/projects/{}/trends/compare': 'Run comparison; no trends screen yet.',
  'GET /api/v1/projects/{}/trends/features/{}': 'Per-feature series; no trends screen yet.',
  'PUT /api/v1/projects/{}/feature-taxonomy': 'Taxonomy editor not built yet.',
  'GET /api/v1/projects/{}/feature-taxonomy/versions': 'Taxonomy history view not built yet.',
  'POST /api/v1/projects/{}/feature-taxonomy/discover': 'Manual rediscovery not exposed; runs pass rediscoverFeatures.',
  'GET /api/v1/projects/{}/feature-taxonomy/discoveries/{}': 'Polls a manual discovery; not exposed yet.',
  'GET /api/v1/projects/{}/insights/breakdown': 'Dimension breakdown; dashboard uses results.dimensions for now.',
  'GET /api/v1/projects/{}/work-items/{}': 'Single work item; the review screen reads the list.',
  'GET /api/v1/workspaces/{}': 'Single workspace; the app reads the list (GET /workspaces).',
  'GET /api/v1/projects/{}/feedback-datasets': 'Dataset list; uploads create datasets but no screen lists them.',
  'GET /api/v1/projects/{}/feedback-datasets/{}': 'Dataset detail; no dataset screen yet.',
  'GET /api/v1/projects/{}/feedback-items': "Raw comments; Insights reads a run's extractions instead (the 10k-comment fetch is gone).",
};
