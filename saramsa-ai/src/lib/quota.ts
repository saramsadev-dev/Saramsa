/**
 * The backend answers 429 with `error.code === 'quota_exceeded'` when the
 * workspace's monthly AI token budget is used up. The message carries the
 * numbers; callers show it as-is and link to Billing rather than parsing it.
 */
export const QUOTA_EXCEEDED = 'quota_exceeded';

/** Settings > Billing. */
export const BILLING_HREF = '/settings?tab=billing';

/** Extra fields on a rejected thunk action: the backend's `error.code`, when there was one. */
export interface ApiErrorMeta {
  apiCode?: string;
  /** For `quota_exceeded`: which limit (`details.kind`), e.g. `llm_tokens` or `work_item_generation`. */
  quotaKind?: string;
}

type ApiErrorLike = {
  apiCode?: unknown;
  apiDetails?: { kind?: unknown } | null;
  response?: { data?: { error?: { code?: unknown; details?: { kind?: unknown } | null } } };
} | null;

/** The `error.code` of an API error (axios error from `apiRequest`), or undefined. */
export function apiErrorCode(err: unknown): string | undefined {
  const e = err as ApiErrorLike;
  const code = e?.apiCode ?? e?.response?.data?.error?.code;
  return typeof code === 'string' ? code : undefined;
}

/** `ApiErrorMeta` for a rejected thunk, read from the API error. */
export function apiErrorMeta(err: unknown): ApiErrorMeta {
  const e = err as ApiErrorLike;
  const kind = e?.apiDetails?.kind ?? e?.response?.data?.error?.details?.kind;
  return { apiCode: apiErrorCode(err), quotaKind: typeof kind === 'string' ? kind : undefined };
}

/** What ran out, in words, for a `quota_exceeded` refusal. */
export function quotaReason(quotaKind?: string): string {
  if (quotaKind === 'work_item_generation') return "this month's work item generation limit is reached";
  if (quotaKind === 'analysis') return "this month's analysis limit is reached";
  return "this month's AI token budget is used up";
}

export function isQuotaExceeded(err: unknown): boolean {
  return apiErrorCode(err) === QUOTA_EXCEEDED;
}
