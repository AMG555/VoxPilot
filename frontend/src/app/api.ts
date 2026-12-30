import { createApi, fetchBaseQuery } from '@reduxjs/toolkit/query/react';
import type {
  ConversationDetail,
  ConversationSummary,
  EngineInfo,
  EngineInstallJob,
  EnginesResponse,
  HardwareProfile,
  HealthInfo,
  ModelCreateInput,
  ModelOut,
  ModelsResponse,
  ModelUpdateInput,
  ProviderCreateInput,
  ProviderOut,
  ProviderTestResult,
  ProviderUpdateInput,
  RuntimeInfo,
  Selection,
  SettingsPatch,
  SettingsPayload,
  TTSRequest,
  TTSResult,
  VisionProbeResult,
  VoiceListResponse,
  VoiceProfile,
} from '../types/voxpilot';

interface TokenState {
  chat: {
    accessToken: string;
  };
}

export interface UpdateConversationInput {
  id: string;
  title?: string;
  voice_id?: string;
  language_directive?: string;
  system_prompt?: string;
  llm_provider_id?: string | null;
  llm_model?: string | null;
}

export const voxpilotApi = createApi({
  reducerPath: 'voxpilotApi',
  baseQuery: fetchBaseQuery({
    baseUrl:
      import.meta.env.VITE_API_URL ||
      (typeof window !== 'undefined' ? window.location.origin : ''),
    prepareHeaders: (headers, { getState }) => {
      const state = getState() as TokenState;
      const token = state.chat?.accessToken;
      if (token) {
        headers.set('Authorization', `Bearer ${token}`);
      }
      return headers;
    },
  }),
  tagTypes: ['Voice', 'Conversation', 'System', 'Provider', 'Model', 'Engine', 'EngineJob', 'Settings'],
  endpoints: (builder) => ({
    getHealth: builder.query<HealthInfo, void>({
      query: () => '/api/system/health',
      providesTags: ['System'],
    }),
    getHardware: builder.query<HardwareProfile, void>({
      query: () => '/api/system/hardware',
      providesTags: ['System'],
    }),
    getRuntimeInfo: builder.query<RuntimeInfo, void>({
      query: () => '/api/system/info',
      providesTags: ['System'],
    }),
    getVoices: builder.query<VoiceListResponse, void>({
      query: () => '/api/voices',
      providesTags: ['Voice'],
    }),
    importVoxPersona: builder.mutation<VoiceProfile, File>({
      query: (file) => {
        const formData = new FormData();
        formData.append('file', file);
        return {
          url: '/api/voices/import',
          method: 'POST',
          body: formData,
        };
      },
      invalidatesTags: ['Voice'],
    }),
    deleteVoice: builder.mutation<void, string>({
      query: (profileId) => ({
        url: `/api/voices/${encodeURIComponent(profileId)}`,
        method: 'DELETE',
      }),
      invalidatesTags: ['Voice'],
    }),
    synthesizeSpeech: builder.mutation<TTSResult, TTSRequest>({
      queryFn: async (arg, api) => {
        const token = (api.getState() as TokenState).chat?.accessToken;
        const base =
          import.meta.env.VITE_API_URL ||
          (typeof window !== 'undefined' ? window.location.origin : '');
        const headers: Record<string, string> = { 'Content-Type': 'application/json' };
        if (token) headers.Authorization = `Bearer ${token}`;
        try {
          const resp = await fetch(`${base}/api/tts`, {
            method: 'POST',
            headers,
            body: JSON.stringify(arg),
          });
          if (!resp.ok) {
            let data: unknown = resp.statusText || `HTTP ${resp.status}`;
            try {
              data = await resp.json();
            } catch {
              // Keep status text when the error body is not JSON.
            }
            return { error: { status: resp.status, data } };
          }
          const blob = await resp.blob();
          const mode = resp.headers.get('X-VoxPilot-Voice-Mode') ?? 'preset';
          return {
            data: {
              blob,
              requestedVoiceId: resp.headers.get('X-VoxPilot-Requested-Voice') ?? '',
              resolvedVoiceId: resp.headers.get('X-VoxPilot-Resolved-Voice') ?? '',
              engine: resp.headers.get('X-VoxPilot-Engine') ?? '',
              mode: mode === 'clone' || mode === 'fallback' ? mode : 'preset',
              language: resp.headers.get('X-VoxPilot-Language') ?? '',
              fallbackReason: resp.headers.get('X-VoxPilot-Fallback-Reason') ?? '',
              usesNetwork: resp.headers.get('X-VoxPilot-Uses-Network') === 'true',
              audioSeconds: Number(resp.headers.get('X-VoxPilot-Audio-Seconds') ?? 0) || 0,
            },
          };
        } catch (err) {
          return {
            error: {
              status: 'FETCH_ERROR',
              error: err instanceof Error ? err.message : 'Network request failed',
            },
          };
        }
      },
    }),
    getConversations: builder.query<ConversationSummary[], void>({
      query: () => '/api/conversations',
      providesTags: ['Conversation'],
    }),
    getConversation: builder.query<ConversationDetail, string>({
      query: (id) => `/api/conversations/${encodeURIComponent(id)}`,
      providesTags: (_res, _err, id) => [{ type: 'Conversation', id }],
    }),
    createConversation: builder.mutation<
      ConversationSummary,
      { id?: string; title?: string; voice_id?: string }
    >({
      query: (body) => ({
        url: '/api/conversations',
        method: 'POST',
        body,
      }),
      invalidatesTags: ['Conversation'],
    }),
    updateConversation: builder.mutation<ConversationSummary, UpdateConversationInput>({
      query: ({ id, ...body }) => ({
        url: `/api/conversations/${encodeURIComponent(id)}`,
        method: 'PATCH',
        body,
      }),
      invalidatesTags: (_res, _err, arg) => ['Conversation', { type: 'Conversation', id: arg.id }],
    }),
    deleteConversation: builder.mutation<void, string>({
      query: (id) => ({
        url: `/api/conversations/${encodeURIComponent(id)}`,
        method: 'DELETE',
      }),
      invalidatesTags: ['Conversation'],
    }),

    // ---- LLM providers & models ----
    getProviders: builder.query<ProviderOut[], void>({
      query: () => '/api/providers',
      transformResponse: (res: { providers: ProviderOut[] }) => res.providers,
      providesTags: ['Provider'],
    }),
    createProvider: builder.mutation<ProviderOut, ProviderCreateInput>({
      query: (body) => ({ url: '/api/providers', method: 'POST', body }),
      invalidatesTags: ['Provider', 'Model'],
    }),
    updateProvider: builder.mutation<ProviderOut, { id: string; body: ProviderUpdateInput }>({
      query: ({ id, body }) => ({
        url: `/api/providers/${encodeURIComponent(id)}`,
        method: 'PATCH',
        body,
      }),
      invalidatesTags: ['Provider', 'Model', 'Conversation'],
    }),
    deleteProvider: builder.mutation<void, string>({
      query: (id) => ({
        url: `/api/providers/${encodeURIComponent(id)}`,
        method: 'DELETE',
      }),
      invalidatesTags: ['Provider', 'Model', 'Conversation'],
    }),
    testProvider: builder.mutation<ProviderTestResult, string>({
      query: (id) => ({
        url: `/api/providers/${encodeURIComponent(id)}/test`,
        method: 'POST',
      }),
    }),
    refreshProviderModels: builder.mutation<ModelOut[], string>({
      query: (id) => ({
        url: `/api/providers/${encodeURIComponent(id)}/models/refresh`,
        method: 'POST',
      }),
      transformResponse: (res: { models: ModelOut[] }) => res.models,
      invalidatesTags: ['Model', 'Provider'],
    }),
    addManualModel: builder.mutation<ModelOut, { providerId: string; body: ModelCreateInput }>({
      query: ({ providerId, body }) => ({
        url: `/api/providers/${encodeURIComponent(providerId)}/models`,
        method: 'POST',
        body,
      }),
      invalidatesTags: ['Model'],
    }),
    probeModelVision: builder.mutation<
      VisionProbeResult,
      { providerId: string; modelId: string }
    >({
      query: ({ providerId, modelId }) => ({
        url: `/api/providers/${encodeURIComponent(providerId)}/models/${encodeURIComponent(modelId)}/probe-vision`,
        method: 'POST',
      }),
      invalidatesTags: ['Model'],
    }),
    updateModel: builder.mutation<
      ModelOut,
      { providerId: string; modelId: string; body: ModelUpdateInput }
    >({
      query: ({ providerId, modelId, body }) => ({
        url: `/api/providers/${encodeURIComponent(providerId)}/models/${encodeURIComponent(modelId)}`,
        method: 'PATCH',
        body,
      }),
      invalidatesTags: ['Model'],
    }),
    getModels: builder.query<ModelsResponse, void>({
      query: () => '/api/models',
      providesTags: ['Model'],
    }),
    setDefaultModel: builder.mutation<{ default: Selection }, { provider_id: string; model_id: string }>({
      query: (body) => ({ url: '/api/settings/llm', method: 'PUT', body }),
      invalidatesTags: ['Model', 'System', 'Conversation'],
    }),

    // ---- Runtime settings ----
    getSettings: builder.query<SettingsPayload, void>({
      query: () => '/api/settings',
      providesTags: ['Settings'],
    }),
    updateSettings: builder.mutation<SettingsPayload, SettingsPatch>({
      query: (body) => ({ url: '/api/settings', method: 'PATCH', body }),
      invalidatesTags: ['Settings', 'System', 'Voice', 'Engine'],
    }),

    // ---- Engines ----
    getEngines: builder.query<EnginesResponse, void>({
      query: () => '/api/engines',
      providesTags: ['Engine'],
    }),
    installEngine: builder.mutation<{ job_id: string }, { engineId: string; acceptRestrictedLicense?: boolean }>({
      query: ({ engineId, acceptRestrictedLicense }) => ({
        url: `/api/engines/${encodeURIComponent(engineId)}/install`,
        method: 'POST',
        body: { accept_restricted_license: Boolean(acceptRestrictedLicense) },
      }),
      invalidatesTags: ['Engine'],
    }),
    acknowledgeEngineLicense: builder.mutation<{ engine: EngineInfo }, { engineId: string }>({
      query: ({ engineId }) => ({
        url: `/api/engines/${encodeURIComponent(engineId)}/acknowledge`,
        method: 'POST',
        body: { accept_restricted_license: true },
      }),
      invalidatesTags: ['Engine', 'Voice'],
    }),
    getEngineJob: builder.query<EngineInstallJob, string>({
      query: (jobId) => `/api/engines/jobs/${encodeURIComponent(jobId)}`,
      providesTags: (_res, _err, jobId) => [{ type: 'EngineJob', id: jobId }],
    }),
    cancelEngineJob: builder.mutation<EngineInstallJob, string>({
      query: (jobId) => ({
        url: `/api/engines/jobs/${encodeURIComponent(jobId)}/cancel`,
        method: 'POST',
      }),
      invalidatesTags: ['Engine'],
    }),
  }),
});

export const {
  useGetHealthQuery,
  useGetHardwareQuery,
  useGetRuntimeInfoQuery,
  useGetVoicesQuery,
  useImportVoxPersonaMutation,
  useDeleteVoiceMutation,
  useSynthesizeSpeechMutation,
  useGetConversationsQuery,
  useGetConversationQuery,
  useCreateConversationMutation,
  useUpdateConversationMutation,
  useDeleteConversationMutation,
  useGetProvidersQuery,
  useCreateProviderMutation,
  useUpdateProviderMutation,
  useDeleteProviderMutation,
  useTestProviderMutation,
  useRefreshProviderModelsMutation,
  useAddManualModelMutation,
  useUpdateModelMutation,
  useProbeModelVisionMutation,
  useGetModelsQuery,
  useSetDefaultModelMutation,
  useGetSettingsQuery,
  useUpdateSettingsMutation,
  useGetEnginesQuery,
  useInstallEngineMutation,
  useAcknowledgeEngineLicenseMutation,
  useGetEngineJobQuery,
  useCancelEngineJobMutation,
} = voxpilotApi;
