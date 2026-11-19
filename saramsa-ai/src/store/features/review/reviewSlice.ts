import { createSlice, PayloadAction, createAsyncThunk } from '@reduxjs/toolkit';
import * as workItemsApi from '@/lib/workItemsApi';
import type {
  DismissReason,
  WorkItem,
  WorkItemPriority,
  WorkItemStats,
  WorkItemStatus,
  WorkItemUpdate,
} from '@/types/api';

/** A work item in the review queue. */
export type ReviewCandidate = WorkItem;
export type ReviewStats = WorkItemStats;

interface ReviewFilters {
  status: WorkItemStatus | '';
  priority: WorkItemPriority | '';
  featureKey: string;
}

interface ReviewState {
  candidates: ReviewCandidate[];
  stats: ReviewStats | null;
  filters: ReviewFilters;
  selectedIds: string[];
  loading: boolean;
  statsLoading: boolean;
  error: string | null;
}

const initialState: ReviewState = {
  candidates: [],
  stats: null,
  filters: {
    status: 'pending',
    priority: '',
    featureKey: '',
  },
  selectedIds: [],
  loading: false,
  statsLoading: false,
  error: null,
};

export const fetchCandidates = createAsyncThunk<
  ReviewCandidate[],
  { projectId: string; filters?: Partial<ReviewFilters> }
>('review/fetchCandidates', async ({ projectId, filters }) => {
  return workItemsApi.listAllWorkItems(projectId, {
    status: filters?.status || undefined,
    priority: filters?.priority || undefined,
    featureKey: filters?.featureKey || undefined,
  });
});

export const fetchReviewStats = createAsyncThunk<ReviewStats, string>(
  'review/fetchStats',
  async (projectId) => workItemsApi.getWorkItemStats(projectId),
);

/** Approve (optionally saving edits first). Approving no longer pushes to the tracker. */
export const approveCandidate = createAsyncThunk<
  { candidateId: string; item: WorkItem },
  { candidateId: string; projectId: string; edits?: WorkItemUpdate }
>('review/approve', async ({ candidateId, projectId, edits }) => {
  if (edits && Object.keys(edits).length > 0) {
    await workItemsApi.updateWorkItem(projectId, candidateId, edits);
  }
  const item = await workItemsApi.approveWorkItem(projectId, candidateId);
  return { candidateId, item };
});

export const dismissCandidate = createAsyncThunk<
  { candidateId: string; item: WorkItem },
  { candidateId: string; projectId: string; reason: DismissReason }
>('review/dismiss', async ({ candidateId, projectId, reason }) => {
  const item = await workItemsApi.dismissWorkItem(projectId, candidateId, reason);
  return { candidateId, item };
});

export const snoozeCandidate = createAsyncThunk<
  { candidateId: string; item: WorkItem },
  { candidateId: string; projectId: string; snoozeDays: number }
>('review/snooze', async ({ candidateId, projectId, snoozeDays }) => {
  const item = await workItemsApi.snoozeWorkItem(projectId, candidateId, snoozeDays);
  return { candidateId, item };
});

export const batchApprove = createAsyncThunk<
  { candidateIds: string[]; items: WorkItem[]; notFound: string[] },
  { candidateIds: string[]; projectId: string }
>('review/batchApprove', async ({ candidateIds, projectId }) => {
  const res = await workItemsApi.bulkApproveWorkItems(projectId, candidateIds);
  return { candidateIds, ...res };
});

/**
 * Merge one item into another: the source becomes status 'merged' and its
 * evidence is added to the target's.
 */
export const mergeCandidates = createAsyncThunk<
  { sourceId: string; targetId: string; target: WorkItem },
  { sourceId: string; targetId: string; projectId: string }
>('review/merge', async ({ sourceId, targetId, projectId }) => {
  const target = await workItemsApi.mergeWorkItems(projectId, sourceId, targetId);
  return { sourceId, targetId, target };
});

/** Save edits without changing the review status. */
export const saveCandidateEdits = createAsyncThunk<
  WorkItem,
  { candidateId: string; projectId: string; edits: WorkItemUpdate }
>('review/saveEdits', async ({ candidateId, projectId, edits }) =>
  workItemsApi.updateWorkItem(projectId, candidateId, edits),
);

const removeCandidate = (state: ReviewState, id: string) => {
  state.candidates = state.candidates.filter((c) => c.id !== id);
  state.selectedIds = state.selectedIds.filter((s) => s !== id);
};

const reviewSlice = createSlice({
  name: 'review',
  initialState,
  reducers: {
    setFilters(state, action: PayloadAction<Partial<ReviewFilters>>) {
      state.filters = { ...state.filters, ...action.payload };
    },
    toggleSelected(state, action: PayloadAction<string>) {
      const id = action.payload;
      if (state.selectedIds.includes(id)) {
        state.selectedIds = state.selectedIds.filter((i) => i !== id);
      } else {
        state.selectedIds.push(id);
      }
    },
    clearSelected(state) {
      state.selectedIds = [];
    },
    selectAll(state) {
      state.selectedIds = state.candidates.map((c) => c.id);
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(fetchCandidates.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(fetchCandidates.fulfilled, (state, action) => {
        state.loading = false;
        state.candidates = action.payload;
      })
      .addCase(fetchCandidates.rejected, (state, action) => {
        state.loading = false;
        state.error = action.error.message || 'Failed to fetch work items';
      })
      .addCase(fetchReviewStats.pending, (state) => {
        state.statsLoading = true;
        state.error = null;
      })
      .addCase(fetchReviewStats.fulfilled, (state, action) => {
        state.statsLoading = false;
        state.stats = action.payload;
      })
      .addCase(fetchReviewStats.rejected, (state, action) => {
        state.statsLoading = false;
        state.error = action.error.message || 'Failed to load review stats';
      })
      .addCase(approveCandidate.fulfilled, (state, action) => {
        removeCandidate(state, action.payload.candidateId);
      })
      .addCase(approveCandidate.rejected, (state, action) => {
        state.error = action.error.message || 'Failed to approve work item';
      })
      .addCase(dismissCandidate.fulfilled, (state, action) => {
        removeCandidate(state, action.payload.candidateId);
      })
      .addCase(dismissCandidate.rejected, (state, action) => {
        state.error = action.error.message || 'Failed to dismiss work item';
      })
      .addCase(snoozeCandidate.fulfilled, (state, action) => {
        removeCandidate(state, action.payload.candidateId);
      })
      .addCase(snoozeCandidate.rejected, (state, action) => {
        state.error = action.error.message || 'Failed to snooze work item';
      })
      .addCase(batchApprove.fulfilled, (state, action) => {
        const ids = new Set(action.payload.items.map((i) => i.id));
        state.candidates = state.candidates.filter((c) => !ids.has(c.id));
        state.selectedIds = [];
      })
      .addCase(batchApprove.rejected, (state, action) => {
        state.error = action.error.message || 'Failed to approve selected work items';
      })
      .addCase(mergeCandidates.fulfilled, (state, action) => {
        // Only the source leaves the queue (it becomes 'merged'); the target
        // stays, now carrying both evidence sets.
        removeCandidate(state, action.payload.sourceId);
        const idx = state.candidates.findIndex((c) => c.id === action.payload.targetId);
        if (idx >= 0) state.candidates[idx] = action.payload.target;
      })
      .addCase(mergeCandidates.rejected, (state, action) => {
        state.error = action.error.message || 'Failed to merge work items';
      })
      .addCase(saveCandidateEdits.fulfilled, (state, action) => {
        const idx = state.candidates.findIndex((c) => c.id === action.payload.id);
        if (idx >= 0) state.candidates[idx] = action.payload;
      })
      .addCase(saveCandidateEdits.rejected, (state, action) => {
        state.error = action.error.message || 'Failed to save work item';
      });
  },
});

export const { setFilters, toggleSelected, clearSelected, selectAll } = reviewSlice.actions;
export default reviewSlice.reducer;
