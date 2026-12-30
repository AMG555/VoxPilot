import { AudioLines, ChevronDown, Globe, Menu, Settings, X } from 'lucide-react';
import { lazy, Suspense, useEffect, useRef } from 'react';
import {
  useCreateConversationMutation,
  useDeleteConversationMutation,
  useGetConversationQuery,
  useGetConversationsQuery,
  useGetHardwareQuery,
  useGetHealthQuery,
  useGetModelsQuery,
  useGetProvidersQuery,
  useGetRuntimeInfoQuery,
  useGetVoicesQuery,
  useUpdateConversationMutation,
  voxpilotApi,
} from './app/api';
import { extractApiError } from './app/apiError';
import { useAppDispatch, useAppSelector } from './app/hooks';
import { AccessGate } from './components/AccessGate';
import { BrandMark } from './components/BrandMark';
import { FallbackRouteNotice } from './components/FallbackRouteNotice';
import { Composer } from './features/chat/Composer';
import { prepareAttachments } from './features/chat/attachments';
import { MessageBubble } from './features/chat/MessageBubble';
import {
  addPendingAttachments,
  applySessionConfig,
  clearModelSelection,
  dismissFallbackRoute,
  dismissNotice,
  pushNotice,
  removePendingAttachment,
  setAccessToken,
  setActiveConversation,
  setLanguageDirective,
  setMessages,
  setModelPickerOpen,
  setModelSelection,
  setRate,
  setSelectedVoiceId,
  setSettingsOpen,
  setSettingsTab,
  setSidebarOpen,
  setSpeakInChatMode,
  setVoiceModalOpen,
  setWebSearchEnabled,
  toggleTheme,
} from './features/chat/chatSlice';
import { LanguagePill } from './features/language/LanguagePill';
import { ModelPicker } from './features/models/ModelPicker';
import { DayGroupedSidebar } from './features/sidebar/DayGroupedSidebar';
import { toggleCaptions } from './features/voiceCall/voiceCallSlice';
import { useVoxPilotSession } from './hooks/useVoxPilotSession';
import { supportsLiveCamera, supportsScreenShare } from './vision/liveCaptureManager';

const SettingsModal = lazy(() =>
  import('./features/settings/SettingsModal').then((m) => ({ default: m.SettingsModal })),
);
const VoiceLibraryModal = lazy(() =>
  import('./features/voices/VoiceLibraryModal').then((m) => ({ default: m.VoiceLibraryModal })),
);
const VoiceOrbOverlay = lazy(() =>
  import('./features/voiceCall/VoiceOrbOverlay').then((m) => ({ default: m.VoiceOrbOverlay })),
);

const STARTER_PROMPTS = [
  'Search recent benchmarks for open-weight speech models',
  'Explain how zero-shot voice cloning works in plain language',
  'Summarize today’s top AI engineering news with sources',
];

export default function App() {
  const dispatch = useAppDispatch();
  const chat = useAppSelector((s) => s.chat);
  const voiceCall = useAppSelector((s) => s.voiceCall);
  const liveFrame = useAppSelector((s) => s.liveFrame);

  const { data: health } = useGetHealthQuery();
  const needsToken = Boolean(health?.auth_required && !chat.accessToken);

  const { data: voicesData, error: voicesError } = useGetVoicesQuery(undefined, {
    skip: needsToken,
  });
  const { data: conversations = [] } = useGetConversationsQuery(undefined, {
    skip: needsToken,
  });
  const { data: hardware } = useGetHardwareQuery(undefined, { skip: needsToken });
  const { data: runtimeInfo } = useGetRuntimeInfoQuery(undefined, { skip: needsToken });
  const { data: providers = [] } = useGetProvidersQuery(undefined, { skip: needsToken });
  const { data: modelsData } = useGetModelsQuery(undefined, { skip: needsToken });
  const { data: activeDetail } = useGetConversationQuery(chat.activeConversationId ?? '', {
    skip: !chat.activeConversationId || needsToken,
  });

  const [createConversation] = useCreateConversationMutation();
  const [deleteConversation] = useDeleteConversationMutation();
  const [updateConversation] = useUpdateConversationMutation();

  const models = modelsData?.models ?? [];
  const defaultSelection = modelsData?.default ?? null;
  const activeProviderId =
    chat.conversationLlmProviderId ?? defaultSelection?.provider_id ?? chat.resolvedLlmProviderId;
  const activeModelId =
    chat.conversationLlmModel ?? defaultSelection?.model_id ?? chat.resolvedLlmModel;
  const activeModel = models.find(
    (model) => model.provider_id === activeProviderId && model.model_id === activeModelId,
  );
  const visionDisabled = activeModel?.supports_vision === false;
  const liveVisionAllowed = activeModel?.supports_vision === true;
  const liveScreenSupported = supportsScreenShare();
  const liveCameraSupported = supportsLiveCamera();

  const {
    switchSession,
    sendTextTurn,
    interruptTurn,
    startVoiceCall,
    endVoiceCall,
    toggleVoiceMute,
    startLiveShare,
    stopLiveShare,
    toggleLivePause,
    pinLiveSnapshot,
  } = useVoxPilotSession(!needsToken, liveVisionAllowed);

  const scrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle('dark', chat.theme === 'dark');
    root.classList.toggle('light', chat.theme === 'light');
  }, [chat.theme]);

  useEffect(() => {
    if (activeDetail && activeDetail.id === chat.activeConversationId) {
      dispatch(setMessages(activeDetail.messages));
      dispatch(
        applySessionConfig({
          languageDirective: activeDetail.language_directive,
          llmProviderId: activeDetail.llm_provider_id,
          llmModel: activeDetail.llm_model,
        }),
      );
    }
  }, [activeDetail, chat.activeConversationId, dispatch]);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [chat.messages.length, chat.streamingText, chat.activeTool]);

  if (needsToken || (voicesError && 'status' in voicesError && voicesError.status === 401)) {
    return (
      <AccessGate
        onSubmitToken={(tok) => {
          dispatch(setAccessToken(tok));
        }}
      />
    );
  }

  const voices = voicesData?.voices ?? [];
  const selectedVoice =
    voices.find((v) => v.id === chat.selectedVoiceId) ?? voices[0];
  const voiceFellBack = chat.lastVoiceRoute?.mode === 'fallback';

  const handleAddFiles = async (files: File[]) => {
    if (visionDisabled) {
      dispatch(
        pushNotice({
          level: 'warn',
          message: 'The selected model is marked as not supporting images.',
        }),
      );
      return;
    }
    const { attachments, errors } = await prepareAttachments(files, chat.pendingAttachments);
    if (attachments.length > 0) {
      dispatch(addPendingAttachments(attachments));
    }
    for (const message of errors) {
      dispatch(pushNotice({ level: 'error', message }));
    }
  };

  const handleNewChat = async () => {
    try {
      const created = await createConversation({ voice_id: chat.selectedVoiceId }).unwrap();
      dispatch(setActiveConversation({ id: created.id, messages: [] }));
      switchSession(created.id);
    } catch {
      dispatch(pushNotice({ level: 'error', message: 'Could not create conversation' }));
    }
  };

  const handleSelectConversation = (id: string) => {
    dispatch(setActiveConversation({ id, messages: [] }));
    switchSession(id);
  };

  const handleDeleteConversation = async (id: string) => {
    const wasActive = chat.activeConversationId === id;
    // Clear the active selection before the DELETE mutation settles so tag
    // invalidation never refetches a conversation that no longer exists (404).
    if (wasActive) {
      dispatch(setActiveConversation({ id: null, messages: [] }));
    }
    try {
      await deleteConversation(id).unwrap();
    } catch {
      if (wasActive) {
        dispatch(setActiveConversation({ id, messages: [] }));
        dispatch(voxpilotApi.util.invalidateTags(['Conversation']));
      }
      dispatch(pushNotice({ level: 'error', message: 'Could not delete conversation' }));
    }
  };

  const handleSelectModel = async (providerId: string, modelId: string) => {
    dispatch(setModelPickerOpen(false));
    try {
      if (chat.activeConversationId) {
        await updateConversation({
          id: chat.activeConversationId,
          llm_provider_id: providerId,
          llm_model: modelId,
        }).unwrap();
      }
      dispatch(setModelSelection({ providerId, modelId }));
      dispatch(voxpilotApi.util.invalidateTags(['Conversation', 'Model']));
    } catch (err) {
      dispatch(
        pushNotice({
          level: 'error',
          message: extractApiError(err, 'Could not select model'),
        }),
      );
    }
  };

  const handleUseDefaultModel = async () => {
    dispatch(setModelPickerOpen(false));
    try {
      if (chat.activeConversationId) {
        await updateConversation({
          id: chat.activeConversationId,
          llm_provider_id: null,
          llm_model: null,
        }).unwrap();
      }
      dispatch(clearModelSelection());
      dispatch(voxpilotApi.util.invalidateTags(['Conversation', 'Model']));
    } catch (err) {
      dispatch(
        pushNotice({
          level: 'error',
          message: extractApiError(err, 'Could not reset model selection'),
        }),
      );
    }
  };

  const handleLanguageChange = async (tag: string) => {
    try {
      if (chat.activeConversationId) {
        await updateConversation({
          id: chat.activeConversationId,
          language_directive: tag,
        }).unwrap();
      }
      dispatch(setLanguageDirective(tag));
      dispatch(voxpilotApi.util.invalidateTags(['Conversation']));
    } catch (err) {
      dispatch(
        pushNotice({
          level: 'error',
          message: extractApiError(err, 'Could not update language'),
        }),
      );
    }
  };

  const handleSaveSystemPrompt = async (prompt: string) => {
    if (!chat.activeConversationId) return;
    try {
      await updateConversation({
        id: chat.activeConversationId,
        system_prompt: prompt,
      }).unwrap();
      dispatch(voxpilotApi.util.invalidateTags(['Conversation']));
    } catch (err) {
      dispatch(
        pushNotice({
          level: 'error',
          message: extractApiError(err, 'Could not save persona prompt'),
        }),
      );
      throw err;
    }
  };

  const handleExportConversation = async (format: 'md' | 'json') => {
    if (!chat.activeConversationId) return;
    try {
      const headers: Record<string, string> = {};
      if (chat.accessToken) headers.Authorization = `Bearer ${chat.accessToken}`;
      const base =
        import.meta.env.VITE_API_URL || window.location.origin;
      const resp = await fetch(
        `${base}/api/conversations/${encodeURIComponent(chat.activeConversationId)}/export?format=${format}`,
        { headers },
      );
      if (!resp.ok) {
        throw new Error(`Export failed (HTTP ${resp.status})`);
      }
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `voxpilot-${chat.activeConversationId}.${format}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      dispatch(
        pushNotice({
          level: 'error',
          message: err instanceof Error ? err.message : 'Export failed',
        }),
      );
    }
  };

  const isGenerating =
    chat.streamingTurnId !== null ||
    voiceCall.status === 'thinking' ||
    voiceCall.status === 'searching' ||
    voiceCall.status === 'transcribing' ||
    voiceCall.status === 'speaking';

  return (
    <div className="flex h-dvh w-full overflow-hidden">
      <DayGroupedSidebar
        conversations={conversations}
        activeId={chat.activeConversationId}
        open={chat.sidebarOpen}
        selectedVoice={selectedVoice}
        onClose={() => dispatch(setSidebarOpen(false))}
        onNewChat={() => void handleNewChat()}
        onSelect={handleSelectConversation}
        onDelete={(id) => void handleDeleteConversation(id)}
        onOpenVoices={() => dispatch(setVoiceModalOpen(true))}
        onOpenSettings={() => dispatch(setSettingsOpen(true))}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--vp-border)] px-3.5 py-2.5 sm:px-5">
          <div className="flex items-center gap-2 min-w-0">
            <button
              type="button"
              onClick={() => dispatch(setSidebarOpen(true))}
              aria-label="Open conversations"
              className="rounded-lg p-1.5 hover:bg-white/10 lg:hidden cursor-pointer"
            >
              <Menu className="h-5 w-5" />
            </button>

            <button
              type="button"
              onClick={() => dispatch(setVoiceModalOpen(true))}
              className="inline-flex items-center gap-1.5 rounded-xl px-2.5 py-1.5 text-sm font-medium hover:bg-white/5 transition-colors truncate cursor-pointer"
            >
              <span className="truncate">{selectedVoice?.name ?? 'VoxPilot Voice'}</span>
              {voiceFellBack && (
                <span
                  data-testid="voice-fallback-indicator"
                  title="Last turn used a fallback voice"
                  aria-label="Last turn used a fallback voice"
                  className="h-2 w-2 shrink-0 rounded-full bg-amber-400"
                />
              )}
              <ChevronDown className="h-4 w-4 text-[var(--vp-muted)] shrink-0" />
            </button>
          </div>

          <div className="flex flex-wrap items-center justify-end gap-2">
            <LanguagePill value={chat.languageDirective} onChange={(tag) => void handleLanguageChange(tag)} />

            <ModelPicker
              providers={providers}
              models={models}
              defaultSelection={defaultSelection}
              selectedProviderId={chat.conversationLlmProviderId}
              selectedModelId={chat.conversationLlmModel}
              resolvedProviderId={chat.resolvedLlmProviderId}
              resolvedModelId={chat.resolvedLlmModel}
              webSearchEnabled={chat.webSearchEnabled}
              open={chat.modelPickerOpen}
              onToggle={(open) => dispatch(setModelPickerOpen(open))}
              onSelect={(providerId, modelId) => void handleSelectModel(providerId, modelId)}
              onUseDefault={() => void handleUseDefaultModel()}
              onManage={() => {
                dispatch(setModelPickerOpen(false));
                dispatch(setSettingsTab('models'));
                dispatch(setSettingsOpen(true));
              }}
            />

            <span
              className={`hidden sm:inline-flex items-center gap-1.5 rounded-full border border-[var(--vp-border)] px-2.5 py-1 text-[11px] font-medium ${
                voiceCall.connectionStatus === 'connected' ? 'text-emerald-400' : 'text-amber-400'
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  voiceCall.connectionStatus === 'connected' ? 'bg-emerald-400' : 'bg-amber-400'
                }`}
              />
              {voiceCall.connectionStatus === 'connected' ? 'Connected' : 'Reconnecting'}
            </span>

            <button
              type="button"
              onClick={() => void startVoiceCall()}
              aria-label="Open live voice call"
              className="inline-flex items-center gap-1.5 rounded-full border border-sky-400/40 bg-sky-500/15 px-3 py-1.5 text-xs font-medium text-sky-400 hover:bg-sky-500/25 transition-colors cursor-pointer"
            >
              <AudioLines className="h-3.5 w-3.5" />
              <span>Voice Call</span>
            </button>

            <button
              type="button"
              onClick={() => dispatch(setSettingsOpen(true))}
              aria-label="Open settings"
              className="rounded-lg p-1.5 text-[var(--vp-muted)] hover:text-[var(--vp-text)] hover:bg-white/10 cursor-pointer"
            >
              <Settings className="h-4 w-4" />
            </button>
          </div>
        </header>

        {chat.notices.length > 0 && (
          <div className="mx-auto mt-2 w-full max-w-3xl px-4 space-y-1.5">
            {chat.notices.map((n) => (
              <div
                key={n.id}
                className={`flex items-center justify-between gap-3 rounded-xl border px-3.5 py-2 text-xs ${
                  n.level === 'error'
                    ? 'border-rose-500/30 bg-rose-500/10 text-rose-300'
                    : 'border-amber-500/30 bg-amber-500/10 text-amber-200'
                }`}
              >
                <span>{n.message}</span>
                <button
                  type="button"
                  onClick={() => dispatch(dismissNotice(n.id))}
                  aria-label="Dismiss notice"
                  className="hover:opacity-70 cursor-pointer"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
          </div>
        )}

        {chat.fallbackRoute && (
          <div className="mx-auto mt-2 w-full max-w-3xl px-4">
            <FallbackRouteNotice
              route={chat.fallbackRoute}
              onDismiss={() => dispatch(dismissFallbackRoute())}
            />
          </div>
        )}

        <main ref={scrollRef} className="flex-1 overflow-y-auto px-4 py-6">
          <div className="mx-auto w-full max-w-3xl space-y-6">
            {chat.messages.length === 0 && !chat.streamingText ? (
              <div className="flex min-h-[60dvh] flex-col justify-center py-6">
                <div className="mx-auto w-full max-w-2xl">
                  <div className="flex items-center gap-3">
                    <BrandMark className="h-9 w-9" />
                    <span className="text-[11px] font-mono uppercase tracking-[0.22em] text-[var(--vp-muted)]">
                      Self-hosted · Voice + Chat
                    </span>
                  </div>

                  <h1 className="mt-6 text-3xl font-semibold leading-[1.1] tracking-tight sm:text-4xl">
                    Your server.
                    <br />
                    Your model.{' '}
                    <span className="text-sky-400">Your voice.</span>
                  </h1>

                  <p className="mt-4 max-w-lg text-sm leading-relaxed text-[var(--vp-muted)]">
                    Talk with any imported{' '}
                    <code className="text-sky-400">.voxpersona</code> voice or search the web.
                    Pick any model and language from the top bar.
                  </p>
                  <p className="mt-2 max-w-lg text-xs leading-relaxed text-amber-200/80">
                    Experimental: local cloned speech is not real-time and can take several seconds to
                    tens of seconds per reply.
                  </p>

                  <div className="mt-8 border-t border-[var(--vp-border)] pt-4">
                    <p className="text-[11px] font-mono uppercase tracking-[0.18em] text-[var(--vp-muted)]">
                      Try something
                    </p>
                    <ul className="mt-2 divide-y divide-[var(--vp-border)]">
                      {STARTER_PROMPTS.map((prompt, index) => (
                        <li key={prompt}>
                          <button
                            type="button"
                            onClick={() => void sendTextTurn(prompt)}
                            disabled={voiceCall.connectionStatus !== 'connected'}
                            className="group flex w-full items-center gap-4 py-3 text-left text-sm text-[var(--vp-muted)] hover:text-[var(--vp-text)] disabled:opacity-40 transition-colors cursor-pointer"
                          >
                            <span className="font-mono text-[11px] text-[var(--vp-muted)] group-hover:text-sky-400 transition-colors">
                              {String(index + 1).padStart(2, '0')}
                            </span>
                            <span className="flex-1 leading-snug">{prompt}</span>
                            <span className="text-[var(--vp-muted)] opacity-0 group-hover:opacity-100 group-hover:text-sky-400 transition-opacity">
                              →
                            </span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>
              </div>
            ) : (
              <>
                {chat.messages.map((msg) => (
                  <MessageBubble key={msg.id} message={msg} />
                ))}

                {chat.activeTool?.status === 'running' && (
                  <div className="vp-shimmer inline-flex items-center gap-2 rounded-full border border-sky-400/30 bg-sky-500/10 px-3 py-1.5 text-xs text-sky-400">
                    <Globe className="h-3.5 w-3.5" />
                    <span>
                      {chat.activeTool.tool === 'web_search'
                        ? `Searching web for “${chat.activeTool.query}”…`
                        : `Reading ${chat.activeTool.query}…`}
                    </span>
                  </div>
                )}

                {chat.streamingText && (
                  <MessageBubble
                    message={{
                      id: 'streaming',
                      conversation_id: chat.activeConversationId ?? 'pending',
                      role: 'assistant',
                      content: chat.streamingText,
                      citations: [],
                      created_at: new Date().toISOString(),
                    }}
                  />
                )}
              </>
            )}
          </div>
        </main>

        <footer className="px-3 pt-2 pb-[max(0.875rem,env(safe-area-inset-bottom))] sm:px-5">
          <Composer
            connected={voiceCall.connectionStatus === 'connected'}
            isGenerating={isGenerating}
            webSearchEnabled={chat.webSearchEnabled}
            speakInChat={chat.speakInChatMode}
            pendingAttachments={chat.pendingAttachments}
            imageInputDisabled={visionDisabled}
            imageDisabledReason={
              visionDisabled
                ? `Model '${activeModel?.display_name ?? activeModelId}' is marked as not supporting image input. Update its Vision capability in Settings → Models or pick another model.`
                : null
            }
            liveFrame={liveFrame}
            liveScreenSupported={liveScreenSupported}
            liveVisionAllowed={liveVisionAllowed}
            liveModelLabel={
              activeModel
                ? `${activeModel.provider_name} · ${activeModel.display_name}`
                : 'active LLM'
            }
            onAddFiles={(files) => void handleAddFiles(files)}
            onRemoveAttachment={(localId) => dispatch(removePendingAttachment(localId))}
            onStartScreenShare={() => void startLiveShare('screen')}
            onStopLiveShare={stopLiveShare}
            onToggleLivePause={toggleLivePause}
            onPinLiveSnapshot={pinLiveSnapshot}
            onToggleWebSearch={() => dispatch(setWebSearchEnabled(!chat.webSearchEnabled))}
            onToggleSpeakInChat={() => dispatch(setSpeakInChatMode(!chat.speakInChatMode))}
            onSend={(text) => void sendTextTurn(text, chat.pendingAttachments)}
            onInterrupt={interruptTurn}
            onStartVoiceCall={() => void startVoiceCall()}
          />
          <p className="mt-1.5 text-center text-[11px] text-[var(--vp-muted)]">
            {runtimeInfo
              ? `${activeModel ? `${activeModel.provider_name} · ${activeModel.display_name}` : `${runtimeInfo.llm_provider} · ${runtimeInfo.llm_model}`} · Search: ${
                  runtimeInfo.search_backend
                } · Speech $${
                  Number.isFinite(runtimeInfo.speech_cost_per_min_usd)
                    ? runtimeInfo.speech_cost_per_min_usd.toFixed(2)
                    : '0.00'
                }/min`
              : 'Self-hosted voice & chat assistant'}
          </p>
        </footer>
      </div>

      {chat.voiceModalOpen && (
        <Suspense fallback={null}>
          <VoiceLibraryModal
            open={chat.voiceModalOpen}
            voices={voices}
            selectedVoiceId={chat.selectedVoiceId}
            accessToken={chat.accessToken}
            language={chat.languageDirective}
            onClose={() => dispatch(setVoiceModalOpen(false))}
            onSelectVoice={(id) => dispatch(setSelectedVoiceId(id))}
          />
        </Suspense>
      )}

      {chat.settingsOpen && (
        <Suspense fallback={null}>
          <SettingsModal
            open={chat.settingsOpen}
            rate={chat.rate}
            theme={chat.theme}
            accessToken={chat.accessToken}
            activeConversationId={chat.activeConversationId}
            systemPrompt={activeDetail?.system_prompt ?? ''}
            hardware={hardware}
            runtimeInfo={runtimeInfo}
            lastMetrics={chat.lastMetrics}
            sessionStats={chat.sessionStats}
            onClose={() => dispatch(setSettingsOpen(false))}
            onRateChange={(val) => dispatch(setRate(val))}
            onToggleTheme={() => dispatch(toggleTheme())}
            onTokenChange={(tok) => dispatch(setAccessToken(tok))}
            onSaveSystemPrompt={handleSaveSystemPrompt}
            onExportConversation={handleExportConversation}
          />
        </Suspense>
      )}

      {voiceCall.callOpen && (
        <Suspense fallback={null}>
          <VoiceOrbOverlay
            open={voiceCall.callOpen}
            status={voiceCall.status}
            searchDetail={voiceCall.searchDetail}
            connectionStatus={voiceCall.connectionStatus}
            muted={voiceCall.muted}
            showCaptions={voiceCall.showCaptions}
            micLevel={voiceCall.micLevel}
            speakerLevel={voiceCall.speakerLevel}
            liveUserCaption={voiceCall.liveUserCaption}
            liveAssistantCaption={voiceCall.liveAssistantCaption}
            liveLanguage={voiceCall.liveLanguage}
            liveLanguageSource={voiceCall.liveLanguageSource}
            fallbackRoute={chat.fallbackRoute}
            notices={chat.notices}
            selectedVoice={selectedVoice}
            liveFrame={liveFrame}
            liveVisionAllowed={liveVisionAllowed}
            liveScreenSupported={liveScreenSupported}
            liveCameraSupported={liveCameraSupported}
            onStartScreenShare={() => void startLiveShare('screen')}
            onStartCameraShare={() => void startLiveShare('camera')}
            onStopLiveShare={stopLiveShare}
            onToggleLivePause={toggleLivePause}
            onToggleMute={() => void toggleVoiceMute()}
            onToggleCaptions={() => dispatch(toggleCaptions())}
            onDismissFallback={() => dispatch(dismissFallbackRoute())}
            onDismissNotice={(id) => dispatch(dismissNotice(id))}
            onInterrupt={interruptTurn}
            onEndCall={endVoiceCall}
          />
        </Suspense>
      )}
    </div>
  );
}
