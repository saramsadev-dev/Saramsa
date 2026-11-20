import { combineReducers } from '@reduxjs/toolkit';
import authReducer from './features/auth/authSlice';
import analysisReducer from './features/analysis/analysisSlice';
import integrationsReducer from './features/integrations/integrationsSlice';
import projectsReducer from './features/projects/projectsSlice';
import userStoriesReducer from './features/userStories/userStoriesSlice';

const rootReducer = combineReducers({
  auth: authReducer,
  analysis: analysisReducer,
  integrations: integrationsReducer,
  projects: projectsReducer,
  userStories: userStoriesReducer,
});

export type RootState = ReturnType<typeof rootReducer>;
export default rootReducer;
