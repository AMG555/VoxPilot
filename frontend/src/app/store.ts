import { configureStore } from '@reduxjs/toolkit';
import { voxpilotApi } from './api';
import chatReducer from '../features/chat/chatSlice';
import liveFrameReducer from '../features/vision/liveFrameSlice';
import voiceCallReducer from '../features/voiceCall/voiceCallSlice';

export function makeStore() {
  return configureStore({
    reducer: {
      [voxpilotApi.reducerPath]: voxpilotApi.reducer,
      chat: chatReducer,
      voiceCall: voiceCallReducer,
      liveFrame: liveFrameReducer,
    },
    middleware: (getDefaultMiddleware) =>
      getDefaultMiddleware().concat(voxpilotApi.middleware),
  });
}

export const store = makeStore();

export type AppStore = ReturnType<typeof makeStore>;
export type RootState = ReturnType<typeof store.getState>;
export type AppDispatch = typeof store.dispatch;
