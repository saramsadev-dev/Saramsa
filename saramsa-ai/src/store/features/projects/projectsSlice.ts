import { createSlice, createAsyncThunk, PayloadAction } from '@reduxjs/toolkit';
import { apiRequest, getApiErrorMessage } from '@/lib/apiRequest';
import { endpoints } from '@/lib/endpoints';
import type { WorkProvider } from '@/lib/providers';
import type { ApiProject, Page, ProjectExternalLink } from '@/types/api';

export type { ProjectExternalLink };
export type Project = ApiProject;

export interface ProjectsState {
  projects: Project[];
  currentProject: Project | null;
  loading: boolean;
  error: string | null;
  importing: boolean;
  importError: string | null;
}

const initialState: ProjectsState = {
  projects: [],
  currentProject: null,
  loading: false,
  error: null,
  importing: false,
  importError: null,
};

/** Link body sent to `POST/PATCH /projects`. */
export type ExternalLinkInput = {
  provider: WorkProvider;
  externalId: string;
  externalKey?: string | null;
  url?: string;
  integrationAccountId?: string | null;
};

function toLinkBody(link: ExternalLinkInput): ProjectExternalLink {
  return {
    provider: link.provider,
    externalId: link.externalId,
    externalKey: link.externalKey ?? null,
    url: link.url ?? '',
    integrationAccountId: link.integrationAccountId ?? null,
  };
}

/** Message for a failed create/link: 409 `conflict` means the external project is linked elsewhere. */
function linkErrorMessage(error: any, externalName: string | undefined, fallback: string): string {
  if (error?.apiCode === 'conflict' || error?.response?.status === 409) {
    return `Project "${externalName ?? 'this external project'}" is already linked to another project in this workspace`;
  }
  return getApiErrorMessage(error, fallback);
}

export const fetchProjects = createAsyncThunk<Project[], void, { rejectValue: string }>(
  'projects/fetchProjects',
  async (_, { rejectWithValue }) => {
    try {
      // The largest page the API serves; the selectors that read this list need every project.
      const response = await apiRequest('get', endpoints.projects.list(), { limit: 200 });
      return (response.data as Page<Project>).items;
    } catch (error) {
      return rejectWithValue(getApiErrorMessage(error, 'Failed to fetch projects'));
    }
  },
);

// Fire-and-forget: record that the user opened a project so the projects list
// can order by most-recently-viewed. Not awaited: navigation must not wait on
// (or fail because of) this request.
export const markProjectViewed = (projectId: string): void => {
  apiRequest('put', endpoints.projects.lastViewed(projectId)).catch((error) => {
    console.warn('Failed to record project view:', error);
  });
};

export const createProject = createAsyncThunk<
  Project,
  { name: string; description?: string; externalLinks?: ExternalLinkInput[] },
  { rejectValue: string }
>('projects/createProject', async (data, { rejectWithValue }) => {
  try {
    const response = await apiRequest('post', endpoints.projects.create(), {
      name: data.name,
      description: data.description ?? '',
      externalLinks: (data.externalLinks ?? []).map(toLinkBody),
    });
    return response.data as Project;
  } catch (error) {
    return rejectWithValue(linkErrorMessage(error, data.name, 'Failed to create project'));
  }
});

export const importProjectFromExternal = createAsyncThunk<
  Project,
  {
    provider: WorkProvider;
    integrationAccountId: string;
    externalProject: {
      id: string;
      name: string;
      description?: string;
      url?: string;
      key?: string | null;
    };
  },
  { rejectValue: string }
>('projects/importFromExternal', async (data, { rejectWithValue }) => {
  try {
    const response = await apiRequest('post', endpoints.projects.create(), {
      name: data.externalProject.name,
      description: data.externalProject.description ?? '',
      externalLinks: [
        toLinkBody({
          provider: data.provider,
          externalId: data.externalProject.id,
          externalKey: data.externalProject.key,
          url: data.externalProject.url,
          integrationAccountId: data.integrationAccountId,
        }),
      ],
    });
    return response.data as Project;
  } catch (error) {
    return rejectWithValue(linkErrorMessage(error, data.externalProject.name, 'Failed to import project'));
  }
});

export const updateProject = createAsyncThunk<
  Project,
  { id: string; name?: string; description?: string; status?: 'active' | 'archived'; externalLinks?: ExternalLinkInput[] },
  { rejectValue: string }
>('projects/updateProject', async (data, { rejectWithValue }) => {
  try {
    const body: Record<string, unknown> = {};
    if (data.name !== undefined) body.name = data.name;
    if (data.description !== undefined) body.description = data.description;
    if (data.status !== undefined) body.status = data.status;
    if (data.externalLinks !== undefined) body.externalLinks = data.externalLinks.map(toLinkBody);
    const response = await apiRequest('patch', endpoints.projects.detail(data.id), body);
    return response.data as Project;
  } catch (error) {
    return rejectWithValue(linkErrorMessage(error, undefined, 'Failed to update project'));
  }
});

export const deleteProject = createAsyncThunk<string, string, { rejectValue: string }>(
  'projects/deleteProject',
  async (projectId, { rejectWithValue }) => {
    try {
      await apiRequest('delete', endpoints.projects.detail(projectId));
      return projectId;
    } catch (error) {
      return rejectWithValue(getApiErrorMessage(error, 'Failed to delete project'));
    }
  },
);

function upsert(projects: Project[], project: Project): void {
  const index = projects.findIndex((p) => p.id === project.id);
  if (index === -1) projects.push(project);
  else projects[index] = project;
}

const projectsSlice = createSlice({
  name: 'projects',
  initialState,
  reducers: {
    setCurrentProject: (state, action: PayloadAction<Project | null>) => {
      state.currentProject = action.payload;
    },
    clearError: (state) => {
      state.error = null;
      state.importError = null;
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(fetchProjects.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(fetchProjects.fulfilled, (state, action) => {
        state.loading = false;
        state.projects = action.payload;
      })
      .addCase(fetchProjects.rejected, (state, action) => {
        state.loading = false;
        state.error = action.payload || action.error?.message || 'Failed to fetch projects';
      })

      .addCase(createProject.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(createProject.fulfilled, (state, action) => {
        state.loading = false;
        upsert(state.projects, action.payload);
      })
      .addCase(createProject.rejected, (state, action) => {
        state.loading = false;
        state.error = action.payload || action.error?.message || 'Failed to create project';
      })

      .addCase(importProjectFromExternal.pending, (state) => {
        state.importing = true;
        state.importError = null;
      })
      .addCase(importProjectFromExternal.fulfilled, (state, action) => {
        state.importing = false;
        upsert(state.projects, action.payload);
      })
      .addCase(importProjectFromExternal.rejected, (state, action) => {
        state.importing = false;
        state.importError = action.payload || action.error.message || 'Failed to import project';
      })

      .addCase(updateProject.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(updateProject.fulfilled, (state, action) => {
        state.loading = false;
        const index = state.projects.findIndex((p) => p.id === action.payload.id);
        if (index !== -1) state.projects[index] = action.payload;
        if (state.currentProject?.id === action.payload.id) state.currentProject = action.payload;
      })
      .addCase(updateProject.rejected, (state, action) => {
        state.loading = false;
        state.error = action.payload || action.error.message || 'Failed to update project';
      })

      .addCase(deleteProject.fulfilled, (state, action) => {
        state.projects = state.projects.filter((p) => p.id !== action.payload);
        if (state.currentProject?.id === action.payload) {
          state.currentProject = null;
        }
      });
  },
});

export const { setCurrentProject, clearError } = projectsSlice.actions;
export default projectsSlice.reducer;
