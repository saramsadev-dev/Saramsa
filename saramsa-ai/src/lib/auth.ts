import { buildApiUrl } from './apiBase';
import { endpoints } from './endpoints';
import { setActiveWorkspaceId, WORKSPACE_STORAGE_KEY } from './workspace';
import type {
  AccessTokenResponse,
  ApiUser,
  AuthTokensResponse,
  InvitePreview,
  Workspace,
} from '@/types/api';

/** The signed-in user, as `GET /api/v1/me` returns it. */
export type User = ApiUser;

type LoginParams = { email: string; password: string };
type RegisterParams = {
  inviteToken: string;
  email: string;
  password: string;
  firstName?: string;
  lastName?: string;
};

export type InviteContext = InvitePreview;

/** Stored token pair (localStorage + cookies), not a wire shape. */
type Tokens = { access: string; refresh: string };

// Token storage keys. Exported so callers (e.g. the axios interceptor in
// apiRequest.ts) use the canonical names.
export const ACCESS_TOKEN_KEY = 'sa_access_token';
export const REFRESH_TOKEN_KEY = 'sa_refresh_token';
export const USER_STORAGE_KEY = 'sa_user';

// Cookie names expected by middleware
const ACCESS_TOKEN_COOKIE = 'saramsa_access_token';
const REFRESH_TOKEN_COOKIE = 'saramsa_refresh_token';

export const LOGIN_PATH = '/login';

// localStorage keys that are auth-adjacent and cleared on logout. Tokens are
// cleared by clearTokens(), `sa_user` by setStoredUser(null).
const AUTH_ADJACENT_LOCALSTORAGE_KEYS = [
  WORKSPACE_STORAGE_KEY,
  'project_id',
  'selected_platform',
  'selected_project_name',
  'azure_organization',
  'azure_pat_token',
  'azure_process_template',
  'azure_selected_project',
  'azure_project_name',
  'jira_email',
  'jira_api_token',
  'jira_domain',
  'jira_project_key',
  'jira_project_id',
  'jira_project_name',
] as const;

function isBrowser(): boolean {
  return typeof window !== 'undefined' && typeof localStorage !== 'undefined';
}

// Decodes the JWT payload (no signature check; the backend is authoritative)
// and compares `exp` to now. Malformed tokens or a missing `exp` count as
// expired; `<=` because a token expiring this instant is already dead.
function isTokenExpired(token: string): boolean {
  try {
    const payload = JSON.parse(atob(token.split('.')[1]));
    const exp = payload?.exp;
    if (typeof exp !== 'number') return true;
    return exp <= Date.now() / 1000;
  } catch {
    return true;
  }
}

/**
 * Will this token expire within `withinSeconds`? Used by the proactive
 * refresh tick in useAuth. Malformed tokens count as expiring.
 */
export function isTokenExpiringSoon(token: string, withinSeconds: number = 5 * 60): boolean {
  try {
    const payload = JSON.parse(atob(token.split('.')[1]));
    const exp = payload?.exp;
    if (typeof exp !== 'number') return true;
    return exp - Date.now() / 1000 <= withinSeconds;
  } catch {
    return true;
  }
}

export function setTokens(tokens: Tokens): void {
  if (!isBrowser()) return;

  localStorage.setItem(ACCESS_TOKEN_KEY, tokens.access);
  localStorage.setItem(REFRESH_TOKEN_KEY, tokens.refresh);

  // Cookies let the Next.js middleware detect auth at the edge.
  // Access token 1 hour, refresh token 7 days (backend lifetimes).
  const oneHour = 60 * 60;
  const sevenDays = 7 * 24 * 60 * 60;

  document.cookie = `${ACCESS_TOKEN_COOKIE}=${encodeURIComponent(tokens.access)}; Path=/; Max-Age=${oneHour}; SameSite=Lax`;
  document.cookie = `${REFRESH_TOKEN_COOKIE}=${encodeURIComponent(tokens.refresh)}; Path=/; Max-Age=${sevenDays}; SameSite=Lax`;
}

export function getTokens(): Tokens | null {
  if (!isBrowser()) return null;

  const access = localStorage.getItem(ACCESS_TOKEN_KEY);
  const refresh = localStorage.getItem(REFRESH_TOKEN_KEY);

  if (!access || !refresh) return null;

  if (isTokenExpired(access)) {
    // An expired access token with a live refresh token is still a session:
    // the axios interceptor refreshes it.
    if (!isTokenExpired(refresh)) {
      return { access, refresh };
    }
    clearTokens();
    return null;
  }

  return { access, refresh };
}

export function getValidAccessToken(): string | null {
  if (!isBrowser()) return null;
  const access = localStorage.getItem(ACCESS_TOKEN_KEY);
  if (!access || isTokenExpired(access)) return null;
  return access;
}

export function clearTokens(): void {
  if (!isBrowser()) return;

  localStorage.removeItem(ACCESS_TOKEN_KEY);
  localStorage.removeItem(REFRESH_TOKEN_KEY);

  document.cookie = `${ACCESS_TOKEN_COOKIE}=; Path=/; Max-Age=0; SameSite=Lax`;
  document.cookie = `${REFRESH_TOKEN_COOKIE}=; Path=/; Max-Age=0; SameSite=Lax`;
}

export function setStoredUser(user: User | null): void {
  if (!isBrowser()) return;
  if (user) {
    localStorage.setItem(USER_STORAGE_KEY, JSON.stringify(user));
  } else {
    localStorage.removeItem(USER_STORAGE_KEY);
  }
}

export function getStoredUser(): User | null {
  if (!isBrowser()) return null;
  const raw = localStorage.getItem(USER_STORAGE_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as User;
  } catch {
    return null;
  }
}

/** Error carrying the HTTP status and parsed body, like an axios error. */
function httpError(message: string, status: number, data: unknown): Error {
  const err: any = new Error(message);
  err.response = { status, data };
  err.apiCode = (data as any)?.error?.code;
  return err;
}

/** The backend's `error.message`, else `fallback`. */
function errorMessage(data: any, fallback: string): string {
  const message = data?.error?.message;
  return typeof message === 'string' && message ? message : fallback;
}

export async function getCurrentUser(accessToken?: string): Promise<User> {
  const token = accessToken || getValidAccessToken();
  if (!token) {
    throw new Error('Not authenticated');
  }

  const res = await fetch(buildApiUrl(endpoints.me()), {
    method: 'GET',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
  });

  if (!res.ok) {
    if (res.status === 401) {
      clearTokens();
      throw new Error('Authentication expired');
    }
    const data = await safeJson(res);
    throw httpError(errorMessage(data, 'Failed to load profile'), res.status, data);
  }

  return (await res.json()) as User;
}

/**
 * Exchange the stored refresh token for a new access token. The backend does
 * not rotate refresh tokens: the stored one stays valid until it expires or
 * is revoked by logout.
 */
export async function refreshAccessToken(): Promise<string> {
  const refreshToken = isBrowser() ? localStorage.getItem(REFRESH_TOKEN_KEY) : null;
  if (!refreshToken) {
    throw new Error('No refresh token available');
  }

  if (isTokenExpired(refreshToken)) {
    clearTokens();
    throw new Error('Refresh token expired');
  }

  const res = await fetch(buildApiUrl(endpoints.auth.refresh()), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ refreshToken }),
  });

  if (!res.ok) {
    if (res.status === 401) {
      clearTokens();
      throw new Error('Refresh token invalid');
    }
    const data = await safeJson(res);
    throw httpError(errorMessage(data, 'Token refresh failed'), res.status, data);
  }

  const data = (await res.json()) as AccessTokenResponse;
  setTokens({ access: data.accessToken, refresh: refreshToken });
  if (data.user) setStoredUser(data.user);
  return data.accessToken;
}

export async function login(params: LoginParams): Promise<{ user: User } & Tokens> {
  const res = await fetch(buildApiUrl(endpoints.auth.login()), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email: params.email, password: params.password }),
  });

  if (!res.ok) {
    const data = await safeJson(res);
    throw httpError(errorMessage(data, 'Login failed'), res.status, data);
  }

  const data = (await res.json()) as AuthTokensResponse;
  const tokens: Tokens = { access: data.accessToken, refresh: data.refreshToken };
  setTokens(tokens);
  return { user: data.user, ...tokens };
}

/** Invite-only sign-up: `POST /invites/{token}/register`. */
export async function register(params: RegisterParams): Promise<{ user: User } & Tokens> {
  const res = await fetch(buildApiUrl(endpoints.invites.register(params.inviteToken)), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      email: params.email,
      password: params.password,
      firstName: params.firstName ?? '',
      lastName: params.lastName ?? '',
    }),
  });

  if (!res.ok) {
    const data = await safeJson(res);
    throw httpError(errorMessage(data, 'Registration failed'), res.status, data);
  }

  const data = (await res.json()) as AuthTokensResponse;
  const tokens: Tokens = { access: data.accessToken, refresh: data.refreshToken };
  setTokens(tokens);
  // The invited workspace becomes the new user's default; let the workspace
  // loader pick it from `isDefault`.
  setActiveWorkspaceId(null);
  return { user: data.user, ...tokens };
}

export async function lookupInvite(token: string): Promise<InviteContext> {
  const res = await fetch(buildApiUrl(endpoints.invites.detail(token)), {
    method: 'GET',
    headers: { 'Content-Type': 'application/json' },
  });
  if (!res.ok) {
    const data = await safeJson(res);
    throw httpError(errorMessage(data, 'Invite link is invalid.'), res.status, data);
  }
  return (await res.json()) as InviteContext;
}

/** Accept an invite as the signed-in user; returns the joined workspace (now their default). */
export async function acceptInviteAsLoggedInUser(token: string): Promise<Workspace> {
  const access = getValidAccessToken();
  if (!access) throw new Error('Not authenticated');

  const res = await fetch(buildApiUrl(endpoints.invites.accept(token)), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${access}` },
  });
  if (!res.ok) {
    const data = await safeJson(res);
    throw httpError(errorMessage(data, 'Failed to accept invitation.'), res.status, data);
  }
  const workspace = (await res.json()) as Workspace;
  setActiveWorkspaceId(workspace.id);
  return workspace;
}

/** `POST /auth/password-reset/request`: always 202, never says whether the email exists. */
export async function requestPasswordReset(email: string): Promise<string> {
  const res = await fetch(buildApiUrl(endpoints.auth.passwordResetRequest()), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email }),
  });
  const data = await safeJson(res);
  if (!res.ok) {
    throw httpError(errorMessage(data, 'Failed to send reset link.'), res.status, data);
  }
  return typeof data?.message === 'string' ? data.message : '';
}

/** `POST /auth/password-reset/confirm`: 204 on success. */
export async function confirmPasswordReset(token: string, newPassword: string): Promise<void> {
  const res = await fetch(buildApiUrl(endpoints.auth.passwordResetConfirm()), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ token, newPassword }),
  });
  if (!res.ok) {
    const data = await safeJson(res);
    throw httpError(errorMessage(data, 'Failed to reset password.'), res.status, data);
  }
}

/**
 * Single source of truth for logging out:
 *   1. best-effort server-side revoke of the refresh token
 *   2. clear tokens (localStorage + cookies) and the stored user
 *   3. clear auth-adjacent localStorage keys (incl. the selected workspace)
 *   4. redirect to LOGIN_PATH unless already there
 *
 * Redux cleanup is NOT done here; callers with dispatch also dispatch the
 * auth slice's logout.
 */
export function logout(): void {
  const refreshToken = isBrowser() ? localStorage.getItem(REFRESH_TOKEN_KEY) : null;
  if (refreshToken) {
    // Not awaited: local cleanup must happen even if the network is down.
    // keepalive lets the request survive the redirect below.
    fetch(buildApiUrl(endpoints.auth.logout()), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refreshToken }),
      keepalive: true,
    }).catch(() => {});
  }

  clearTokens();
  setStoredUser(null);

  if (typeof window !== 'undefined') {
    for (const key of AUTH_ADJACENT_LOCALSTORAGE_KEYS) {
      localStorage.removeItem(key);
    }

    // trailingSlash is on, so the login page's pathname is "/login/".
    if (!window.location.pathname.startsWith(LOGIN_PATH)) {
      window.location.href = LOGIN_PATH;
    }
  }
}

async function safeJson(res: Response): Promise<any | null> {
  try {
    return await res.json();
  } catch {
    return null;
  }
}
