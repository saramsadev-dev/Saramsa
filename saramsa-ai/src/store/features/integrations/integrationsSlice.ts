import { createSlice, createAsyncThunk } from '@reduxjs/toolkit';
import { apiRequest, getApiErrorMessage } from '@/lib/apiRequest';
import { endpoints } from '@/lib/endpoints';
import type { WorkProvider } from '@/lib/providers';
import type {
  ConnectionTestResult,
  ExternalProject as ApiExternalProject,
  FeedbackSource,
  IntegrationAccount,
  Page,
  SlackChannel,
} from '@/types/api';

export type { ConnectionTestResult, FeedbackSource, IntegrationAccount, SlackChannel };

/** An external project as listed by `GET /integrations/{accountId}/projects`, tagged with its provider. */
export type ExternalProject = ApiExternalProject & { provider?: WorkProvider };

/** Body of `POST /integrations` per provider. */
export type ConnectIntegrationBody =
  | { provider: 'azure'; organization: string; token: string }
  | { provider: 'jira'; domain: string; email: string; token: string }
  | { provider: 'asana'; token: string; workspaceGid: string }
  | { provider: 'linear'; token: string };

export interface IntegrationsState {
  accounts: IntegrationAccount[];
  externalProjects: ExternalProject[];
  slackChannels: SlackChannel[];
  feedbackSources: FeedbackSource[];
  loading: boolean;
  error: string | null;
  testingConnection: { [accountId: string]: boolean };
  /** Result of the last connection test per account (`POST /integrations/{id}/test`). */
  testResults: { [accountId: string]: ConnectionTestResult };
  fetchingProjects: { [provider: string]: boolean };
  fetchingChannels: boolean;
  fetchingSources: boolean;
  creatingSource: boolean;
  syncingSource: { [sourceId: string]: boolean };
}

const initialState: IntegrationsState = {
  accounts: [],
  externalProjects: [],
  slackChannels: [],
  feedbackSources: [],
  loading: false,
  error: null,
  testingConnection: {},
  testResults: {},
  fetchingProjects: {},
  fetchingChannels: false,
  fetchingSources: false,
  creatingSource: false,
  syncingSource: {},
};

export async function listIntegrationAccounts(): Promise<IntegrationAccount[]> {
  const response = await apiRequest('get', endpoints.integrations.list());
  return (response.data as Page<IntegrationAccount>).items;
}

/** Connect (or replace the credentials of) the workspace's account for a provider. */
export async function connectIntegration(body: ConnectIntegrationBody): Promise<IntegrationAccount> {
  const response = await apiRequest('post', endpoints.integrations.create(), body);
  return response.data as IntegrationAccount;
}

export async function listExternalProjects(accountId: string): Promise<ApiExternalProject[]> {
  const response = await apiRequest('get', endpoints.integrations.projects(accountId));
  return (response.data as Page<ApiExternalProject>).items;
}

export async function listAsanaWorkspaces(token: string): Promise<Array<{ id: string; name: string }>> {
  const response = await apiRequest('post', endpoints.integrations.asanaWorkspaces(), { token });
  return (response.data as Page<{ id: string; name: string }>).items;
}

export const fetchIntegrationAccounts = createAsyncThunk<IntegrationAccount[], void, { rejectValue: string }>(
  'integrations/fetchAccounts',
  async (_, { rejectWithValue }) => {
    try {
      return await listIntegrationAccounts();
    } catch (error) {
      return rejectWithValue(getApiErrorMessage(error, 'Failed to fetch integration accounts'));
    }
  },
);

export const createIntegrationAccount = createAsyncThunk<IntegrationAccount, ConnectIntegrationBody, { rejectValue: string }>(
  'integrations/createAccount',
  async (body, { rejectWithValue }) => {
    try {
      return await connectIntegration(body);
    } catch (error) {
      return rejectWithValue(getApiErrorMessage(error, 'Failed to connect integration'));
    }
  },
);

export const deleteIntegrationAccount = createAsyncThunk<string, string, { rejectValue: string }>(
  'integrations/deleteAccount',
  async (accountId, { rejectWithValue }) => {
    try {
      await apiRequest('delete', endpoints.integrations.detail(accountId));
      return accountId;
    } catch (error) {
      return rejectWithValue(getApiErrorMessage(error, 'Failed to remove integration'));
    }
  },
);

export const testIntegrationConnection = createAsyncThunk<
  { accountId: string; result: ConnectionTestResult },
  string,
  { rejectValue: string }
>('integrations/testConnection', async (accountId, { rejectWithValue }) => {
  try {
    const response = await apiRequest('post', endpoints.integrations.test(accountId));
    return { accountId, result: response.data as ConnectionTestResult };
  } catch (error) {
    return rejectWithValue(getApiErrorMessage(error, 'Connection test failed'));
  }
});

export const fetchExternalProjects = createAsyncThunk<
  ExternalProject[],
  { provider: WorkProvider; accountId: string },
  { rejectValue: string }
>('integrations/fetchExternalProjects', async (data, { rejectWithValue }) => {
  try {
    const projects = await listExternalProjects(data.accountId);
    return projects.map((project) => ({ ...project, provider: data.provider }));
  } catch (error) {
    return rejectWithValue(getApiErrorMessage(error, 'Failed to fetch external projects'));
  }
});

export const fetchSlackChannels = createAsyncThunk<SlackChannel[], { accountId: string }, { rejectValue: string }>(
  'integrations/fetchSlackChannels',
  async (data, { rejectWithValue }) => {
    try {
      const response = await apiRequest('get', endpoints.integrations.slackChannels(data.accountId));
      return (response.data as Page<SlackChannel>).items;
    } catch (error) {
      return rejectWithValue(getApiErrorMessage(error, 'Failed to fetch Slack channels'));
    }
  },
);

export const fetchFeedbackSources = createAsyncThunk<FeedbackSource[], { projectId: string }, { rejectValue: string }>(
  'integrations/fetchFeedbackSources',
  async (data, { rejectWithValue }) => {
    try {
      const response = await apiRequest('get', endpoints.feedback.sources(data.projectId));
      return (response.data as Page<FeedbackSource>).items;
    } catch (error) {
      return rejectWithValue(getApiErrorMessage(error, 'Failed to fetch feedback sources'));
    }
  },
);

/** One source per Slack channel; its messages sync into dataset `datasetId`. */
export const createFeedbackSource = createAsyncThunk<
  FeedbackSource,
  { projectId: string; integrationAccountId: string; channelId: string; channelName: string },
  { rejectValue: string }
>('integrations/createFeedbackSource', async (data, { rejectWithValue }) => {
  try {
    const response = await apiRequest('post', endpoints.feedback.sources(data.projectId), {
      provider: 'slack',
      integrationAccountId: data.integrationAccountId,
      channelId: data.channelId,
      channelName: data.channelName,
    });
    return response.data as FeedbackSource;
  } catch (error) {
    return rejectWithValue(getApiErrorMessage(error, 'Failed to create feedback source'));
  }
});

export const deleteFeedbackSource = createAsyncThunk<
  string,
  { projectId: string; sourceId: string },
  { rejectValue: string }
>('integrations/deleteFeedbackSource', async (data, { rejectWithValue }) => {
  try {
    await apiRequest('delete', endpoints.feedback.source(data.projectId, data.sourceId));
    return data.sourceId;
  } catch (error) {
    return rejectWithValue(getApiErrorMessage(error, 'Failed to remove feedback source'));
  }
});

/** Queue a sync (202 `{sourceIds}`); poll the source for `lastSyncedAt` / `lastSyncError`. */
export const syncFeedbackSource = createAsyncThunk<
  { sourceId: string; sourceIds: string[] },
  { projectId: string; sourceId: string },
  { rejectValue: string }
>('integrations/syncFeedbackSource', async (data, { rejectWithValue }) => {
  try {
    const response = await apiRequest('post', endpoints.feedback.syncSource(data.projectId, data.sourceId));
    return { sourceId: data.sourceId, sourceIds: (response.data?.sourceIds as string[]) ?? [data.sourceId] };
  } catch (error) {
    return rejectWithValue(getApiErrorMessage(error, 'Failed to sync feedback source'));
  }
});

const integrationsSlice = createSlice({
  name: 'integrations',
  initialState,
  reducers: {
    clearError: (state) => {
      state.error = null;
    },
    clearExternalProjects: (state) => {
      state.externalProjects = [];
    },
    clearSlackChannels: (state) => {
      state.slackChannels = [];
    },
    clearFeedbackSources: (state) => {
      state.feedbackSources = [];
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(fetchIntegrationAccounts.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(fetchIntegrationAccounts.fulfilled, (state, action) => {
        state.loading = false;
        state.accounts = action.payload;
      })
      .addCase(fetchIntegrationAccounts.rejected, (state, action) => {
        state.loading = false;
        state.error = action.payload || action.error.message || 'Failed to fetch integration accounts';
      })

      .addCase(createIntegrationAccount.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(createIntegrationAccount.fulfilled, (state, action) => {
        state.loading = false;
        // Connecting a provider the workspace already has replaces that account.
        state.accounts = state.accounts.filter(
          (acc) => acc.id !== action.payload.id && acc.provider !== action.payload.provider,
        );
        state.accounts.push(action.payload);
      })
      .addCase(createIntegrationAccount.rejected, (state, action) => {
        state.loading = false;
        state.error = action.payload || action.error.message || 'Failed to connect integration';
      })

      .addCase(deleteIntegrationAccount.fulfilled, (state, action) => {
        state.accounts = state.accounts.filter((acc) => acc.id !== action.payload);
        delete state.testResults[action.payload];
      })

      .addCase(testIntegrationConnection.pending, (state, action) => {
        state.testingConnection[action.meta.arg] = true;
      })
      .addCase(testIntegrationConnection.fulfilled, (state, action) => {
        state.testingConnection[action.payload.accountId] = false;
        state.testResults[action.payload.accountId] = action.payload.result;
      })
      .addCase(testIntegrationConnection.rejected, (state, action) => {
        const accountId = action.meta.arg;
        state.testingConnection[accountId] = false;
        state.testResults[accountId] = { ok: false, message: action.payload || 'Connection test failed' };
      })

      .addCase(fetchExternalProjects.pending, (state, action) => {
        state.fetchingProjects[action.meta.arg.provider] = true;
        state.error = null;
      })
      .addCase(fetchExternalProjects.fulfilled, (state, action) => {
        state.fetchingProjects[action.meta.arg.provider] = false;
        state.externalProjects = action.payload;
      })
      .addCase(fetchExternalProjects.rejected, (state, action) => {
        state.fetchingProjects[action.meta.arg.provider] = false;
        state.error = action.payload || action.error.message || 'Failed to fetch external projects';
      })

      .addCase(fetchSlackChannels.pending, (state) => {
        state.fetchingChannels = true;
        state.error = null;
      })
      .addCase(fetchSlackChannels.fulfilled, (state, action) => {
        state.fetchingChannels = false;
        state.slackChannels = action.payload;
      })
      .addCase(fetchSlackChannels.rejected, (state, action) => {
        state.fetchingChannels = false;
        state.error = action.payload || action.error.message || 'Failed to fetch Slack channels';
      })

      .addCase(fetchFeedbackSources.pending, (state) => {
        state.fetchingSources = true;
        state.error = null;
      })
      .addCase(fetchFeedbackSources.fulfilled, (state, action) => {
        state.fetchingSources = false;
        state.feedbackSources = action.payload;
      })
      .addCase(fetchFeedbackSources.rejected, (state, action) => {
        state.fetchingSources = false;
        state.error = action.payload || action.error.message || 'Failed to fetch feedback sources';
      })

      .addCase(createFeedbackSource.pending, (state) => {
        state.creatingSource = true;
        state.error = null;
      })
      .addCase(createFeedbackSource.fulfilled, (state, action) => {
        state.creatingSource = false;
        state.feedbackSources.push(action.payload);
      })
      .addCase(createFeedbackSource.rejected, (state, action) => {
        state.creatingSource = false;
        state.error = action.payload || action.error.message || 'Failed to create feedback source';
      })

      .addCase(deleteFeedbackSource.fulfilled, (state, action) => {
        state.feedbackSources = state.feedbackSources.filter((s) => s.id !== action.payload);
      })

      .addCase(syncFeedbackSource.pending, (state, action) => {
        state.syncingSource[action.meta.arg.sourceId] = true;
        state.error = null;
      })
      .addCase(syncFeedbackSource.fulfilled, (state, action) => {
        state.syncingSource[action.payload.sourceId] = false;
      })
      .addCase(syncFeedbackSource.rejected, (state, action) => {
        state.syncingSource[action.meta.arg.sourceId] = false;
        state.error = action.payload || action.error.message || 'Failed to sync feedback source';
      });
  },
});

export const { clearError, clearExternalProjects, clearSlackChannels, clearFeedbackSources } = integrationsSlice.actions;
export default integrationsSlice.reducer;
