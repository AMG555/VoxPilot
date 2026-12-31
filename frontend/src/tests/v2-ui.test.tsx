import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { Provider } from 'react-redux';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { makeStore } from '../app/store';
import { FallbackRouteNotice } from '../components/FallbackRouteNotice';
import { MessageBubble } from '../features/chat/MessageBubble';
import { LanguagePill } from '../features/language/LanguagePill';
import { ModelPicker } from '../features/models/ModelPicker';
import { EnginesTab } from '../features/settings/EnginesTab';
import { ModelsTab } from '../features/settings/ModelsTab';
import { SettingsModal } from '../features/settings/SettingsModal';
import { SpeechSettingsTab } from '../features/settings/SpeechSettingsTab';
import { VoiceOrbOverlay } from '../features/voiceCall/VoiceOrbOverlay';
import { VoiceLibraryModal } from '../features/voices/VoiceLibraryModal';
import type {
  EngineInfo,
  EngineInstallJob,
  HardwareProfile,
  ModelOut,
  ProviderOut,
  SettingsPayload,
  VoiceProfile,
  VoiceRoute,
} from '../types/voxpilot';
import { useState } from 'react';

const jsonResponse = (data: unknown, status = 200) =>
  new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });

interface FetchCall {
  url: string;
  method: string;
  body?: unknown;
}

function installFetch(
  handler: (call: FetchCall) => Response | Promise<Response>,
): FetchCall[] {
  const calls: FetchCall[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url =
        typeof input === 'string'
          ? input
          : input instanceof URL
            ? input.href
            : input.url;
      const req = input instanceof Request ? input : null;
      const method = (init?.method ?? req?.method ?? 'GET').toUpperCase();
      let body: unknown;
      if (typeof init?.body === 'string') {
        try {
          body = JSON.parse(init.body);
        } catch {
          body = init.body;
        }
      } else if (req && method !== 'GET' && method !== 'HEAD') {
        try {
          const text = await req.clone().text();
          body = text ? JSON.parse(text) : undefined;
        } catch {
          body = undefined;
        }
      }
      const call = { url, method, body };
      calls.push(call);
      return handler(call);
    }),
  );
  return calls;
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const provider: ProviderOut = {
  id: 'p1',
  name: 'Local Ollama',
  kind: 'openai_compatible',
  base_url: 'http://localhost:11434/v1',
  api_key_source: 'stored',
  has_api_key: true,
  enabled: true,
  supports_model_discovery: true,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
};

const model: ModelOut = {
  provider_id: 'p1',
  provider_name: 'Local Ollama',
  model_id: 'llama3.2:3b',
  display_name: 'Llama 3.2 3B',
  context_window: 131072,
  supports_tools: true,
  supports_streaming: true,
  supports_stream_usage: true,
  input_cost_per_1m: null,
  output_cost_per_1m: null,
  source: 'manual',
  enabled: true,
  available: true,
};

const fallbackRoute: VoiceRoute = {
  type: 'voice_route',
  turn_id: 2,
  requested_voice_id: 'voice-clone-ml',
  resolved_voice_id: 'piper-ml_IN-arjun-medium',
  engine_id: 'piper',
  mode: 'fallback',
  language: 'ml-IN',
  fallback_reason: 'clone_engine_missing',
  uses_network: false,
  notice: 'Cloned voice unavailable for ml-IN; using local Malayalam preset.',
};

const hardwareProfile: HardwareProfile = {
  tier: 'tier_3_pro',
  tier_label: 'Tier 3 Pro',
  cpu_cores: 8,
  ram_mb: 16384,
  cuda_available: true,
  mps_available: false,
  vram_mb: 6144,
  gpu_name: 'Test GPU',
  stt_device: 'cpu',
  stt_model: 'small',
  tts_device: 'cuda',
  recommended_clone_tts: 'qwen3-tts',
  recommended_preset_tts: 'kokoro',
  recommended_tts_engines: ['kokoro', 'piper', 'qwen3-tts'],
  speech_cost_per_min_usd: 0,
  installed_engines: {},
  simd: { avx: true, avx2: true, avx512: false, neon: false },
  accelerators: [{ kind: 'cuda', name: 'Test GPU', vram_mb: 6144 }],
  latency_disclaimer:
    'Experimental estimates, not guarantees. VoxPilot is not a low-latency real-time product.',
  latency_estimates: [
    {
      id: 'local_clone_gpu',
      label: 'Local cloned voice (GPU, OmniVoice reference)',
      engine_reference: 'OmniVoice clone scaled from GTX 1650 4 GB reference',
      basis: 'hardware_scaled',
      reply_assumption: 'Voice turn ~3 s reply; text turn two-sentence reply.',
      voice_turn_first_audio_ms: { min_ms: 12000, max_ms: 15200 },
      voice_turn_complete_ms: { min_ms: 23200, max_ms: 28800 },
      text_turn_first_audio_ms: { min_ms: 20000, max_ms: 26400 },
      text_turn_complete_ms: { min_ms: 38400, max_ms: 47200 },
      cold_start_add_ms: { min_ms: 48000, max_ms: 80000 },
      source_note: 'Reference measurements on a 4 GB GTX 1650 host.',
    },
  ],
};

const settingsPayload: SettingsPayload = {
  language_directive: 'auto',
  voice_fallback_mode: 'language_fallback',
  tts_preferred_engine: 'auto',
  edge_tts_enabled: false,
  omnivoice_num_step: 0,
  default_voice_id: 'kokoro-af_heart',
  remote_tts: {
    enabled: false,
    base_url: '',
    model: '',
    voice_map: {},
    timeout_s: 30,
    has_api_key: false,
  },
  remote_stt: {
    enabled: false,
    base_url: '',
    model: 'whisper-1',
    timeout_s: 15,
    has_api_key: false,
  },
  stt_remote_rescue: { enabled: false, min_audio_seconds: 0.25 },
  has_remote_tts_key: false,
  has_remote_stt_key: false,
  edge_tts_disclosure:
    'Edge TTS uses neural preset voices over the network. It cannot clone voices and text leaves this host.',
  remote_tts_disclosure:
    'Remote TTS sends reply text to the configured endpoint. It cannot clone voices.',
  remote_stt_disclosure:
    'Audio from uncertain turns is sent to the configured STT endpoint.',
};

const restrictedEngine: EngineInfo = {
  id: 'omnivoice',
  display_name: 'OmniVoice',
  kind: 'local',
  supports_cloning: true,
  cross_lingual: true,
  supports_streaming: false,
  requires_network: false,
  languages: ['*'],
  min_tier: 'tier_3_pro',
  min_vram_mb: 4096,
  python_extra: 'omnivoice',
  python_module: 'omnivoice',
  license: 'Code Apache-2.0 / Weights CC-BY-NC-4.0',
  restricted: true,
  requires_ack: true,
  weights: [
    {
      id: 'omnivoice-model',
      url: 'https://huggingface.co/example/omnivoice/resolve/main/model.safetensors',
      sha256: 'a'.repeat(64),
      size_mb: 3380,
      dest: 'model.safetensors',
      gated: false,
    },
  ],
  manual_install_reason: null,
  notes: 'Restricted non-commercial weights; explicit opt-in required.',
  hardware_tier: 'tier_3_pro',
  compatible_with_hardware: true,
  python_package_installed: true,
  weights_installed: false,
  ready: false,
  status: 'weights_missing',
  missing_package: false,
  weights_missing: true,
  remote_disabled: false,
  not_supported: false,
  install_supported: true,
};

const voiceBase = {
  source: 'voxpersona' as const,
  engine_id: 'chatterbox-nano',
  gender: 'female',
  description: 'Imported profile',
  reference_transcript: null,
  has_embedding: true,
  compatible_engines: ['chatterbox-nano'],
  ready: true,
  created_at: '2026-01-01T00:00:00Z',
};

const clonedVoices: VoiceProfile[] = [
  {
    ...voiceBase,
    id: 'voice-ready',
    name: 'Ready Clone',
    language: 'en-US',
    available_engines: ['chatterbox-nano'],
    fallback_only: false,
  },
  {
    ...voiceBase,
    id: 'voice-fallback',
    name: 'Fallback Clone',
    language: 'ml-IN',
    available_engines: [],
    fallback_only: true,
  },
  {
    id: 'edge:ml-IN-Voice',
    name: 'Malayalam Edge',
    source: 'preset',
    engine_id: 'edge-tts',
    language: 'ml-IN',
    gender: 'Female',
    description: null,
    reference_transcript: null,
    has_embedding: false,
    compatible_engines: ['edge-tts'],
    available_engines: ['edge-tts'],
    fallback_only: true,
    ready: true,
    created_at: '2026-01-01T00:00:00Z',
  },
];

function LanguageHarness() {
  const [value, setValue] = useState('auto');
  return <LanguagePill value={value} onChange={setValue} />;
}

describe('VoxPilot V2 UI', () => {
  it('language pill selects common languages and validates custom BCP-47 tags', () => {
    render(<LanguageHarness />);
    fireEvent.click(screen.getByRole('button', { name: /language directive: auto/i }));
    fireEvent.click(screen.getByRole('button', { name: /malayalam ml-in/i }));
    expect(
      screen.getByRole('button', { name: /language directive: ml-IN/i }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /language directive: ml-IN/i }));
    const custom = screen.getByLabelText(/custom language tag/i);
    fireEvent.change(custom, { target: { value: 'not a tag!' } });
    fireEvent.click(screen.getByRole('button', { name: /^set$/i }));
    expect(screen.getByText(/valid bcp-47 tag/i)).toBeInTheDocument();

    fireEvent.change(custom, { target: { value: 'es-ES' } });
    fireEvent.click(screen.getByRole('button', { name: /^set$/i }));
    expect(
      screen.getByRole('button', { name: /language directive: es-ES/i }),
    ).toBeInTheDocument();
  });

  it('model picker groups by provider, shows disabled reasons, warnings, and selection', () => {
    const onSelect = vi.fn();
    const onManage = vi.fn();
    const disabledProvider: ProviderOut = {
      ...provider,
      id: 'p2',
      name: 'Disabled Cloud',
      enabled: false,
      api_key_source: 'none',
      has_api_key: false,
    };
    const toolLessModel: ModelOut = {
      ...model,
      model_id: 'plain-model',
      display_name: 'Plain Model',
      supports_tools: false,
    };
    const disabledModel: ModelOut = {
      ...model,
      model_id: 'off-model',
      display_name: 'Off Model',
      enabled: false,
    };
    const disabledProviderModel: ModelOut = {
      ...model,
      provider_id: 'p2',
      provider_name: 'Disabled Cloud',
      model_id: 'cloud-model',
      display_name: 'Cloud Model',
    };

    render(
      <ModelPicker
        providers={[provider, disabledProvider]}
        models={[model, toolLessModel, disabledModel, disabledProviderModel]}
        defaultSelection={{ provider_id: 'p1', model_id: 'llama3.2:3b' }}
        selectedProviderId={null}
        selectedModelId="plain-model"
        resolvedProviderId="p1"
        resolvedModelId="llama3.2:3b"
        webSearchEnabled={true}
        open={true}
        onToggle={vi.fn()}
        onSelect={onSelect}
        onUseDefault={vi.fn()}
        onManage={onManage}
      />,
    );

    expect(screen.getByText('Local Ollama')).toBeInTheDocument();
    expect(screen.getByText(/Disabled Cloud/)).toBeInTheDocument();
    expect(screen.getByText(/Model disabled/)).toBeInTheDocument();
    expect(screen.getByText(/Provider disabled/)).toBeInTheDocument();
    expect(screen.getByText(/does not support tool calling/i)).toBeInTheDocument();

    const offButton = screen.getByRole('button', { name: /Off Model/ });
    expect(offButton).toBeDisabled();
    const cloudButton = screen.getByRole('button', { name: /Cloud Model/ });
    expect(cloudButton).toBeDisabled();

    fireEvent.click(screen.getByRole('button', { name: /Llama 3.2 3B/ }));
    expect(onSelect).toHaveBeenCalledWith('p1', 'llama3.2:3b');

    fireEvent.click(screen.getByRole('button', { name: /manage providers & models/i }));
    expect(onManage).toHaveBeenCalledTimes(1);
  });

  it('renders fallback banner and assistant fallback badge', () => {
    const onDismiss = vi.fn();
    const { unmount } = render(
      <FallbackRouteNotice route={fallbackRoute} onDismiss={onDismiss} />,
    );
    expect(screen.getByTestId('fallback-route-banner')).toHaveTextContent(
      'Cloned voice unavailable for ml-IN',
    );
    expect(screen.getByTestId('fallback-route-banner')).toHaveTextContent(
      'Requested: voice-clone-ml',
    );
    expect(screen.getByTestId('fallback-route-banner')).toHaveTextContent(
      'piper-ml_IN-arjun-medium',
    );
    expect(screen.getByTestId('fallback-route-banner')).toHaveTextContent(
      'clone_engine_missing',
    );
    fireEvent.click(screen.getByRole('button', { name: /dismiss fallback notice/i }));
    expect(onDismiss).toHaveBeenCalledTimes(1);
    unmount();

    render(
      <MessageBubble
        message={{
          id: 'a1',
          conversation_id: 'c1',
          role: 'assistant',
          content: 'Namaskaram',
          language: 'ml-IN',
          citations: [],
          created_at: '2026-01-01T00:00:00Z',
          voice_route: fallbackRoute,
        }}
      />,
    );
    expect(screen.getByTestId('message-fallback-badge')).toHaveTextContent(
      'piper-ml_IN-arjun-medium',
    );
  });

  it('voice library shows clone readiness badges and labels preset-only voices', () => {
    render(
      <Provider store={makeStore()}>
        <VoiceLibraryModal
          open={true}
          voices={clonedVoices}
          selectedVoiceId="voice-ready"
          accessToken=""
          language="ml-IN"
          onClose={vi.fn()}
          onSelectVoice={vi.fn()}
        />
      </Provider>,
    );
    expect(screen.getByText('Clone ready')).toBeInTheDocument();
    expect(screen.getByText('Fallback only')).toBeInTheDocument();
    expect(screen.getByText('Edge preset')).toBeInTheDocument();
    expect(screen.getByText(/Preset-only network voices/i)).toBeInTheDocument();
  });

  it('voice orb shows caption language and fallback notice', () => {
    const onDismiss = vi.fn();
    render(
      <VoiceOrbOverlay
        open={true}
        status="speaking"
        searchDetail=""
        connectionStatus="connected"
        muted={false}
        showCaptions={true}
        micLevel={0.1}
        speakerLevel={0.5}
        liveUserCaption="നമസ്കാരം"
        liveAssistantCaption="Hello!"
        liveLanguage="ml-IN"
        liveLanguageSource="script"
        fallbackRoute={fallbackRoute}
        onToggleMute={vi.fn()}
        onToggleCaptions={vi.fn()}
        onDismissFallback={onDismiss}
        onInterrupt={vi.fn()}
        onEndCall={vi.fn()}
      />,
    );
    expect(screen.getByTestId('voice-caption-language')).toHaveTextContent('ml-IN');
    expect(screen.getByTestId('fallback-route-banner')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /dismiss fallback notice/i }));
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });

  it('provider form validates input and keeps API keys write-only', async () => {
    const calls = installFetch(({ url, method }) => {
      if (url.endsWith('/api/providers') && method === 'GET') {
        return jsonResponse({ providers: [provider] });
      }
      if (url.endsWith('/api/models') && method === 'GET') {
        return jsonResponse({ default: { provider_id: null, model_id: null }, models: [model] });
      }
      if (url.endsWith('/api/providers') && method === 'POST') {
        return jsonResponse(
          {
            ...provider,
            id: 'p-new',
            name: 'New Provider',
            base_url: 'http://localhost:9000/v1',
            api_key_source: 'stored',
          },
          201,
        );
      }
      if (url.endsWith('/api/settings/llm') && method === 'PUT') {
        return jsonResponse({ default: { provider_id: 'p1', model_id: 'llama3.2:3b' } });
      }
      return jsonResponse({ detail: { code: 'NOT_FOUND', message: 'not found' } }, 404);
    });

    render(
      <Provider store={makeStore()}>
        <ModelsTab />
      </Provider>,
    );

    await screen.findByRole('button', { name: /edit local ollama/i });
    fireEvent.change(screen.getByLabelText(/^default model$/i), {
      target: { value: 'llama3.2:3b' },
    });
    fireEvent.click(screen.getByRole('button', { name: /^set default$/i }));
    await screen.findByText(/default model set to/i);
    const defaultCall = calls.find((c) => c.url.endsWith('/api/settings/llm'));
    expect(defaultCall?.body).toEqual({ provider_id: 'p1', model_id: 'llama3.2:3b' });

    fireEvent.click(screen.getByRole('button', { name: /edit local ollama/i }));
    const keyInput = screen.getByLabelText(/^provider api key$/i) as HTMLInputElement;
    expect(keyInput.value).toBe('');
    expect(keyInput.placeholder).toMatch(/•••• stored/);
    fireEvent.click(screen.getByRole('button', { name: /^cancel$/i }));

    fireEvent.click(screen.getByRole('button', { name: /add provider/i }));
    expect(screen.getByText(/provider name is required/i)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/provider name/i), {
      target: { value: 'New Provider' },
    });
    fireEvent.change(screen.getByLabelText(/provider base url/i), {
      target: { value: 'ftp://bad' },
    });
    fireEvent.click(screen.getByRole('button', { name: /add provider/i }));
    expect(screen.getByText(/base url must start with http/i)).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'POST')).toBe(false);

    fireEvent.change(screen.getByLabelText(/provider base url/i), {
      target: { value: 'http://localhost:9000/v1' },
    });
    fireEvent.change(screen.getByLabelText(/^provider api key$/i), {
      target: { value: 'super-secret-key' },
    });
    fireEvent.click(screen.getByRole('button', { name: /add provider/i }));

    await screen.findByText(/added provider/i);
    const post = calls.find((c) => c.method === 'POST');
    expect(post?.body).toMatchObject({
      name: 'New Provider',
      base_url: 'http://localhost:9000/v1',
      api_key: 'super-secret-key',
    });
    expect((screen.getByLabelText(/^provider api key$/i) as HTMLInputElement).value).toBe('');
    expect(screen.queryByText('super-secret-key')).not.toBeInTheDocument();
  });

  it('settings modal switches across all V2 tabs with disclosures', async () => {
    installFetch(({ url, method }) => {
      if (url.endsWith('/api/providers') && method === 'GET') {
        return jsonResponse({ providers: [provider] });
      }
      if (url.endsWith('/api/models') && method === 'GET') {
        return jsonResponse({ default: { provider_id: 'p1', model_id: model.model_id }, models: [model] });
      }
      if (url.endsWith('/api/settings') && method === 'GET') {
        return jsonResponse(settingsPayload);
      }
      if (url.endsWith('/api/system/hardware') && method === 'GET') {
        return jsonResponse(hardwareProfile);
      }
      if (url.endsWith('/api/engines') && method === 'GET') {
        return jsonResponse({
          hardware_tier: hardwareProfile.tier,
          tier_label: hardwareProfile.tier_label,
          engines: [restrictedEngine],
        });
      }
      return jsonResponse({ detail: { code: 'NOT_FOUND', message: 'not found' } }, 404);
    });

    render(
      <Provider store={makeStore()}>
        <SettingsModal
          open={true}
          rate={1}
          theme="dark"
          accessToken=""
          hardware={hardwareProfile}
          runtimeInfo={{
            llm_provider: 'openai',
            llm_model: 'local-model',
            web_search_enabled: true,
            search_backend: 'duckduckgo-html',
            default_voice_id: 'kokoro-af_heart',
            speech_cost_per_min_usd: 0,
            stt_remote_rescue_enabled: false,
            language_directive: 'auto',
            voice_fallback_mode: 'language_fallback',
            edge_tts_enabled: false,
          }}
          lastMetrics={null}
          onClose={vi.fn()}
          onRateChange={vi.fn()}
          onToggleTheme={vi.fn()}
          onTokenChange={vi.fn()}
        />
      </Provider>,
    );

    expect(screen.getByText('Speaking Pace')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'Models' }));
    await screen.findByText('Global Default Model');

    fireEvent.click(screen.getByRole('tab', { name: 'Speech & Language' }));
    await screen.findByText('Language & Voice Routing');
    expect(screen.getByText(/cannot clone voices and text leaves this host/i)).toBeInTheDocument();
    expect(screen.getByTestId('omnivoice-speed-settings')).toBeInTheDocument();
    expect(screen.getByText(/Quality\/speed tradeoff, not real-time synthesis/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'Engines' }));
    await screen.findByText(/Tier 3 Pro/);
    expect(screen.getByText('OmniVoice')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'Diagnostics' }));
    expect(screen.getByText('Last Turn Telemetry')).toBeInTheDocument();
    expect(screen.getByText(/No turns yet this session/i)).toBeInTheDocument();
  });

  it('validates and saves OmniVoice denoising step override', async () => {
    let current: SettingsPayload = { ...settingsPayload, omnivoice_num_step: 0 };
    const calls = installFetch(({ url, method, body }) => {
      if (url.endsWith('/api/settings') && method === 'GET') {
        return jsonResponse(current);
      }
      if (url.endsWith('/api/settings') && method === 'PATCH') {
        const patch = body as { omnivoice_num_step?: number };
        current = { ...current, ...patch };
        return jsonResponse(current);
      }
      if (url.endsWith('/api/engines') && method === 'GET') {
        return jsonResponse({
          hardware_tier: hardwareProfile.tier,
          tier_label: hardwareProfile.tier_label,
          engines: [],
        });
      }
      return jsonResponse({ detail: { code: 'NOT_FOUND', message: 'not found' } }, 404);
    });

    render(
      <Provider store={makeStore()}>
        <SpeechSettingsTab />
      </Provider>,
    );

    const input = await screen.findByLabelText('OmniVoice denoising steps');
    expect(input).toHaveValue(0);
    expect(screen.getByText(/~10\.2 s at 24 steps vs ~4\.3 s at 12 steps/i)).toBeInTheDocument();

    fireEvent.change(input, { target: { value: '3' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save OmniVoice speed' }));
    expect(
      await screen.findByText(
        'OmniVoice steps must be 0 (bundle default) or an integer from 4 to 64.',
      ),
    ).toBeInTheDocument();
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false);

    fireEvent.change(input, { target: { value: '12' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save OmniVoice speed' }));
    expect(await screen.findByText('OmniVoice speed setting saved.')).toBeInTheDocument();
    await waitFor(() => {
      const patchCall = calls.find((c) => c.method === 'PATCH');
      expect(patchCall?.body).toEqual({ omnivoice_num_step: 12 });
    });
    expect(await screen.findByText('Current status: 12 steps override.')).toBeInTheDocument();

    fireEvent.change(input, { target: { value: '0' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save OmniVoice speed' }));
    await waitFor(() => {
      const patches = calls.filter((c) => c.method === 'PATCH');
      expect(patches.at(-1)?.body).toEqual({ omnivoice_num_step: 0 });
    });
    expect(await screen.findByText('Current status: bundle default.')).toBeInTheDocument();
  });

  it('engine installer requires restricted consent, polls progress, and cancels', async () => {
    const activeJob: EngineInstallJob = {
      id: 'job-1',
      engine_id: 'omnivoice',
      status: 'downloading',
      progress_pct: 42,
      bytes_downloaded: 1024,
      bytes_total: 2048,
      message: 'downloading model',
      error: null,
      started_at: '2026-01-01T00:00:00Z',
      finished_at: null,
    };
    const cancelledJob: EngineInstallJob = {
      ...activeJob,
      status: 'cancelled',
      message: 'cancelled',
      finished_at: '2026-01-01T00:01:00Z',
    };
    const calls = installFetch(({ url, method, body }) => {
      if (url.endsWith('/api/system/hardware') && method === 'GET') {
        return jsonResponse(hardwareProfile);
      }
      if (url.endsWith('/api/engines') && method === 'GET') {
        return jsonResponse({
          hardware_tier: hardwareProfile.tier,
          tier_label: hardwareProfile.tier_label,
          engines: [restrictedEngine],
        });
      }
      if (url.endsWith('/api/engines/omnivoice/install') && method === 'POST') {
        expect(body).toEqual({ accept_restricted_license: true });
        return jsonResponse({ job_id: 'job-1' }, 202);
      }
      if (url.endsWith('/api/engines/jobs/job-1') && method === 'GET') {
        return jsonResponse(activeJob);
      }
      if (url.endsWith('/api/engines/jobs/job-1/cancel') && method === 'POST') {
        return jsonResponse(cancelledJob);
      }
      return jsonResponse({ detail: { code: 'NOT_FOUND', message: 'not found' } }, 404);
    });

    render(
      <Provider store={makeStore()}>
        <EnginesTab />
      </Provider>,
    );

    await screen.findByText('OmniVoice');
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(0);

    fireEvent.click(screen.getByRole('button', { name: /install weights/i }));
    const dialog = screen.getByRole('dialog', { name: /install omnivoice/i });
    const ack = within(dialog).getByLabelText(/accept restricted license/i);
    const start = within(dialog).getByRole('button', { name: /start download/i });
    expect(start).toBeDisabled();
    fireEvent.click(ack);
    expect(start).not.toBeDisabled();
    expect(within(dialog).getByText(/CC-BY-NC-4.0/)).toBeInTheDocument();

    fireEvent.click(start);
    await waitFor(() => expect(screen.getByText(/downloading · 42%/)).toBeInTheDocument());
    const installCall = calls.find((c) => c.url.endsWith('/api/engines/omnivoice/install'));
    expect(installCall?.body).toEqual({ accept_restricted_license: true });

    fireEvent.click(screen.getByRole('button', { name: /^cancel$/i }));
    await waitFor(() =>
      expect(calls.some((c) => c.url.endsWith('/api/engines/jobs/job-1/cancel'))).toBe(true),
    );
  });
});
