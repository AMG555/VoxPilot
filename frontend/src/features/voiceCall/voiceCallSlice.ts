import { createSlice, type PayloadAction } from '@reduxjs/toolkit';
import type { VoiceCallStatus } from '../../types/voxpilot';

export interface VoiceCallState {
  callOpen: boolean;
  connectionStatus: 'disconnected' | 'connecting' | 'connected' | 'error';
  status: VoiceCallStatus;
  searchDetail: string;
  muted: boolean;
  showCaptions: boolean;
  micLevel: number;
  speakerLevel: number;
  liveUserCaption: string;
  liveAssistantCaption: string;
  liveLanguage: string;
  liveLanguageSource: string;
}

const initialState: VoiceCallState = {
  callOpen: false,
  connectionStatus: 'disconnected',
  status: 'idle',
  searchDetail: '',
  muted: false,
  showCaptions: true,
  micLevel: 0,
  speakerLevel: 0,
  liveUserCaption: '',
  liveAssistantCaption: '',
  liveLanguage: '',
  liveLanguageSource: '',
};

const voiceCallSlice = createSlice({
  name: 'voiceCall',
  initialState,
  reducers: {
    openCall(state) {
      state.callOpen = true;
      state.muted = false;
      state.status = 'idle';
      state.searchDetail = '';
      state.micLevel = 0;
      state.speakerLevel = 0;
      state.liveUserCaption = '';
      state.liveAssistantCaption = '';
      state.liveLanguage = '';
      state.liveLanguageSource = '';
    },
    closeCall(state) {
      state.callOpen = false;
      state.status = 'idle';
      state.micLevel = 0;
      state.speakerLevel = 0;
    },
    setConnectionStatus(
      state,
      action: PayloadAction<VoiceCallState['connectionStatus']>,
    ) {
      state.connectionStatus = action.payload;
    },
    setCallStatus(
      state,
      action: PayloadAction<{ status: VoiceCallStatus; detail?: string }>,
    ) {
      state.status = action.payload.status;
      state.searchDetail = action.payload.detail ?? '';
    },
    toggleMuted(state) {
      state.muted = !state.muted;
      if (state.muted) state.micLevel = 0;
    },
    setMuted(state, action: PayloadAction<boolean>) {
      state.muted = action.payload;
      if (state.muted) state.micLevel = 0;
    },
    toggleCaptions(state) {
      state.showCaptions = !state.showCaptions;
    },
    setMicLevel(state, action: PayloadAction<number>) {
      state.micLevel = Math.max(0, Math.min(1, action.payload));
    },
    setSpeakerLevel(state, action: PayloadAction<number>) {
      state.speakerLevel = Math.max(0, Math.min(1, action.payload));
    },
    setLiveUserCaption(state, action: PayloadAction<string>) {
      state.liveUserCaption = action.payload;
      state.liveAssistantCaption = '';
    },
    setLiveLanguage(
      state,
      action: PayloadAction<{ language: string; source?: string }>,
    ) {
      state.liveLanguage = action.payload.language;
      state.liveLanguageSource = action.payload.source ?? '';
    },
    appendLiveAssistantCaption(state, action: PayloadAction<string>) {
      state.liveAssistantCaption += action.payload;
    },
    clearLiveCaptions(state) {
      state.liveUserCaption = '';
      state.liveAssistantCaption = '';
      state.liveLanguage = '';
      state.liveLanguageSource = '';
    },
  },
});

export const {
  openCall,
  closeCall,
  setConnectionStatus,
  setCallStatus,
  toggleMuted,
  setMuted,
  toggleCaptions,
  setMicLevel,
  setSpeakerLevel,
  setLiveUserCaption,
  setLiveLanguage,
  appendLiveAssistantCaption,
  clearLiveCaptions,
} = voiceCallSlice.actions;

export default voiceCallSlice.reducer;
