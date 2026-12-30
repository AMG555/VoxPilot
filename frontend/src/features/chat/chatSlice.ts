import { createSlice, type PayloadAction } from '@reduxjs/toolkit';
import type {
  Attachment,
  ChatMessage,
  Citation,
  PendingAttachment,
  SessionStats,
  SettingsTab,
  ToolStatus,
  TurnMetrics,
  UiNotice,
  VoiceRoute,
} from '../../types/voxpilot';

const STORAGE_KEYS = {
  activeConversationId: 'voxpilot.activeConversationId',
  voiceId: 'voxpilot.voiceId',
  rate: 'voxpilot.rate',
  webSearch: 'voxpilot.webSearch',
  speakInChat: 'voxpilot.speakInChat',
  token: 'voxpilot.accessToken',
  theme: 'voxpilot.theme',
} as const;

function readStorage(key: string, fallback: string): string {
  try {
    return window.localStorage.getItem(key) ?? fallback;
  } catch {
    return fallback;
  }
}

function writeStorage(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    /* ignore storage quota failures */
  }
}

export interface SessionConfigPayload {
  languageDirective?: string;
  llmProviderId?: string | null;
  llmModel?: string | null;
  resolvedLlmProviderId?: string | null;
  resolvedLlmModel?: string | null;
}

export interface ChatState {
  activeConversationId: string | null;
  messages: ChatMessage[];
  pendingAttachments: PendingAttachment[];
  streamingText: string;
  streamingTurnId: number | null;
  activeTool: ToolStatus | null;
  selectedVoiceId: string;
  rate: number;
  webSearchEnabled: boolean;
  speakInChatMode: boolean;
  accessToken: string;
  theme: 'dark' | 'light';
  sidebarOpen: boolean;
  voiceModalOpen: boolean;
  settingsOpen: boolean;
  settingsTab: SettingsTab;
  modelPickerOpen: boolean;
  languageDirective: string;
  conversationLlmProviderId: string | null;
  conversationLlmModel: string | null;
  resolvedLlmProviderId: string | null;
  resolvedLlmModel: string | null;
  configNonce: number;
  lastVoiceRoute: VoiceRoute | null;
  fallbackRoute: VoiceRoute | null;
  lastMetrics: TurnMetrics | null;
  sessionStats: SessionStats;
  notices: UiNotice[];
}

const EMPTY_STATS: SessionStats = {
  turnCount: 0,
  totalPromptTokens: 0,
  totalCompletionTokens: 0,
  totalLlmCostUsd: 0,
  totalSpeechAudioSeconds: 0,
  recentTurns: [],
};

const initialState: ChatState = {
  activeConversationId: readStorage(STORAGE_KEYS.activeConversationId, '') || null,
  messages: [],
  pendingAttachments: [],
  streamingText: '',
  streamingTurnId: null,
  activeTool: null,
  selectedVoiceId: readStorage(STORAGE_KEYS.voiceId, 'kokoro-af_heart'),
  rate: Number(readStorage(STORAGE_KEYS.rate, '1')) || 1.0,
  webSearchEnabled: readStorage(STORAGE_KEYS.webSearch, 'true') !== 'false',
  speakInChatMode: readStorage(STORAGE_KEYS.speakInChat, 'false') === 'true',
  accessToken: readStorage(STORAGE_KEYS.token, ''),
  theme: readStorage(STORAGE_KEYS.theme, 'dark') === 'light' ? 'light' : 'dark',
  sidebarOpen: false,
  voiceModalOpen: false,
  settingsOpen: false,
  settingsTab: 'general',
  modelPickerOpen: false,
  languageDirective: 'auto',
  conversationLlmProviderId: null,
  conversationLlmModel: null,
  resolvedLlmProviderId: null,
  resolvedLlmModel: null,
  configNonce: 0,
  lastVoiceRoute: null,
  fallbackRoute: null,
  lastMetrics: null,
  sessionStats: EMPTY_STATS,
  notices: [],
};

const chatSlice = createSlice({
  name: 'chat',
  initialState,
  reducers: {
    setActiveConversation(
      state,
      action: PayloadAction<{ id: string | null; messages?: ChatMessage[] }>,
    ) {
      state.activeConversationId = action.payload.id;
      try {
        if (action.payload.id) {
          window.localStorage.setItem(STORAGE_KEYS.activeConversationId, action.payload.id);
        } else {
          window.localStorage.removeItem(STORAGE_KEYS.activeConversationId);
        }
      } catch {
        /* ignore storage quota failures */
      }
      state.messages = action.payload.messages ?? [];
      state.pendingAttachments = [];
      state.streamingText = '';
      state.streamingTurnId = null;
      state.activeTool = null;
      state.lastVoiceRoute = null;
      state.fallbackRoute = null;
    },
    setMessages(state, action: PayloadAction<ChatMessage[]>) {
      state.messages = action.payload;
    },
    appendUserMessage(
      state,
      action: PayloadAction<{
        id: string;
        text: string;
        language?: string;
        attachments?: Attachment[];
      }>,
    ) {
      const convId = state.activeConversationId ?? 'pending';
      state.messages.push({
        id: action.payload.id,
        conversation_id: convId,
        role: 'user',
        content: action.payload.text,
        language: action.payload.language ?? 'en',
        attachments: action.payload.attachments ?? [],
        citations: [],
        created_at: new Date().toISOString(),
      });
    },
    addPendingAttachments(state, action: PayloadAction<PendingAttachment[]>) {
      state.pendingAttachments = [...state.pendingAttachments, ...action.payload];
    },
    removePendingAttachment(state, action: PayloadAction<string>) {
      state.pendingAttachments = state.pendingAttachments.filter(
        (item) => item.localId !== action.payload,
      );
    },
    clearPendingAttachments(state) {
      state.pendingAttachments = [];
    },
    appendAssistantDelta(
      state,
      action: PayloadAction<{ turnId: number; delta: string }>,
    ) {
      if (state.streamingTurnId !== action.payload.turnId) {
        state.streamingTurnId = action.payload.turnId;
        state.streamingText = action.payload.delta;
      } else {
        state.streamingText += action.payload.delta;
      }
    },
    finalizeAssistantMessage(
      state,
      action: PayloadAction<{
        messageId: string;
        text: string;
        citations: Citation[];
        language?: string;
        llmProviderId?: string | null;
        llmModel?: string | null;
        voiceRoute?: VoiceRoute | null;
      }>,
    ) {
      const convId = state.activeConversationId ?? 'pending';
      state.messages.push({
        id: action.payload.messageId,
        conversation_id: convId,
        role: 'assistant',
        content: action.payload.text,
        language: action.payload.language,
        llm_provider_id: action.payload.llmProviderId ?? null,
        llm_model: action.payload.llmModel ?? null,
        voice_route: action.payload.voiceRoute ?? state.lastVoiceRoute ?? null,
        citations: action.payload.citations,
        created_at: new Date().toISOString(),
      });
      state.streamingText = '';
      state.streamingTurnId = null;
      state.activeTool = null;
    },
    clearStreaming(state) {
      if (state.streamingText.trim()) {
        const convId = state.activeConversationId ?? 'pending';
        state.messages.push({
          id: `interrupted-${Date.now()}`,
          conversation_id: convId,
          role: 'assistant',
          content: state.streamingText,
          citations: [],
          created_at: new Date().toISOString(),
        });
      }
      state.streamingText = '';
      state.streamingTurnId = null;
      state.activeTool = null;
    },
    setActiveTool(state, action: PayloadAction<ToolStatus | null>) {
      state.activeTool = action.payload;
    },
    setSelectedVoiceId(state, action: PayloadAction<string>) {
      state.selectedVoiceId = action.payload;
      writeStorage(STORAGE_KEYS.voiceId, action.payload);
    },
    setRate(state, action: PayloadAction<number>) {
      const clamped = Math.min(1.5, Math.max(0.75, Math.round(action.payload * 20) / 20));
      state.rate = clamped;
      writeStorage(STORAGE_KEYS.rate, String(clamped));
    },
    setWebSearchEnabled(state, action: PayloadAction<boolean>) {
      state.webSearchEnabled = action.payload;
      writeStorage(STORAGE_KEYS.webSearch, String(action.payload));
    },
    setSpeakInChatMode(state, action: PayloadAction<boolean>) {
      state.speakInChatMode = action.payload;
      writeStorage(STORAGE_KEYS.speakInChat, String(action.payload));
    },
    setAccessToken(state, action: PayloadAction<string>) {
      state.accessToken = action.payload.trim();
      writeStorage(STORAGE_KEYS.token, state.accessToken);
    },
    toggleTheme(state) {
      state.theme = state.theme === 'dark' ? 'light' : 'dark';
      writeStorage(STORAGE_KEYS.theme, state.theme);
    },
    setSidebarOpen(state, action: PayloadAction<boolean>) {
      state.sidebarOpen = action.payload;
    },
    setVoiceModalOpen(state, action: PayloadAction<boolean>) {
      state.voiceModalOpen = action.payload;
    },
    setSettingsOpen(state, action: PayloadAction<boolean>) {
      state.settingsOpen = action.payload;
    },
    setSettingsTab(state, action: PayloadAction<SettingsTab>) {
      state.settingsTab = action.payload;
    },
    setModelPickerOpen(state, action: PayloadAction<boolean>) {
      state.modelPickerOpen = action.payload;
    },
    applySessionConfig(state, action: PayloadAction<SessionConfigPayload>) {
      const p = action.payload;
      if (p.languageDirective !== undefined) state.languageDirective = p.languageDirective;
      if (p.llmProviderId !== undefined) state.conversationLlmProviderId = p.llmProviderId;
      if (p.llmModel !== undefined) state.conversationLlmModel = p.llmModel;
      if (p.resolvedLlmProviderId !== undefined) {
        state.resolvedLlmProviderId = p.resolvedLlmProviderId;
      }
      if (p.resolvedLlmModel !== undefined) state.resolvedLlmModel = p.resolvedLlmModel;
    },
    setLanguageDirective(state, action: PayloadAction<string>) {
      state.languageDirective = action.payload;
      state.configNonce += 1;
    },
    setModelSelection(
      state,
      action: PayloadAction<{ providerId: string; modelId: string }>,
    ) {
      state.conversationLlmProviderId = action.payload.providerId;
      state.conversationLlmModel = action.payload.modelId;
      state.resolvedLlmProviderId = action.payload.providerId;
      state.resolvedLlmModel = action.payload.modelId;
      state.configNonce += 1;
    },
    clearModelSelection(state) {
      state.conversationLlmProviderId = null;
      state.conversationLlmModel = null;
      state.configNonce += 1;
    },
    setVoiceRoute(state, action: PayloadAction<VoiceRoute>) {
      state.lastVoiceRoute = action.payload;
      if (action.payload.mode === 'fallback') {
        state.fallbackRoute = action.payload;
      }
    },
    dismissFallbackRoute(state) {
      state.fallbackRoute = null;
    },
    setLastMetrics(state, action: PayloadAction<TurnMetrics>) {
      const m = action.payload;
      state.lastMetrics = m;
      state.sessionStats.turnCount += 1;
      state.sessionStats.totalPromptTokens += m.usage.prompt_tokens ?? 0;
      state.sessionStats.totalCompletionTokens += m.usage.completion_tokens ?? 0;
      if (m.usage.llm_cost_usd != null && Number.isFinite(m.usage.llm_cost_usd)) {
        state.sessionStats.totalLlmCostUsd += m.usage.llm_cost_usd;
      }
      if (m.speech_audio_seconds != null && Number.isFinite(m.speech_audio_seconds)) {
        state.sessionStats.totalSpeechAudioSeconds += m.speech_audio_seconds;
      }
      state.sessionStats.recentTurns = [m, ...state.sessionStats.recentTurns].slice(0, 8);
    },
    pushNotice(
      state,
      action: PayloadAction<{
        level: UiNotice['level'];
        message: string;
        scope?: UiNotice['scope'];
        code?: string;
      }>,
    ) {
      // Collapse repeated identical notices (e.g. tapping unmute repeatedly
      // while microphone permission is still denied) instead of stacking.
      const existing = state.notices.find((n) =>
        action.payload.code
          ? n.code === action.payload.code
          : n.message === action.payload.message,
      );
      const remaining = existing
        ? state.notices.filter((n) => n.id !== existing.id)
        : state.notices;
      const id = `notice-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
      state.notices = [...remaining.slice(-2), { id, ...action.payload }];
    },
    dismissNotice(state, action: PayloadAction<string>) {
      state.notices = state.notices.filter((n) => n.id !== action.payload);
    },
    dismissNoticesByCode(state, action: PayloadAction<string>) {
      state.notices = state.notices.filter((n) => n.code !== action.payload);
    },
    clearVoiceNotices(state) {
      state.notices = state.notices.filter((n) => n.scope !== 'voice');
    },
  },
});

export const {
  setActiveConversation,
  setMessages,
  appendUserMessage,
  addPendingAttachments,
  removePendingAttachment,
  clearPendingAttachments,
  appendAssistantDelta,
  finalizeAssistantMessage,
  clearStreaming,
  setActiveTool,
  setSelectedVoiceId,
  setRate,
  setWebSearchEnabled,
  setSpeakInChatMode,
  setAccessToken,
  toggleTheme,
  setSidebarOpen,
  setVoiceModalOpen,
  setSettingsOpen,
  setSettingsTab,
  setModelPickerOpen,
  applySessionConfig,
  setLanguageDirective,
  setModelSelection,
  clearModelSelection,
  setVoiceRoute,
  dismissFallbackRoute,
  setLastMetrics,
  pushNotice,
  dismissNotice,
  dismissNoticesByCode,
  clearVoiceNotices,
} = chatSlice.actions;

export default chatSlice.reducer;
