/**
 * Work items generated from the selected analysis run.
 *
 * A run's work items belong to a user story (one generation). The dashboard
 * shows the newest user story of the selected run and its work items.
 */

import { createSlice, PayloadAction, createAsyncThunk } from '@reduxjs/toolkit';
import * as workItemsApi from '@/lib/workItemsApi';
import type { UserStory, WorkItem } from '@/types/api';

export type { UserStory, WorkItem };

interface UserStoriesState {
  /** The generation whose items are shown (newest for the selected run). */
  story: UserStory | null;
  workItems: WorkItem[];
  /** Run the state belongs to, so a late response for another run is dropped. */
  runId: string | null;
  loading: boolean;
  error: string | null;
}

const initialState: UserStoriesState = {
  story: null,
  workItems: [],
  runId: null,
  loading: false,
  error: null,
};

/**
 * The newest generation of a run, waiting for it when it is still running.
 * Null when the run has never been turned into work items.
 */
async function latestStoryForRun(projectId: string, runId: string): Promise<UserStory | null> {
  const page = await workItemsApi.listUserStories(projectId, { analysisRunId: runId, limit: 20 });
  const stories = page.items;
  const live = stories.find((s) => s.status === 'queued' || s.status === 'running');
  if (live) return workItemsApi.waitForUserStory(projectId, live.id);
  return stories.find((s) => s.status === 'completed') ?? null;
}

/** Load the work items of a run's newest completed generation. */
export const fetchRunWorkItems = createAsyncThunk<
  { runId: string; story: UserStory | null; workItems: WorkItem[] },
  { projectId: string; runId: string },
  { rejectValue: string }
>('userStories/fetchRunWorkItems', async ({ projectId, runId }, { rejectWithValue }) => {
  try {
    const story = await latestStoryForRun(projectId, runId);
    if (!story) return { runId, story: null, workItems: [] };
    const workItems = await workItemsApi.listAllWorkItems(projectId, { userStoryId: story.id });
    return { runId, story, workItems };
  } catch (err: any) {
    return rejectWithValue(err?.message || 'Failed to load work items');
  }
});

const userStoriesSlice = createSlice({
  name: 'userStories',
  initialState,
  reducers: {
    /** Show a freshly generated user story and its items. */
    setRunWorkItems: (
      state,
      action: PayloadAction<{ runId: string; story: UserStory | null; workItems: WorkItem[] }>,
    ) => {
      state.runId = action.payload.runId;
      state.story = action.payload.story;
      state.workItems = action.payload.workItems;
      state.error = null;
    },
    /** Replace items the server returned after an edit/approve/push. */
    upsertWorkItems: (state, action: PayloadAction<WorkItem[]>) => {
      for (const item of action.payload) {
        const index = state.workItems.findIndex((w) => w.id === item.id);
        if (index >= 0) state.workItems[index] = item;
        else state.workItems.push(item);
      }
    },
    removeWorkItems: (state, action: PayloadAction<string[]>) => {
      const ids = new Set(action.payload);
      state.workItems = state.workItems.filter((w) => !ids.has(w.id));
    },
    clearCurrentProjectUserStories: () => initialState,
  },
  extraReducers: (builder) => {
    builder
      .addCase(fetchRunWorkItems.pending, (state, action) => {
        state.loading = true;
        state.error = null;
        if (state.runId !== action.meta.arg.runId) {
          state.runId = action.meta.arg.runId;
          state.story = null;
          state.workItems = [];
        }
      })
      .addCase(fetchRunWorkItems.fulfilled, (state, action) => {
        if (state.runId !== action.payload.runId) return;
        state.loading = false;
        state.story = action.payload.story;
        state.workItems = action.payload.workItems;
      })
      .addCase(fetchRunWorkItems.rejected, (state, action) => {
        if (state.runId !== action.meta.arg.runId) return;
        state.loading = false;
        state.error = action.payload || 'Failed to load work items';
      });
  },
});

export const { setRunWorkItems, upsertWorkItems, removeWorkItems, clearCurrentProjectUserStories } =
  userStoriesSlice.actions;

export default userStoriesSlice.reducer;
