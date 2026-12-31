export interface HealthInfo {
  status: string;
  service: string;
  auth_required: boolean;
}

export type HardwareTier =
  | 'tier_1_minimal'
  | 'tier_2_standard'
  | 'tier_3_pro'
  | 'tier_4_enterprise';

export type LatencyBasis =
  | 'measured_reference'
  | 'hardware_scaled'
  | 'network_dependent';

export interface LatencyRange {
  min_ms: number;
  max_ms: number;
}

export interface LatencyEstimate {
  id: string;
  label: string;
  engine_reference: string;
  basis: LatencyBasis;
  reply_assumption: string;
  voice_turn_first_audio_ms: LatencyRange;
  voice_turn_complete_ms: LatencyRange;
  text_turn_first_audio_ms: LatencyRange;
  text_turn_complete_ms: LatencyRange;
  cold_start_add_ms: LatencyRange;
  source_note: string;
}

export interface HardwareProfile {
  tier: HardwareTier;
  tier_label: string;
  cpu_cores: number;
  ram_mb: number;
  cuda_available: boolean;
  mps_available: boolean;
  vram_mb: number;
  gpu_name: string | null;
  stt_device: 'cpu' | 'cuda' | 'mps';
  stt_model: string;
  tts_device: 'cpu' | 'cuda' | 'mps';
  recommended_clone_tts: string | null;
  recommended_preset_tts: string;
  recommended_tts_engines: string[];
  speech_cost_per_min_usd: number;
  installed_engines: Record<string, boolean>;
  simd: Record<string, boolean>;
  accelerators: Array<{ kind: string; name: string; vram_mb: number }>;
  latency_disclaimer: string;
  latency_estimates: LatencyEstimate[];
}

export interface RuntimeInfo {
  llm_provider: string;
  llm_model: string;
  web_search_enabled: boolean;
  search_backend: string;
  default_voice_id: string;
  speech_cost_per_min_usd: number;
  stt_remote_rescue_enabled: boolean;
  language_directive: string;
  voice_fallback_mode: 'language_fallback' | 'strict';
  edge_tts_enabled: boolean;
}

export interface VoiceProfile {
  id: string;
  name: string;
  source: 'voxpersona' | 'preset';
  engine_id: string;
  language: string;
  gender: string | null;
  description: string | null;
  reference_transcript: string | null;
  has_embedding: boolean;
  compatible_engines: string[];
  available_engines: string[];
  fallback_only: boolean;
  ready: boolean;
  created_at: string;
}

export interface VoiceListResponse {
  default_voice_id: string;
  voices: VoiceProfile[];
}

export interface TTSRequest {
  text: string;
  voice_id?: string;
  language?: string;
  rate?: number;
  format?: 'wav';
}

export interface TTSResult {
  blob: Blob;
  requestedVoiceId: string;
  resolvedVoiceId: string;
  engine: string;
  mode: 'clone' | 'preset' | 'fallback';
  language: string;
  fallbackReason: string;
  usesNetwork: boolean;
  audioSeconds: number;
}

export interface Citation {
  title: string;
  url: string;
  domain: string;
  snippet: string;
}

export interface VoiceRoute {
  type?: 'voice_route';
  turn_id?: number;
  requested_voice_id: string;
  resolved_voice_id: string;
  engine_id: string;
  mode: 'clone' | 'preset' | 'fallback';
  language: string;
  fallback_reason: string | null;
  uses_network: boolean;
  notice: string | null;
}

export interface Attachment {
  id: string;
  media_type: string;
  data_base64: string;
  size_bytes: number;
}

export interface PendingAttachment {
  localId: string;
  name: string;
  media_type: string;
  data_base64: string;
  size_bytes: number;
}

export interface ChatMessage {
  id: string;
  conversation_id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  spoken_text?: string;
  language?: string;
  attachments?: Attachment[];
  citations: Citation[];
  created_at: string;
  llm_provider_id?: string | null;
  llm_model?: string | null;
  voice_route?: VoiceRoute | null;
}

export interface ConversationSummary {
  id: string;
  title: string;
  summary: string;
  voice_id: string;
  system_prompt?: string;
  llm_provider_id: string | null;
  llm_model: string | null;
  language_directive: string;
  last_language: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail extends ConversationSummary {
  messages: ChatMessage[];
}

export type VoiceCallStatus =
  | 'idle'
  | 'listening'
  | 'transcribing'
  | 'thinking'
  | 'searching'
  | 'speaking';

export interface ToolStatus {
  tool: string;
  query: string;
  status: 'running' | 'done' | 'error';
  results?: Citation[];
}

export interface TurnMetrics {
  turn_id: number;
  ms: Record<string, number>;
  usage: {
    prompt_tokens?: number;
    completion_tokens?: number;
    llm_cost_usd?: number | null;
    speech_cost_usd?: number;
    pricing_known?: boolean;
  };
  model?: string;
  llm_provider_id?: string | null;
  llm_model?: string | null;
  pricing_known?: boolean;
  language?: string;
  language_source?: string;
  stt_engine?: string | null;
  stt_remote_rescue?: boolean;
  tts_engine?: string | null;
  voice_mode?: 'clone' | 'preset' | 'fallback' | null;
  voice_fallback_reason?: string | null;
  tts_uses_network?: boolean;
  voice_route?: VoiceRoute | null;
  ephemeral_frame_source?: LiveFrameSource | null;
  speech_audio_seconds?: number;
}

export type LiveFrameSource = 'screen' | 'camera';

export interface EphemeralFrame {
  source: LiveFrameSource;
  media_type: string;
  data_base64: string;
  size_bytes: number;
}

export interface SessionStats {
  turnCount: number;
  totalPromptTokens: number;
  totalCompletionTokens: number;
  totalLlmCostUsd: number;
  totalSpeechAudioSeconds: number;
  recentTurns: TurnMetrics[];
}

export interface UiNotice {
  id: string;
  level: 'info' | 'warn' | 'error';
  message: string;
  scope?: 'chat' | 'voice';
  code?: string;
}

// ---- LLM providers & models ----

export type ProviderKind = 'openai_compatible' | 'anthropic';

export interface ProviderOut {
  id: string;
  name: string;
  kind: ProviderKind;
  base_url: string;
  api_key_source: 'stored' | 'env' | 'none';
  has_api_key: boolean;
  enabled: boolean;
  supports_model_discovery: boolean;
  created_at: string;
  updated_at: string;
}

export interface ProviderCreateInput {
  name: string;
  kind?: ProviderKind;
  base_url: string;
  api_key?: string;
  api_key_env?: string | null;
  supports_model_discovery?: boolean;
}

export interface ProviderUpdateInput {
  name?: string;
  kind?: ProviderKind;
  base_url?: string;
  api_key?: string;
  api_key_env?: string | null;
  enabled?: boolean;
  supports_model_discovery?: boolean;
}

export interface ModelOut {
  provider_id: string;
  provider_name: string;
  model_id: string;
  display_name: string;
  context_window: number | null;
  supports_tools: boolean | null;
  supports_vision?: boolean | null;
  supports_streaming: boolean;
  supports_stream_usage: boolean;
  input_cost_per_1m: number | null;
  output_cost_per_1m: number | null;
  source: 'discovered' | 'manual';
  enabled: boolean;
  available: boolean;
}

export interface ModelCreateInput {
  model_id: string;
  display_name?: string | null;
  context_window?: number | null;
  supports_tools?: boolean | null;
  supports_vision?: boolean | null;
  supports_streaming?: boolean;
  supports_stream_usage?: boolean;
  input_cost_per_1m?: number | null;
  output_cost_per_1m?: number | null;
}

export interface ModelUpdateInput {
  display_name?: string | null;
  context_window?: number | null;
  supports_tools?: boolean | null;
  supports_vision?: boolean | null;
  supports_streaming?: boolean | null;
  supports_stream_usage?: boolean | null;
  input_cost_per_1m?: number | null;
  output_cost_per_1m?: number | null;
  enabled?: boolean | null;
}

export interface Selection {
  provider_id: string | null;
  model_id: string | null;
}

export interface ModelsResponse {
  default: Selection;
  models: ModelOut[];
}

export interface ProviderTestResult {
  ok: boolean;
  latency_ms?: number | null;
  model_count?: number | null;
  error?: string | null;
}

export interface VisionProbeResult {
  ok: boolean;
  provider_id: string;
  model_id: string;
  supports_vision: boolean | null;
  latency_ms: number;
  response_preview?: string | null;
  error?: string | null;
  persisted: boolean;
}

// ---- Settings ----

export interface RemoteTTSSettings {
  enabled: boolean;
  base_url: string;
  model: string;
  voice_map: Record<string, string>;
  timeout_s: number;
  has_api_key: boolean;
}

export interface RemoteSTTSettings {
  enabled: boolean;
  base_url: string;
  model: string;
  timeout_s: number;
  has_api_key: boolean;
}

export interface SettingsPayload {
  language_directive: string;
  voice_fallback_mode: 'language_fallback' | 'strict';
  tts_preferred_engine: string;
  edge_tts_enabled: boolean;
  omnivoice_num_step: number;
  default_voice_id: string;
  remote_tts: RemoteTTSSettings;
  remote_stt: RemoteSTTSettings;
  stt_remote_rescue: { enabled: boolean; min_audio_seconds: number };
  has_remote_tts_key: boolean;
  has_remote_stt_key: boolean;
  edge_tts_disclosure: string;
  remote_tts_disclosure: string;
  remote_stt_disclosure: string;
}

export interface SettingsPatch {
  language_directive?: string;
  voice_fallback_mode?: 'language_fallback' | 'strict';
  tts_preferred_engine?: string;
  edge_tts_enabled?: boolean;
  omnivoice_num_step?: number;
  remote_tts?: {
    enabled?: boolean;
    base_url?: string;
    model?: string;
    voice_map?: Record<string, string>;
    timeout_s?: number;
    api_key?: string;
  };
  remote_stt?: {
    enabled?: boolean;
    base_url?: string;
    model?: string;
    timeout_s?: number;
    api_key?: string;
  };
  stt_remote_rescue?: { enabled?: boolean; min_audio_seconds?: number };
}

// ---- Engine catalog & installer ----

export interface EngineWeight {
  id: string;
  url: string;
  sha256: string;
  size_mb: number;
  dest: string;
  gated: boolean;
}

export type EngineStatus =
  | 'ready'
  | 'missing_package'
  | 'weights_missing'
  | 'not_supported'
  | 'remote_disabled'
  | 'restricted_ack_required';

export interface EngineInfo {
  id: string;
  display_name: string;
  kind: 'local' | 'remote';
  supports_cloning: boolean;
  cross_lingual: boolean;
  supports_streaming: boolean;
  requires_network: boolean;
  languages: string[];
  min_tier: HardwareTier;
  min_vram_mb: number;
  python_extra: string | null;
  python_module: string | null;
  license: string;
  restricted: boolean;
  requires_ack: boolean;
  weights: EngineWeight[];
  manual_install_reason: string | null;
  notes: string;
  hardware_tier: HardwareTier;
  compatible_with_hardware: boolean;
  python_package_installed: boolean;
  weights_installed: boolean;
  ready: boolean;
  status: EngineStatus;
  missing_package: boolean;
  weights_missing: boolean;
  remote_disabled: boolean;
  not_supported: boolean;
  install_supported: boolean;
  restricted_acknowledged?: boolean;
  restricted_ack_required?: boolean;
}

export interface EnginesResponse {
  hardware_tier: HardwareTier;
  tier_label: string;
  engines: EngineInfo[];
}

export interface EngineInstallJob {
  id: string;
  engine_id: string;
  status: 'queued' | 'downloading' | 'verifying' | 'installing' | 'ready' | 'failed' | 'cancelled';
  progress_pct: number;
  bytes_downloaded: number;
  bytes_total: number;
  message: string;
  error: string | null;
  started_at: string;
  finished_at: string | null;
}

export type SettingsTab = 'general' | 'models' | 'speech' | 'engines' | 'diagnostics';
