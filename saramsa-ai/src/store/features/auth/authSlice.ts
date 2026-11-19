import { createSlice, PayloadAction, createAsyncThunk } from '@reduxjs/toolkit';
import type { User } from '@/lib/auth';
import * as authApi from '@/lib/auth';
import * as workspacesApi from '@/lib/workspacesApi';
import { pickActiveWorkspace, setActiveWorkspaceId } from '@/lib/workspace';
import type { Workspace } from '@/types/api';

interface AuthState {
  user: User | null;
  isAuthenticated: boolean;
  loading: boolean;
  error: string | null;
  /** The caller's workspaces (`GET /api/v1/workspaces`). */
  workspaces: Workspace[];
  /** The workspace sent as `X-Workspace-Id`. */
  activeWorkspaceId: string | null;
  workspacesLoading: boolean;
  workspacesError: string | null;
}

const initialState: AuthState = {
  user: null,
  isAuthenticated: false,
  loading: false,
  error: null,
  workspaces: [],
  activeWorkspaceId: null,
  workspacesLoading: false,
  workspacesError: null,
};

function connectionOrMessage(err: any, fallback: string): string {
  if (err?.code === 'ECONNREFUSED' || err?.code === 'ERR_NETWORK' || err instanceof TypeError) {
    return 'Unable to connect to the server. Please check if the backend is running.';
  }
  if (err?.response?.status >= 500) {
    return 'Server error. Please try again later.';
  }
  return err?.message || fallback;
}

export const loginUser = createAsyncThunk<
  User,
  { email: string; password: string },
  { rejectValue: string }
>('auth/loginUser', async (credentials, { rejectWithValue }) => {
  try {
    const { user } = await authApi.login(credentials);
    authApi.setStoredUser(user);
    return user;
  } catch (err: any) {
    if (err?.response?.status === 401) {
      return rejectWithValue(err.message || 'Invalid email or password.');
    }
    return rejectWithValue(connectionOrMessage(err, 'Login failed. Please try again.'));
  }
});

// Invite-only sign-up
export const registerUser = createAsyncThunk<
  User,
  {
    email: string;
    password: string;
    inviteToken: string;
    firstName?: string;
    lastName?: string;
  },
  { rejectValue: string }
>('auth/registerUser', async (data, { rejectWithValue }) => {
  try {
    const { user } = await authApi.register(data);
    authApi.setStoredUser(user);
    return user;
  } catch (err: any) {
    return rejectWithValue(connectionOrMessage(err, 'Registration failed. Please try again.'));
  }
});

/**
 * Load the caller's workspaces and pick the active one: the stored selection
 * if still a member, else the server default (`isDefault`).
 */
export const loadWorkspaces = createAsyncThunk<
  { workspaces: Workspace[]; activeWorkspaceId: string | null },
  void,
  { rejectValue: string }
>('auth/loadWorkspaces', async (_, { rejectWithValue }) => {
  try {
    const workspaces = await workspacesApi.listWorkspaces();
    const active = pickActiveWorkspace(workspaces);
    setActiveWorkspaceId(active?.id ?? null);
    return { workspaces, activeWorkspaceId: active?.id ?? null };
  } catch (err: any) {
    return rejectWithValue(err?.message || 'Failed to load workspaces');
  }
});

/** Switch workspace: make it the server default and send it as X-Workspace-Id from now on. */
export const switchWorkspace = createAsyncThunk<
  { workspaces: Workspace[]; activeWorkspaceId: string },
  string,
  { rejectValue: string }
>('auth/switchWorkspace', async (workspaceId, { rejectWithValue }) => {
  try {
    await workspacesApi.setDefaultWorkspace(workspaceId);
    setActiveWorkspaceId(workspaceId);
    const workspaces = await workspacesApi.listWorkspaces();
    return { workspaces, activeWorkspaceId: workspaceId };
  } catch (err: any) {
    return rejectWithValue(err?.message || 'Failed to switch workspace');
  }
});

const authSlice = createSlice({
  name: 'auth',
  initialState,
  reducers: {
    logout: (state) => {
      state.user = null;
      state.isAuthenticated = false;
      state.error = null;
      state.workspaces = [];
      state.activeWorkspaceId = null;
      state.workspacesError = null;
    },
    updateUser: (state, action: PayloadAction<Partial<User>>) => {
      if (state.user) {
        state.user = { ...state.user, ...action.payload };
        authApi.setStoredUser(state.user);
      }
    },
    setUser: (state, action: PayloadAction<User>) => {
      state.user = action.payload;
      state.isAuthenticated = true;
      state.error = null;
      authApi.setStoredUser(action.payload);
    },
    clearError: (state) => {
      state.error = null;
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(loginUser.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(loginUser.fulfilled, (state, action) => {
        state.loading = false;
        state.user = action.payload;
        state.isAuthenticated = true;
        state.error = null;
      })
      .addCase(loginUser.rejected, (state, action) => {
        state.loading = false;
        state.error = action.payload || 'Login failed.';
        state.isAuthenticated = false;
      })
      .addCase(registerUser.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(registerUser.fulfilled, (state, action) => {
        state.loading = false;
        state.user = action.payload;
        state.isAuthenticated = true;
        state.error = null;
      })
      .addCase(registerUser.rejected, (state, action) => {
        state.loading = false;
        state.error = action.payload || 'Registration failed.';
        state.isAuthenticated = false;
      })
      .addCase(loadWorkspaces.pending, (state) => {
        state.workspacesLoading = true;
        state.workspacesError = null;
      })
      .addCase(loadWorkspaces.fulfilled, (state, action) => {
        state.workspacesLoading = false;
        state.workspaces = action.payload.workspaces;
        state.activeWorkspaceId = action.payload.activeWorkspaceId;
      })
      .addCase(loadWorkspaces.rejected, (state, action) => {
        state.workspacesLoading = false;
        state.workspacesError = action.payload || 'Failed to load workspaces';
      })
      .addCase(switchWorkspace.fulfilled, (state, action) => {
        state.workspaces = action.payload.workspaces;
        state.activeWorkspaceId = action.payload.activeWorkspaceId;
      });
  },
});

export const {
  logout,
  updateUser,
  setUser,
  clearError,
} = authSlice.actions;

export default authSlice.reducer;
