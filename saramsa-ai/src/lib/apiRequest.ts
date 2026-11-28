import axios, { AxiosRequestConfig, AxiosResponse, Method, AxiosError } from 'axios';
import {
  getValidAccessToken,
  getTokens,
  refreshAccessToken,
  logout as logoutAndRedirect,
} from './auth';
import { buildApiUrl, getApiBase } from './apiBase';
import { endpoints } from './endpoints';
import { getActiveWorkspaceId, pickActiveWorkspace, setActiveWorkspaceId } from './workspace';
import type { Page, Workspace } from '@/types/api';

export { buildApiUrl, getApiBase };

declare module 'axios' {
  export interface AxiosRequestConfig {
    skipAuth?: boolean;
    /** Don't send `X-Workspace-Id` (e.g. a call that names its workspace in the path). */
    skipWorkspace?: boolean;
  }
  export interface AxiosError {
    /** `error.code` of the `{error: {code, message, details}}` body, when there is one. */
    apiCode?: string;
    apiDetails?: Record<string, unknown> | null;
  }
}

export const WORKSPACE_HEADER = 'X-Workspace-Id';

// No baseURL here: it is resolved per request (request interceptor below) so the runtime config
// (/runtime-config.js, see apiBase.ts) decides which API a deployed image talks to.
const axiosInstance = axios.create({
  timeout: 120000,
});

let isRefreshing = false;
let failedQueue: Array<{
  resolve: (value?: any) => void;
  reject: (error?: any) => void;
}> = [];

const processQueue = (error: any, token: string | null = null) => {
  failedQueue.forEach(({ resolve, reject }) => {
    if (error) {
      reject(error);
    } else {
      resolve(token);
    }
  });
  failedQueue = [];
};

let workspaceLookup: Promise<string | null> | null = null;

/**
 * The workspace to send as X-Workspace-Id. When none is selected yet (first
 * request of a session, before the auth slice loaded the list) the user's
 * default is fetched once and stored.
 */
async function resolveWorkspaceId(token: string): Promise<string | null> {
  const stored = getActiveWorkspaceId();
  if (stored) return stored;
  if (!workspaceLookup) {
    workspaceLookup = axiosInstance
      .get<Page<Workspace>>(endpoints.workspaces.list(), {
        skipWorkspace: true,
        headers: { Authorization: `Bearer ${token}` },
      })
      .then((res) => {
        const active = pickActiveWorkspace(res.data.items, null);
        setActiveWorkspaceId(active?.id ?? null);
        return active?.id ?? null;
      })
      .catch(() => null)
      .finally(() => {
        workspaceLookup = null;
      });
  }
  return workspaceLookup;
}

axiosInstance.interceptors.request.use(
  async (config) => {
    if (!config.baseURL) {
      config.baseURL = getApiBase();
    }
    let token: string | null = null;
    if (config.skipAuth !== true) {
      token = getValidAccessToken();
      if (token) {
        config.headers.Authorization = `Bearer ${token}`;
      }
    }
    if (config.skipWorkspace !== true && token && !config.headers[WORKSPACE_HEADER]) {
      const workspaceId = await resolveWorkspaceId(token);
      if (workspaceId) {
        config.headers[WORKSPACE_HEADER] = workspaceId;
      }
    }
    return config;
  },
  (error) => Promise.reject(error),
);

/**
 * Copy the backend's `{error: {code, message, details}}` onto the axios
 * error so callers can keep reading `err.message`.
 */
function applyApiErrorBody(error: AxiosError): AxiosError {
  const body = error.response?.data as any;
  const apiError = body?.error;
  if (apiError && typeof apiError === 'object' && typeof apiError.message === 'string') {
    error.message = apiError.message;
    error.apiCode = typeof apiError.code === 'string' ? apiError.code : undefined;
    error.apiDetails = apiError.details ?? null;
  }
  return error;
}

axiosInstance.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    applyApiErrorBody(error);
    const originalRequest = error.config as any;

    if (error.response?.status === 401 && originalRequest && !originalRequest._retry && !originalRequest.skipAuth) {
      if (isRefreshing) {
        return new Promise((resolve, reject) => {
          failedQueue.push({ resolve, reject });
        })
          .then((token) => {
            originalRequest.headers.Authorization = `Bearer ${token}`;
            return axiosInstance(originalRequest);
          })
          .catch((err) => Promise.reject(err));
      }

      originalRequest._retry = true;
      isRefreshing = true;

      try {
        const tokens = getTokens();
        if (!tokens?.refresh) {
          handleAuthFailure();
          return Promise.reject(error);
        }

        const access = await refreshAccessToken();
        processQueue(null, access);
        originalRequest.headers.Authorization = `Bearer ${access}`;
        return axiosInstance(originalRequest);
      } catch (refreshError) {
        processQueue(refreshError, null);
        handleAuthFailure();
        return Promise.reject(refreshError);
      } finally {
        isRefreshing = false;
      }
    }

    return Promise.reject(error);
  },
);

/**
 * The user-facing message of a failed request: the backend's
 * `error.message`, else the error's own message, else `fallback`.
 */
export function getApiErrorMessage(error: unknown, fallback = 'Something went wrong'): string {
  const err = error as any;
  const apiMessage = err?.response?.data?.error?.message;
  if (typeof apiMessage === 'string' && apiMessage) return apiMessage;
  if (typeof err?.message === 'string' && err.message) return err.message;
  if (typeof err === 'string' && err) return err;
  return fallback;
}

/**
 * Triggered when a refresh fails inside the response interceptor: the
 * session is unrecoverable. Delegates to the canonical `logout` in auth.ts
 * (tokens, cookies, stored user, workspace, integration keys, redirect).
 */
function handleAuthFailure(): void {
  logoutAndRedirect();
}

export async function apiRequest(
  method: Method,
  path: string,
  data?: any,
  withAuth: boolean = true,
  isMultipart: boolean = false,
  extraConfig: AxiosRequestConfig = {},
): Promise<AxiosResponse<any>> {
  const url = buildApiUrl(path);
  const headers: Record<string, string> = {
    Accept: 'application/json',
  };

  const lowerMethod = method.toLowerCase();
  if (!isMultipart && ['post', 'put', 'patch', 'delete'].includes(lowerMethod)) {
    headers['Content-Type'] = 'application/json';
  }
  if (isMultipart) {
    headers['Content-Type'] = 'multipart/form-data';
  }

  const config: AxiosRequestConfig = {
    url,
    method,
    headers,
    skipAuth: !withAuth,
    ...extraConfig,
  };

  if (lowerMethod === 'get') {
    config.params = data;
  } else {
    config.data = data;
  }

  return axiosInstance(config);
}

export default apiRequest;
