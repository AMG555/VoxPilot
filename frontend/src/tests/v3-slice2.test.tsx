import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Provider } from 'react-redux';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { makeStore } from '../app/store';
import { Composer } from '../features/chat/Composer';
import { setLastMetrics } from '../features/chat/chatSlice';
import { DiagnosticsTab } from '../features/settings/DiagnosticsTab';
import { ModelsTab } from '../features/settings/ModelsTab';
import { SettingsModal } from '../features/settings/SettingsModal';
import {
  clearLiveChanged,
  setLivePaused,
  startLiveShare,
  stopLiveShare,
  updateLivePreview,
} from '../features/vision/liveFrameSlice';
import { VoiceOrbOverlay } from '../features/voiceCall/VoiceOrbOverlay';
import type { ModelOut, ProviderOut, TurnMetrics } from '../types/voxpilot';
import { computeLumaDelta } from '../vision/liveCaptureManager';

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const jsonResponse = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });

const provider: ProviderOut = {
  id: 'p1',
  name: 'Local Ollama',
  kind: 'openai_compatible',
  base_url: 'http://localhost:11434/v1',
  api_key_source: 'none',
  has_api_key: false,
  enabled: true,
  supports_model_discovery: true,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
};

const model: ModelOut = {
  provider_id: 'p1',
  provider_name: 'Local Ollama',
  model_id: 'gemma3:4b',
  display_name: 'Gemma 3 4B',
  context_window: 32768,
  supports_tools: true,
  supports_vision: null,
  supports_streaming: true,
  supports_stream_usage: true,
  input_cost_per_1m: 0,
  output_cost_per_1m: 0,
  source: 'manual',
  enabled: true,
  available: true,
};

const sampleMetrics: TurnMetrics = {
  turn_id: 1,
  ms: { stt_ms: 210, search_ms: 140, llm_first_token: 620, tts_first_audio: 940, turn_total: 1200 },
  usage: {
    prompt_tokens: 120,
    completion_tokens: 30,
    llm_cost_usd: 0.002,
    speech_cost_usd: 0,
    pricing_known: true,
  },
  llm_provider_id: 'p1',
  llm_model: 'gemma3:4b',
  language: 'en-US',
  language_source: 'default',
  ephemeral_frame_source: 'screen',
  speech_audio_seconds: 12,
};

describe('VoxPilot V3 Slice 2 UI', () => {
  it('computes luma delta accurately', () => {
    const a = new Uint8ClampedArray([10, 10, 10, 10]);
    const b = new Uint8ClampedArray([10, 10, 10, 10]);
    const c = new Uint8ClampedArray([265, 255, 255, 255]);
    expect(computeLumaDelta(null, a)).toBe(1);
    expect(computeLumaDelta(a, b)).toBe(0);
    expect(computeLumaDelta(a, c)).toBeGreaterThan(0.9);
  });

  it('tracks live frame slice and cumulative sessionStats', () => {
    const store = makeStore();
    store.dispatch(startLiveShare({ source: 'screen' }));
    store.dispatch(
      updateLivePreview({ previewUrl: 'data:image/jpeg;base64,AA==', sizeBytes: 512, changed: true }),
    );
    expect(store.getState().liveFrame.active).toBe(true);
    expect(store.getState().liveFrame.changed).toBe(true);
    store.dispatch(clearLiveChanged());
    expect(store.getState().liveFrame.changed).toBe(false);
    store.dispatch(setLivePaused(true));
    expect(store.getState().liveFrame.paused).toBe(true);
    store.dispatch(stopLiveShare());
    expect(store.getState().liveFrame.active).toBe(false);

    store.dispatch(setLastMetrics(sampleMetrics));
    store.dispatch(setLastMetrics({ ...sampleMetrics, turn_id: 2 }));
    const stats = store.getState().chat.sessionStats;
    expect(stats.turnCount).toBe(2);
    expect(stats.totalPromptTokens).toBe(240);
    expect(stats.totalCompletionTokens).toBe(60);
    expect(stats.totalSpeechAudioSeconds).toBe(24);
    expect(stats.recentTurns).toHaveLength(2);
  });

  it('composer strictly gates screen share and renders active preview strip', () => {
    const { rerender } = render(
      <Composer
        connected={true}
        isGenerating={false}
        webSearchEnabled={false}
        speakInChat={false}
        liveVisionAllowed={false}
        liveScreenSupported={true}
        onToggleWebSearch={vi.fn()}
        onToggleSpeakInChat={vi.fn()}
        onSend={vi.fn()}
        onInterrupt={vi.fn()}
        onStartVoiceCall={vi.fn()}
      />,
    );
    expect(screen.getByTestId('composer-screen-share-btn')).toBeDisabled();

    const onStop = vi.fn();
    const onPin = vi.fn();
    rerender(
      <Composer
        connected={true}
        isGenerating={false}
        webSearchEnabled={false}
        speakInChat={false}
        liveVisionAllowed={true}
        liveScreenSupported={true}
        liveModelLabel="Local Ollama · Gemma 3 4B"
        liveFrame={{
          active: true,
          source: 'screen',
          paused: false,
          changed: true,
          lastCapturedAt: '2026-01-01T00:00:00Z',
          previewUrl: 'data:image/jpeg;base64,AA==',
          sizeBytes: 1200,
          error: null,
        }}
        onStopLiveShare={onStop}
        onPinLiveSnapshot={onPin}
        onToggleWebSearch={vi.fn()}
        onToggleSpeakInChat={vi.fn()}
        onSend={vi.fn()}
        onInterrupt={vi.fn()}
        onStartVoiceCall={vi.fn()}
      />,
    );
    expect(screen.getByTestId('live-share-strip')).toHaveTextContent(
      /not saved unless pinned/i,
    );
    fireEvent.click(screen.getByRole('button', { name: /pin current frame/i }));
    expect(onPin).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'Stop screen share' }));
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it('voice overlay gates screen and camera buttons and renders PiP', () => {
    const { rerender } = render(
      <VoiceOrbOverlay
        open={true}
        status="idle"
        searchDetail=""
        connectionStatus="connected"
        muted={false}
        showCaptions={true}
        micLevel={0}
        speakerLevel={0}
        liveUserCaption=""
        liveAssistantCaption=""
        liveVisionAllowed={false}
        liveScreenSupported={true}
        liveCameraSupported={true}
        onToggleMute={vi.fn()}
        onToggleCaptions={vi.fn()}
        onInterrupt={vi.fn()}
        onEndCall={vi.fn()}
      />,
    );
    expect(screen.getByRole('button', { name: /share screen in voice call/i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /share live camera in voice call/i })).toBeDisabled();

    rerender(
      <VoiceOrbOverlay
        open={true}
        status="idle"
        searchDetail=""
        connectionStatus="connected"
        muted={false}
        showCaptions={true}
        micLevel={0}
        speakerLevel={0}
        liveUserCaption=""
        liveAssistantCaption=""
        liveVisionAllowed={true}
        liveScreenSupported={true}
        liveCameraSupported={true}
        liveFrame={{
          active: true,
          source: 'camera',
          paused: false,
          changed: false,
          lastCapturedAt: '2026-01-01T00:00:00Z',
          previewUrl: 'data:image/jpeg;base64,AA==',
          sizeBytes: 900,
          error: null,
        }}
        onToggleMute={vi.fn()}
        onToggleCaptions={vi.fn()}
        onInterrupt={vi.fn()}
        onEndCall={vi.fn()}
      />,
    );
    expect(screen.getByTestId('voice-live-pip')).toHaveTextContent(/live camera/i);
    expect(screen.getByRole('button', { name: /stop live camera/i })).toBeEnabled();
  });

  it('models tab supports quick presets and vision probe button', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url =
        typeof input === 'string'
          ? input
          : input instanceof URL
            ? input.toString()
            : input.url;
      const method = (
        init?.method ?? (input instanceof Request ? input.method : 'GET')
      ).toUpperCase();
      if (url.endsWith('/api/providers')) return jsonResponse({ providers: [provider] });
      if (url.endsWith('/api/models')) {
        return jsonResponse({ default: { provider_id: 'p1', model_id: 'gemma3:4b' }, models: [model] });
      }
      if (url.includes('/probe-vision') && method === 'POST') {
        return jsonResponse({
          ok: true,
          provider_id: 'p1',
          model_id: 'gemma3:4b',
          supports_vision: true,
          latency_ms: 215,
          response_preview: 'Red',
          error: null,
          persisted: true,
        });
      }
      return jsonResponse({});
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <Provider store={makeStore()}>
        <ModelsTab />
      </Provider>,
    );

    const probeBtn = await screen.findByRole('button', { name: /test vision for gemma3:4b/i });
    fireEvent.click(screen.getByRole('button', { name: 'LM Studio' }));
    expect(screen.getByLabelText('Provider base URL')).toHaveValue('http://localhost:1234/v1');

    fireEvent.click(probeBtn);
    await waitFor(() => {
      expect(screen.getByTestId('vision-probe-result-gemma3:4b')).toHaveTextContent(
        /vision verified/i,
      );
    });
  });

  it('diagnostics tab renders waterfall and speech savings ledger', () => {
    render(
      <DiagnosticsTab
        lastMetrics={sampleMetrics}
        sessionStats={{
          turnCount: 2,
          totalPromptTokens: 240,
          totalCompletionTokens: 60,
          totalLlmCostUsd: 0.004,
          totalSpeechAudioSeconds: 60,
          recentTurns: [sampleMetrics],
        }}
      />,
    );
    expect(screen.getByTestId('speech-savings-card')).toHaveTextContent('$0.0660');
    expect(screen.getByTestId('latency-waterfall')).toHaveTextContent('STT: 210ms');
    expect(screen.getByText('screen')).toBeInTheDocument();
  });

  it('settings modal saves persona prompt and triggers exports', async () => {
    const onSave = vi.fn(async () => {});
    const onExport = vi.fn(async () => {});
    render(
      <Provider store={makeStore()}>
        <SettingsModal
          open={true}
          rate={1}
          theme="dark"
          accessToken=""
          activeConversationId="conv-1"
          systemPrompt="Speak briefly."
          lastMetrics={null}
          onClose={vi.fn()}
          onRateChange={vi.fn()}
          onToggleTheme={vi.fn()}
          onTokenChange={vi.fn()}
          onSaveSystemPrompt={onSave}
          onExportConversation={onExport}
        />
      </Provider>,
    );
    const area = screen.getByLabelText(/conversation persona prompt/i);
    fireEvent.change(area, { target: { value: 'Be a code reviewer.' } });
    fireEvent.click(screen.getByRole('button', { name: /save persona/i }));
    await waitFor(() => expect(onSave).toHaveBeenCalledWith('Be a code reviewer.'));

    fireEvent.click(screen.getByRole('button', { name: /export md/i }));
    expect(onExport).toHaveBeenCalledWith('md');
    fireEvent.click(screen.getByRole('button', { name: /export json/i }));
    expect(onExport).toHaveBeenCalledWith('json');
  });
});
