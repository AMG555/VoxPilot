import { describe, expect, it } from 'vitest';
import { makeStore } from '../app/store';
import {
  appendAssistantDelta,
  appendUserMessage,
  applySessionConfig,
  clearModelSelection,
  clearStreaming,
  dismissFallbackRoute,
  finalizeAssistantMessage,
  setLanguageDirective,
  setLastMetrics,
  setModelSelection,
  setRate,
  setSelectedVoiceId,
  setVoiceRoute,
} from '../features/chat/chatSlice';
import {
  closeCall,
  openCall,
  setCallStatus,
  setLiveLanguage,
  toggleCaptions,
  toggleMuted,
} from '../features/voiceCall/voiceCallSlice';
import type { VoiceRoute } from '../types/voxpilot';

describe('VoxPilot Redux store', () => {
  it('streams assistant deltas and finalizes message with citations', () => {
    const store = makeStore();
    store.dispatch(appendUserMessage({ id: 'u1', text: 'Search latest audio models' }));
    store.dispatch(appendAssistantDelta({ turnId: 1, delta: 'Here is ' }));
    store.dispatch(appendAssistantDelta({ turnId: 1, delta: 'an overview.' }));

    expect(store.getState().chat.streamingText).toBe('Here is an overview.');

    store.dispatch(
      finalizeAssistantMessage({
        messageId: 'a1',
        text: 'Here is an overview.',
        citations: [
          {
            title: 'Open Audio',
            url: 'https://example.dev/audio',
            domain: 'example.dev',
            snippet: 'Fast local speech',
          },
        ],
      }),
    );

    const { messages, streamingText } = store.getState().chat;
    expect(streamingText).toBe('');
    expect(messages).toHaveLength(2);
    expect(messages[1].citations[0].domain).toBe('example.dev');
  });

  it('preserves partial assistant output on barge-in interruption and clamps rate', () => {
    const store = makeStore();
    store.dispatch(appendAssistantDelta({ turnId: 2, delta: 'Halfway answer' }));
    store.dispatch(clearStreaming());
    expect(store.getState().chat.messages[0].content).toBe('Halfway answer');

    store.dispatch(setRate(2.5));
    expect(store.getState().chat.rate).toBe(1.5);

    store.dispatch(setSelectedVoiceId('voice-alex'));
    expect(store.getState().chat.selectedVoiceId).toBe('voice-alex');
  });

  it('manages voice call overlay states cleanly', () => {
    const store = makeStore();
    store.dispatch(openCall());
    expect(store.getState().voiceCall.callOpen).toBe(true);

    store.dispatch(setCallStatus({ status: 'searching', detail: 'weather today' }));
    expect(store.getState().voiceCall.status).toBe('searching');
    expect(store.getState().voiceCall.searchDetail).toBe('weather today');

    store.dispatch(toggleMuted());
    store.dispatch(toggleCaptions());
    expect(store.getState().voiceCall.muted).toBe(true);
    expect(store.getState().voiceCall.showCaptions).toBe(false);

    store.dispatch(closeCall());
    expect(store.getState().voiceCall.callOpen).toBe(false);
    expect(store.getState().voiceCall.status).toBe('idle');
  });

  it('tracks V2 language, model selection, voice route fallback, and V2 metrics', () => {
    const store = makeStore();
    const route: VoiceRoute = {
      type: 'voice_route',
      turn_id: 4,
      requested_voice_id: 'voice-clone-ml',
      resolved_voice_id: 'piper-ml_IN-arjun-medium',
      engine_id: 'piper',
      mode: 'fallback',
      language: 'ml-IN',
      fallback_reason: 'clone_engine_missing',
      uses_network: false,
      notice: 'Cloned voice unavailable for ml-IN; using local Malayalam preset.',
    };

    store.dispatch(applySessionConfig({ languageDirective: 'ml-IN' }));
    expect(store.getState().chat.languageDirective).toBe('ml-IN');
    expect(store.getState().chat.configNonce).toBe(0);

    store.dispatch(setLanguageDirective('hi-IN'));
    expect(store.getState().chat.languageDirective).toBe('hi-IN');
    expect(store.getState().chat.configNonce).toBe(1);

    store.dispatch(setModelSelection({ providerId: 'p1', modelId: 'm1' }));
    expect(store.getState().chat.conversationLlmProviderId).toBe('p1');
    expect(store.getState().chat.conversationLlmModel).toBe('m1');
    expect(store.getState().chat.resolvedLlmProviderId).toBe('p1');
    expect(store.getState().chat.resolvedLlmModel).toBe('m1');
    expect(store.getState().chat.configNonce).toBe(2);

    store.dispatch(clearModelSelection());
    expect(store.getState().chat.conversationLlmProviderId).toBeNull();
    expect(store.getState().chat.conversationLlmModel).toBeNull();
    expect(store.getState().chat.configNonce).toBe(3);

    store.dispatch(setVoiceRoute(route));
    expect(store.getState().chat.lastVoiceRoute?.resolved_voice_id).toBe(
      'piper-ml_IN-arjun-medium',
    );
    expect(store.getState().chat.fallbackRoute?.language).toBe('ml-IN');
    store.dispatch(dismissFallbackRoute());
    expect(store.getState().chat.fallbackRoute).toBeNull();
    expect(store.getState().chat.lastVoiceRoute?.mode).toBe('fallback');

    store.dispatch(
      setLastMetrics({
        turn_id: 4,
        ms: { llm_first_token: 120, tts_first_audio: 240, turn_total: 900 },
        usage: {
          prompt_tokens: 90,
          completion_tokens: 40,
          llm_cost_usd: null,
          speech_cost_usd: 0,
          pricing_known: false,
        },
        llm_provider_id: 'p1',
        llm_model: 'm1',
        pricing_known: false,
        language: 'ml-IN',
        language_source: 'script',
        stt_engine: null,
        stt_remote_rescue: false,
        tts_engine: 'piper',
        voice_mode: 'fallback',
        voice_fallback_reason: 'clone_engine_missing',
        tts_uses_network: false,
        voice_route: route,
      }),
    );
    expect(store.getState().chat.lastMetrics?.pricing_known).toBe(false);
    expect(store.getState().chat.lastMetrics?.voice_route?.engine_id).toBe('piper');
  });

  it('stores caption language tags in voice call state', () => {
    const store = makeStore();
    store.dispatch(openCall());
    store.dispatch(setLiveLanguage({ language: 'ml-IN', source: 'script' }));
    expect(store.getState().voiceCall.liveLanguage).toBe('ml-IN');
    expect(store.getState().voiceCall.liveLanguageSource).toBe('script');
    store.dispatch(closeCall());
    expect(store.getState().voiceCall.liveLanguage).toBe('ml-IN');
  });
});
