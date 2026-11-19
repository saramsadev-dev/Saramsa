import { createSlice, PayloadAction } from '@reduxjs/toolkit';

/**
 * Selection state of the dashboard work-item list. The items themselves live
 * in the userStories slice (the displayed run's generation).
 */
interface WorkItemsState {
  selectedActions: string[];
}

const initialState: WorkItemsState = {
  selectedActions: [],
};

const workItemsSlice = createSlice({
  name: 'workItems',
  initialState,
  reducers: {
    toggleActionSelection: (state, action: PayloadAction<string>) => {
      const actionId = action.payload;
      if (state.selectedActions.includes(actionId)) {
        state.selectedActions = state.selectedActions.filter((id) => id !== actionId);
      } else {
        state.selectedActions.push(actionId);
      }
    },
    deselectActions: (state, action: PayloadAction<string[]>) => {
      const ids = new Set(action.payload);
      state.selectedActions = state.selectedActions.filter((id) => !ids.has(id));
    },
    clearSelectedActions: (state) => {
      state.selectedActions = [];
    },
  },
});

export const { toggleActionSelection, deselectActions, clearSelectedActions } = workItemsSlice.actions;

export default workItemsSlice.reducer;
