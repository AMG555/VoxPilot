import { useCallback, useEffect, useRef } from 'react';
import { voxpilotApi } from '../app/api';
import { useAppDispatch, useAppSelector } from '../app/hooks';
import { MicCaptureManager } from '../audio/captureManager';
import { AudioPlaybackManager } from '../audio/playbackManager';
import { VoxPilotWsClient, type ServerWsEvent } from '../audio/wsClient';
import {
  addPendingAttachments,
  appendAssistantDelta,
  appendUserMessage,
  applySessionConfig,
  clearPendingAttachments,
  clearStreaming,
  clearVoiceNotices,
  dismissNoticesByCode,
  finalizeAssistantMessage,
  pushNotice,
  setActiveConversation,
  setActiveTool,
  setLastMetrics,
  setVoiceRoute,
} from '../features/chat/chatSlice';
import {
  clearLiveChanged,
  setLiveError,
  setLivePaused,
  startLiveShare as startLiveShareAction,
  stopLiveShare as stopLiveShareAction,
  updateLivePreview,
} from '../features/vision/liveFrameSlice';
import type { LiveFrameSource, PendingAttachment, VoiceRoute } from '../types/voxpilot';
import { LiveCaptureManager } from '../vision/liveCaptureManager';
import {
  appendLiveAssistantCaption,
  closeCall,
  openCall,
  setCallStatus,
  setConnectionStatus,
  setLiveLanguage,
  setLiveUserCaption,
  setMicLevel,
  setMuted,
  setSpeakerLevel,
} from '../features/voiceCall/voiceCallSlice';
import { useWakeLock } from './useWakeLock';

export function useVoxPilotSession(enabled: boolean, liveVisionAllowed = false) {
  const dispatch = useAppDispatch();
  const chat = useAppSelector((s) => s.chat);
  const voiceCall = useAppSelector((s) => s.voiceCall);
  const liveFrame = useAppSelector((s) => s.liveFrame);

  useWakeLock(voiceCall.callOpen);

  const wsRef = useRef<VoxPilotWsClient | null>(null);
  const playbackRef = useRef<AudioPlaybackManager | null>(null);
  const micRef = useRef<MicCaptureManager | null>(null);
  const liveCaptureRef = useRef<LiveCaptureManager | null>(null);
  const mutedRef = useRef(voiceCall.muted);
  const callOpenRef = useRef(voiceCall.callOpen);
  const speakInChatRef = useRef(chat.speakInChatMode);
  const activeConvRef = useRef(chat.activeConversationId);
  const livePausedRef = useRef(liveFrame.paused);
  const prevSpeakInChatRef = useRef(chat.speakInChatMode);
  const lastMicEmitRef = useRef(0);
  const lastRouteRef = useRef<VoiceRoute | null>(null);
  const latestTurnIdRef = useRef(0);

  mutedRef.current = voiceCall.muted;
  callOpenRef.current = voiceCall.callOpen;
  speakInChatRef.current = chat.speakInChatMode;
  activeConvRef.current = chat.activeConversationId;
  livePausedRef.current = liveFrame.paused;

  useEffect(() => {
    if (prevSpeakInChatRef.current && !chat.speakInChatMode) {
      playbackRef.current?.stopImmediate();
      playbackRef.current?.blockTurnsUpTo(latestTurnIdRef.current);
    }
    prevSpeakInChatRef.current = chat.speakInChatMode;
  }, [chat.speakInChatMode]);

  useEffect(() => {
    const playback = new AudioPlaybackManager();
    playback.setLevelListener((lvl) => dispatch(setSpeakerLevel(lvl)));
    playbackRef.current = playback;

    const mic = new MicCaptureManager();
    micRef.current = mic;

    const liveCapture = new LiveCaptureManager();
    liveCaptureRef.current = liveCapture;

    return () => {
      liveCapture.stop();
      mic.stop();
      playback.dispose();
    };
  }, [dispatch]);

  const stopLiveShare = useCallback(() => {
    liveCaptureRef.current?.stop();
    dispatch(stopLiveShareAction());
    wsRef.current?.sendJson({ type: 'clear_live_frame' });
  }, [dispatch]);

  // Auto-stop live screen/camera sharing if active model loses verified vision support.
  useEffect(() => {
    if (!liveVisionAllowed && liveFrame.active) {
      stopLiveShare();
      dispatch(
        pushNotice({
          level: 'info',
          message:
            'Live screen/camera sharing stopped because the selected model does not have verified vision support.',
        }),
      );
    }
  }, [liveVisionAllowed, liveFrame.active, stopLiveShare, dispatch]);

  const handleServerEvent = useCallback(
    (event: ServerWsEvent) => {
      const previousTurnId = latestTurnIdRef.current;
      const eventTurnId = 'turn_id' in event ? event.turn_id : undefined;
      if (typeof eventTurnId === 'number') {
        latestTurnIdRef.current = Math.max(latestTurnIdRef.current, eventTurnId);
      }
      switch (event.type) {
        case 'session_ready':
          if (activeConvRef.current !== event.conversation_id) {
            dispatch(setActiveConversation({ id: event.conversation_id }));
            dispatch(voxpilotApi.util.invalidateTags(['Conversation']));
          }
          dispatch(
            applySessionConfig({
              languageDirective: event.language_directive,
              llmProviderId: event.llm_provider_id,
              llmModel: event.llm_model,
              resolvedLlmProviderId: event.resolved_llm_provider_id,
              resolvedLlmModel: event.resolved_llm_model,
            }),
          );
          break;
        case 'config_updated':
          dispatch(
            applySessionConfig({
              languageDirective: event.language_directive,
              llmProviderId: event.llm_provider_id,
              llmModel: event.llm_model,
              resolvedLlmProviderId: event.resolved_llm_provider_id,
              resolvedLlmModel: event.resolved_llm_model,
            }),
          );
          break;
        case 'voice_route':
          lastRouteRef.current = event;
          dispatch(setVoiceRoute(event));
          break;
        case 'status':
          dispatch(setCallStatus({ status: event.state, detail: event.detail }));
          break;
        case 'transcript':
          if (typeof eventTurnId === 'number' && eventTurnId > previousTurnId && previousTurnId > 0) {
            playbackRef.current?.stopImmediate();
            playbackRef.current?.blockTurnsUpTo(previousTurnId);
            dispatch(clearStreaming());
          }
          dispatch(
            appendUserMessage({
              id: event.message_id,
              text: event.text,
              language: event.language,
              attachments: event.attachments,
            }),
          );
          dispatch(setLiveUserCaption(event.text));
          dispatch(
            setLiveLanguage({
              language: event.language,
              source: event.language_source,
            }),
          );
          break;
        case 'tool_event':
          dispatch(
            setActiveTool({
              tool: event.tool,
              query: event.query,
              status: event.status,
              results: event.results,
            }),
          );
          break;
        case 'assistant_delta':
          dispatch(appendAssistantDelta({ turnId: event.turn_id, delta: event.delta }));
          dispatch(appendLiveAssistantCaption(event.delta));
          break;
        case 'assistant_done':
          dispatch(
            finalizeAssistantMessage({
              messageId: event.message_id,
              text: event.text,
              citations: event.citations,
              language: event.language,
              voiceRoute: lastRouteRef.current,
            }),
          );
          lastRouteRef.current = null;
          dispatch(voxpilotApi.util.invalidateTags(['Conversation']));
          break;
        case 'interrupted':
          playbackRef.current?.stopImmediate();
          playbackRef.current?.blockTurnsUpTo(event.turn_id);
          dispatch(clearStreaming());
          break;
        case 'metrics':
          dispatch(setLastMetrics(event));
          break;
        case 'notice':
          if (event.code === 'SCREEN_SHARE_STOPPED') {
            liveCaptureRef.current?.stop();
            dispatch(stopLiveShareAction());
          }
          dispatch(
            pushNotice({
              level: event.level,
              message: event.message,
              scope: callOpenRef.current ? 'voice' : 'chat',
              code: event.code,
            }),
          );
          break;
        case 'error':
          if (event.code === 'SCREEN_SHARE_UNSUPPORTED') {
            liveCaptureRef.current?.stop();
            dispatch(stopLiveShareAction());
          }
          dispatch(
            pushNotice({
              level: 'error',
              message: event.message,
              scope: callOpenRef.current ? 'voice' : 'chat',
              code: event.code,
            }),
          );
          dispatch(clearStreaming());
          break;
        default:
          break;
      }
    },
    [dispatch],
  );

  useEffect(() => {
    if (!enabled) return;

    const client = new VoxPilotWsClient({
      onConnectionChange: (status) => {
        dispatch(setConnectionStatus(status));
        if (status === 'connected') {
          latestTurnIdRef.current = 0;
          playbackRef.current?.resetTurnGuard();
          client.sendJson(
            activeConvRef.current
              ? { type: 'start_session', conversation_id: activeConvRef.current }
              : { type: 'start_session' },
          );
          client.sendJson({
            type: 'set_config',
            voice_id: chat.selectedVoiceId,
            rate: chat.rate,
            web_search: chat.webSearchEnabled,
            speak: callOpenRef.current || speakInChatRef.current,
          });
        }
      },
      onEvent: handleServerEvent,
      onAudioFrame: (turnId, sampleRate, pcmBytes) => {
        latestTurnIdRef.current = Math.max(latestTurnIdRef.current, turnId);
        playbackRef.current?.enqueuePcm16(turnId, sampleRate, pcmBytes);
      },
    });
    wsRef.current = client;
    client.connect(chat.accessToken);

    return () => {
      client.disconnect();
      wsRef.current = null;
    };
    // Reconnect socket only when accessToken or enabled state changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, chat.accessToken]);

  // Push base config changes to live WebSocket without reconnecting.
  useEffect(() => {
    wsRef.current?.sendJson({
      type: 'set_config',
      voice_id: chat.selectedVoiceId,
      rate: chat.rate,
      web_search: chat.webSearchEnabled,
      speak: voiceCall.callOpen || chat.speakInChatMode,
    });
  }, [
    chat.selectedVoiceId,
    chat.rate,
    chat.webSearchEnabled,
    chat.speakInChatMode,
    voiceCall.callOpen,
  ]);

  // Push explicit language/model changes (driven by configNonce, not by session snapshots).
  useEffect(() => {
    if (chat.configNonce === 0) return;
    wsRef.current?.sendJson({
      type: 'set_config',
      voice_id: chat.selectedVoiceId,
      rate: chat.rate,
      web_search: chat.webSearchEnabled,
      speak: voiceCall.callOpen || chat.speakInChatMode,
      language_directive: chat.languageDirective,
      llm_provider_id: chat.conversationLlmProviderId,
      llm_model: chat.conversationLlmModel,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chat.configNonce]);

  const switchSession = useCallback((conversationId: string) => {
    playbackRef.current?.stopImmediate();
    playbackRef.current?.blockTurnsUpTo(latestTurnIdRef.current);
    wsRef.current?.sendJson({ type: 'start_session', conversation_id: conversationId });
  }, []);

  const sendTextTurn = useCallback(
    async (text: string, attachments: PendingAttachment[] = []) => {
      playbackRef.current?.stopImmediate();
      playbackRef.current?.blockTurnsUpTo(latestTurnIdRef.current);
      if (chat.speakInChatMode) {
        await playbackRef.current?.unlock().catch(() => {});
      }
      let ephemeralPayload: Array<{ source: LiveFrameSource; media_type: string; data_base64: string }> = [];
      if (liveCaptureRef.current?.isActive && !livePausedRef.current && liveVisionAllowed) {
        const fresh = liveCaptureRef.current.captureNow(true);
        const frame = fresh?.frame ?? liveCaptureRef.current.currentFrame;
        if (frame) {
          ephemeralPayload = [
            {
              source: frame.source,
              media_type: frame.media_type,
              data_base64: frame.data_base64,
            },
          ];
          dispatch(clearLiveChanged());
        }
      }
      wsRef.current?.sendJson({
        type: 'text_turn',
        text,
        web_search: chat.webSearchEnabled,
        speak: voiceCall.callOpen || chat.speakInChatMode,
        ...(attachments.length > 0
          ? {
              attachments: attachments.map((item) => ({
                media_type: item.media_type,
                data_base64: item.data_base64,
              })),
            }
          : {}),
        ...(ephemeralPayload.length > 0 ? { ephemeral_frames: ephemeralPayload } : {}),
      });
      if (attachments.length > 0) {
        dispatch(clearPendingAttachments());
      }
    },
    [chat.speakInChatMode, chat.webSearchEnabled, dispatch, liveVisionAllowed, voiceCall.callOpen],
  );

  const startLiveShare = useCallback(
    async (source: LiveFrameSource) => {
      if (!liveVisionAllowed) {
        dispatch(
          pushNotice({
            level: 'warn',
            message:
              'Live screen/camera sharing requires a model with verified Vision support. Run Test vision in Settings → Models.',
          }),
        );
        return;
      }
      try {
        await liveCaptureRef.current?.start(source, {
          onFrame: (captured) => {
            dispatch(
              updateLivePreview({
                previewUrl: captured.previewUrl,
                sizeBytes: captured.frame.size_bytes,
                changed: captured.changed,
              }),
            );
            wsRef.current?.sendJson({
              type: 'set_live_frame',
              source: captured.frame.source,
              media_type: captured.frame.media_type,
              data_base64: captured.frame.data_base64,
            });
          },
          onEnded: () => {
            dispatch(stopLiveShareAction());
            wsRef.current?.sendJson({ type: 'clear_live_frame' });
          },
        });
        dispatch(startLiveShareAction({ source }));
      } catch (err) {
        const message =
          err instanceof Error ? err.message : 'Could not start live capture.';
        dispatch(setLiveError(message));
        dispatch(
          pushNotice({
            level: 'error',
            message,
            scope: callOpenRef.current ? 'voice' : 'chat',
          }),
        );
      }
    },
    [dispatch, liveVisionAllowed],
  );

  const toggleLivePause = useCallback(() => {
    const next = !livePausedRef.current;
    liveCaptureRef.current?.setPaused(next);
    dispatch(setLivePaused(next));
    if (next) {
      wsRef.current?.sendJson({ type: 'clear_live_frame' });
    } else {
      liveCaptureRef.current?.captureNow(true);
    }
  }, [dispatch]);

  const pinLiveSnapshot = useCallback(() => {
    const manager = liveCaptureRef.current;
    if (!manager?.isActive) return;
    const fresh = manager.captureNow(true);
    const frame = fresh?.frame ?? manager.currentFrame;
    if (!frame) {
      dispatch(pushNotice({ level: 'warn', message: 'No live frame available to pin yet.' }));
      return;
    }
    dispatch(
      addPendingAttachments([
        {
          localId: `pin-${Date.now()}`,
          name: `${frame.source}-snapshot.jpg`,
          media_type: frame.media_type,
          data_base64: frame.data_base64,
          size_bytes: frame.size_bytes,
        },
      ]),
    );
  }, [dispatch]);

  const interruptTurn = useCallback(() => {
    playbackRef.current?.stopImmediate();
    playbackRef.current?.blockTurnsUpTo(latestTurnIdRef.current);
    wsRef.current?.sendJson({ type: 'interrupt' });
    dispatch(clearStreaming());
  }, [dispatch]);

  const startMicCapture = useCallback(async (): Promise<boolean> => {
    const mic = micRef.current;
    if (!mic) return false;
    try {
      await mic.start({
        onFrame: (pcm16, rms) => {
          if (mutedRef.current) return;
          wsRef.current?.sendAudioFrame(pcm16);
          const now = performance.now();
          if (now - lastMicEmitRef.current > 65) {
            lastMicEmitRef.current = now;
            dispatch(setMicLevel(Math.min(1, rms / 0.14)));
          }
        },
        onError: (message) => {
          dispatch(
            pushNotice({
              level: 'error',
              message,
              scope: 'voice',
              code: 'MIC_UNAVAILABLE',
            }),
          );
        },
      });
      dispatch(dismissNoticesByCode('MIC_UNAVAILABLE'));
      return true;
    } catch {
      return false;
    }
  }, [dispatch]);

  const startVoiceCall = useCallback(async () => {
    dispatch(openCall());
    dispatch(clearVoiceNotices());
    try {
      await playbackRef.current?.unlock();
    } catch {
      /* Audio playback will retry on next interaction if blocked. */
    }
    const micStarted = await startMicCapture();
    if (!micStarted) {
      dispatch(setMuted(true));
    }
    wsRef.current?.sendJson({
      type: 'set_config',
      voice_id: chat.selectedVoiceId,
      rate: chat.rate,
      web_search: chat.webSearchEnabled,
      speak: true,
    });
  }, [
    chat.rate,
    chat.selectedVoiceId,
    chat.webSearchEnabled,
    dispatch,
    startMicCapture,
  ]);

  const toggleVoiceMute = useCallback(async () => {
    if (!mutedRef.current) {
      dispatch(setMuted(true));
      return;
    }
    const mic = micRef.current;
    if (mic?.isRunning) {
      dispatch(setMuted(false));
      return;
    }
    const micStarted = await startMicCapture();
    if (micStarted) {
      dispatch(setMuted(false));
      wsRef.current?.sendJson({
        type: 'set_config',
        voice_id: chat.selectedVoiceId,
        rate: chat.rate,
        web_search: chat.webSearchEnabled,
        speak: true,
      });
    } else {
      dispatch(setMuted(true));
    }
  }, [chat.rate, chat.selectedVoiceId, chat.webSearchEnabled, dispatch, startMicCapture]);

  const endVoiceCall = useCallback(() => {
    micRef.current?.stop();
    playbackRef.current?.stopImmediate();
    playbackRef.current?.blockTurnsUpTo(latestTurnIdRef.current);
    liveCaptureRef.current?.stop();
    dispatch(stopLiveShareAction());
    wsRef.current?.sendJson({ type: 'clear_live_frame' });
    wsRef.current?.sendJson({ type: 'interrupt' });
    dispatch(setMuted(false));
    dispatch(clearVoiceNotices());
    dispatch(closeCall());
  }, [dispatch]);

  return {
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
  };
}
