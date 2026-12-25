import { createSlice, type PayloadAction } from '@reduxjs/toolkit';
import type { LiveFrameSource } from '../../types/voxpilot';

export interface LiveFrameState {
  active: boolean;
  source: LiveFrameSource | null;
  paused: boolean;
  changed: boolean;
  lastCapturedAt: string | null;
  previewUrl: string | null;
  sizeBytes: number;
  error: string | null;
}

const initialState: LiveFrameState = {
  active: false,
  source: null,
  paused: false,
  changed: false,
  lastCapturedAt: null,
  previewUrl: null,
  sizeBytes: 0,
  error: null,
};

const liveFrameSlice = createSlice({
  name: 'liveFrame',
  initialState,
  reducers: {
    startLiveShare(state, action: PayloadAction<{ source: LiveFrameSource }>) {
      state.active = true;
      state.source = action.payload.source;
      state.paused = false;
      state.changed = false;
      state.error = null;
    },
    updateLivePreview(
      state,
      action: PayloadAction<{ previewUrl: string; sizeBytes: number; changed: boolean }>,
    ) {
      state.previewUrl = action.payload.previewUrl;
      state.sizeBytes = action.payload.sizeBytes;
      state.changed = action.payload.changed;
      state.lastCapturedAt = new Date().toISOString();
      state.error = null;
    },
    setLivePaused(state, action: PayloadAction<boolean>) {
      state.paused = action.payload;
    },
    clearLiveChanged(state) {
      state.changed = false;
    },
    setLiveError(state, action: PayloadAction<string | null>) {
      state.error = action.payload;
    },
    stopLiveShare(state) {
      state.active = false;
      state.source = null;
      state.paused = false;
      state.changed = false;
      state.lastCapturedAt = null;
      state.previewUrl = null;
      state.sizeBytes = 0;
      state.error = null;
    },
  },
});

export const {
  startLiveShare,
  updateLivePreview,
  setLivePaused,
  clearLiveChanged,
  setLiveError,
  stopLiveShare,
} = liveFrameSlice.actions;

export default liveFrameSlice.reducer;
