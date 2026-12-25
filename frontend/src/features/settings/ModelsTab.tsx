import { Check, Eye, Loader2, Pencil, Plus, RefreshCw, Trash2, Wifi } from 'lucide-react';
import { useState, type FormEvent } from 'react';
import {
  useAddManualModelMutation,
  useCreateProviderMutation,
  useDeleteProviderMutation,
  useGetModelsQuery,
  useGetProvidersQuery,
  useProbeModelVisionMutation,
  useRefreshProviderModelsMutation,
  useSetDefaultModelMutation,
  useTestProviderMutation,
  useUpdateModelMutation,
  useUpdateProviderMutation,
} from '../../app/api';
import { extractApiError } from '../../app/apiError';
import type { ModelOut, ProviderKind, ProviderOut } from '../../types/voxpilot';

function parseOptionalNumber(value: string): number | null {
  const cleaned = value.trim();
  if (!cleaned) return null;
  const parsed = Number(cleaned);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : null;
}

function parseTools(value: string): boolean | null {
  if (value === 'true') return true;
  if (value === 'false') return false;
  return null;
}

interface ProviderFormState {
  name: string;
  kind: ProviderKind;
  base_url: string;
  api_key: string;
  api_key_env: string;
  supports_model_discovery: boolean;
}

const EMPTY_PROVIDER_FORM: ProviderFormState = {
  name: '',
  kind: 'openai_compatible',
  base_url: '',
  api_key: '',
  api_key_env: '',
  supports_model_discovery: true,
};

const PROVIDER_PRESETS: Array<{
  label: string;
  name: string;
  kind: ProviderKind;
  base_url: string;
  supports_model_discovery: boolean;
}> = [
  {
    label: 'Ollama',
    name: 'Local Ollama',
    kind: 'openai_compatible',
    base_url: 'http://localhost:11434/v1',
    supports_model_discovery: true,
  },
  {
    label: 'LM Studio',
    name: 'LM Studio',
    kind: 'openai_compatible',
    base_url: 'http://localhost:1234/v1',
    supports_model_discovery: true,
  },
  {
    label: 'vLLM',
    name: 'Local vLLM',
    kind: 'openai_compatible',
    base_url: 'http://localhost:8001/v1',
    supports_model_discovery: true,
  },
  {
    label: 'OpenRouter',
    name: 'OpenRouter',
    kind: 'openai_compatible',
    base_url: 'https://openrouter.ai/api/v1',
    supports_model_discovery: true,
  },
  {
    label: 'Anthropic',
    name: 'Anthropic',
    kind: 'anthropic',
    base_url: 'https://api.anthropic.com',
    supports_model_discovery: false,
  },
];

export function ModelsTab() {
  const { data: providers = [], isLoading: loadingProviders } = useGetProvidersQuery();
  const { data: modelsData, isLoading: loadingModels } = useGetModelsQuery();
  const models = modelsData?.models ?? [];
  const defaultSelection = modelsData?.default ?? null;

  const [createProvider, { isLoading: creating }] = useCreateProviderMutation();
  const [updateProvider] = useUpdateProviderMutation();
  const [deleteProvider] = useDeleteProviderMutation();
  const [testProvider] = useTestProviderMutation();
  const [refreshProviderModels] = useRefreshProviderModelsMutation();
  const [addManualModel] = useAddManualModelMutation();
  const [updateModel] = useUpdateModelMutation();
  const [probeModelVision] = useProbeModelVisionMutation();
  const [setDefaultModel, { isLoading: savingDefault }] = useSetDefaultModelMutation();

  const [form, setForm] = useState<ProviderFormState>(EMPTY_PROVIDER_FORM);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [busyProviderId, setBusyProviderId] = useState<string | null>(null);
  const [providerResults, setProviderResults] = useState<Record<string, string>>({});
  const [probingModelKey, setProbingModelKey] = useState<string | null>(null);
  const [probeResults, setProbeResults] = useState<Record<string, { ok: boolean; text: string }>>({});
  const [defaultProviderId, setDefaultProviderId] = useState<string>('');
  const [defaultModelId, setDefaultModelId] = useState<string>('');
  const [manualModel, setManualModel] = useState({
    providerId: '',
    model_id: '',
    display_name: '',
    supports_tools: 'unknown',
    supports_vision: 'unknown',
    input_cost: '',
    output_cost: '',
  });
  const [editingModel, setEditingModel] = useState<string | null>(null);
  const [modelDraft, setModelDraft] = useState({
    display_name: '',
    supports_tools: 'unknown',
    supports_vision: 'unknown',
    input_cost: '',
    output_cost: '',
  });

  const resetForm = () => {
    setForm(EMPTY_PROVIDER_FORM);
    setEditingId(null);
  };

  const handleSubmitProvider = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setStatus(null);
    const name = form.name.trim();
    const baseUrl = form.base_url.trim();
    if (!name) return setError('Provider name is required.');
    if (!/^https?:\/\/[^/\s]+/i.test(baseUrl)) {
      return setError('Base URL must start with http:// or https://');
    }
    if (form.api_key_env.trim() && !/^[A-Z_][A-Z0-9_]*$/.test(form.api_key_env.trim())) {
      return setError('API key env var must match ^[A-Z_][A-Z0-9_]*$');
    }
    try {
      if (editingId) {
        const body: {
          name: string;
          kind: ProviderKind;
          base_url: string;
          supports_model_discovery: boolean;
          api_key_env?: string | null;
          api_key?: string;
        } = {
          name,
          kind: form.kind,
          base_url: baseUrl,
          supports_model_discovery: form.supports_model_discovery,
        };
        if (form.api_key_env.trim()) body.api_key_env = form.api_key_env.trim();
        if (form.api_key) body.api_key = form.api_key;
        await updateProvider({ id: editingId, body }).unwrap();
        setStatus(`Updated provider “${name}”.`);
      } else {
        await createProvider({
          name,
          kind: form.kind,
          base_url: baseUrl,
          api_key: form.api_key || undefined,
          api_key_env: form.api_key_env.trim() || null,
          supports_model_discovery: form.supports_model_discovery,
        }).unwrap();
        setStatus(`Added provider “${name}”.`);
      }
      resetForm();
    } catch (err) {
      setError(extractApiError(err, 'Could not save provider'));
    }
  };

  const startEdit = (provider: ProviderOut) => {
    setEditingId(provider.id);
    setError(null);
    setStatus(null);
    setForm({
      name: provider.name,
      kind: provider.kind,
      base_url: provider.base_url,
      api_key: '',
      api_key_env: '',
      supports_model_discovery: provider.supports_model_discovery,
    });
  };

  const handleDelete = async (provider: ProviderOut) => {
    setError(null);
    setStatus(null);
    try {
      await deleteProvider(provider.id).unwrap();
      setStatus(`Deleted provider “${provider.name}”.`);
      if (editingId === provider.id) resetForm();
    } catch (err) {
      setError(extractApiError(err, 'Could not delete provider'));
    }
  };

  const handleTest = async (provider: ProviderOut) => {
    setError(null);
    setBusyProviderId(provider.id);
    try {
      const result = await testProvider(provider.id).unwrap();
      setProviderResults((prev) => ({
        ...prev,
        [provider.id]: result.ok
          ? `Connection OK${result.latency_ms != null ? ` · ${result.latency_ms} ms` : ''}${
              result.model_count != null ? ` · ${result.model_count} models` : ''
            }`
          : `Test failed: ${result.error ?? 'unknown error'}`,
      }));
    } catch (err) {
      setProviderResults((prev) => ({
        ...prev,
        [provider.id]: `Test failed: ${extractApiError(err, 'provider unreachable')}`,
      }));
    } finally {
      setBusyProviderId(null);
    }
  };

  const handleRefresh = async (provider: ProviderOut) => {
    setError(null);
    setStatus(null);
    setBusyProviderId(provider.id);
    try {
      const discovered = await refreshProviderModels(provider.id).unwrap();
      setStatus(`Discovered ${discovered.length} models from ${provider.name}.`);
    } catch (err) {
      setError(extractApiError(err, 'Model discovery failed'));
    } finally {
      setBusyProviderId(null);
    }
  };

  const handleToggleProvider = async (provider: ProviderOut) => {
    setError(null);
    try {
      await updateProvider({ id: provider.id, body: { enabled: !provider.enabled } }).unwrap();
    } catch (err) {
      setError(extractApiError(err, 'Could not update provider'));
    }
  };

  const handleAddManualModel = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setStatus(null);
    const targetProvider = manualModel.providerId || providers[0]?.id || '';
    const modelId = manualModel.model_id.trim();
    if (!targetProvider) return setError('Add a provider before adding models.');
    if (!modelId) return setError('Model id is required.');
    try {
      await addManualModel({
        providerId: targetProvider,
        body: {
          model_id: modelId,
          display_name: manualModel.display_name.trim() || undefined,
          supports_tools: parseTools(manualModel.supports_tools),
          supports_vision: parseTools(manualModel.supports_vision),
          input_cost_per_1m: parseOptionalNumber(manualModel.input_cost),
          output_cost_per_1m: parseOptionalNumber(manualModel.output_cost),
        },
      }).unwrap();
      setStatus(`Added model “${modelId}”.`);
      setManualModel((prev) => ({ ...prev, model_id: '', display_name: '', input_cost: '', output_cost: '' }));
    } catch (err) {
      setError(extractApiError(err, 'Could not add model'));
    }
  };

  const startEditModel = (model: ModelOut) => {
    const key = `${model.provider_id}:${model.model_id}`;
    setEditingModel(key);
    setModelDraft({
      display_name: model.display_name,
      supports_tools:
        model.supports_tools === true ? 'true' : model.supports_tools === false ? 'false' : 'unknown',
      supports_vision:
        model.supports_vision === true
          ? 'true'
          : model.supports_vision === false
            ? 'false'
            : 'unknown',
      input_cost: model.input_cost_per_1m != null ? String(model.input_cost_per_1m) : '',
      output_cost: model.output_cost_per_1m != null ? String(model.output_cost_per_1m) : '',
    });
  };

  const saveModel = async (model: ModelOut) => {
    setError(null);
    try {
      await updateModel({
        providerId: model.provider_id,
        modelId: model.model_id,
        body: {
          display_name: modelDraft.display_name.trim() || model.model_id,
          supports_tools: parseTools(modelDraft.supports_tools),
          supports_vision: parseTools(modelDraft.supports_vision),
          input_cost_per_1m: parseOptionalNumber(modelDraft.input_cost),
          output_cost_per_1m: parseOptionalNumber(modelDraft.output_cost),
        },
      }).unwrap();
      setEditingModel(null);
    } catch (err) {
      setError(extractApiError(err, 'Could not update model'));
    }
  };

  const toggleModelEnabled = async (model: ModelOut) => {
    setError(null);
    try {
      await updateModel({
        providerId: model.provider_id,
        modelId: model.model_id,
        body: { enabled: !model.enabled },
      }).unwrap();
    } catch (err) {
      setError(extractApiError(err, 'Could not update model'));
    }
  };

  const handleProbeVision = async (model: ModelOut) => {
    const key = `${model.provider_id}:${model.model_id}`;
    setError(null);
    setProbingModelKey(key);
    try {
      const res = await probeModelVision({
        providerId: model.provider_id,
        modelId: model.model_id,
      }).unwrap();
      if (res.supports_vision === true) {
        setProbeResults((prev) => ({
          ...prev,
          [key]: {
            ok: true,
            text: `Vision verified · ${res.latency_ms} ms${
              res.response_preview ? ` · “${res.response_preview}”` : ''
            }`,
          },
        }));
      } else if (res.supports_vision === false && res.persisted) {
        setProbeResults((prev) => ({
          ...prev,
          [key]: {
            ok: false,
            text: `No vision support (${res.latency_ms} ms)${res.error ? ` · ${res.error}` : ''}`,
          },
        }));
      } else {
        setProbeResults((prev) => ({
          ...prev,
          [key]: {
            ok: false,
            text: `Probe inconclusive (unchanged): ${res.error ?? 'unknown error'}`,
          },
        }));
      }
    } catch (err) {
      setProbeResults((prev) => ({
        ...prev,
        [key]: {
          ok: false,
          text: `Probe failed: ${extractApiError(err, 'request error')}`,
        },
      }));
    } finally {
      setProbingModelKey(null);
    }
  };

  const defaultCandidates = models.filter((m) => m.available);
  const candidatesForProvider = defaultCandidates.filter(
    (m) => !defaultProviderId || m.provider_id === defaultProviderId,
  );
  const editingProvider = providers.find((p) => p.id === editingId);
  const apiKeyPlaceholder = editingProvider
    ? editingProvider.api_key_source === 'stored'
      ? '•••• stored — leave blank to keep'
      : editingProvider.api_key_source === 'env'
        ? 'Using env var — leave blank to keep (or override)'
        : 'Optional API key'
    : 'Optional for local providers';

  const handleSaveDefault = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setStatus(null);
    const modelId = defaultModelId || candidatesForProvider[0]?.model_id || '';
    const model = defaultCandidates.find(
      (m) =>
        (!defaultProviderId || m.provider_id === defaultProviderId) &&
        m.model_id === modelId,
    );
    if (!model) return setError('Pick an available default model.');
    try {
      await setDefaultModel({ provider_id: model.provider_id, model_id: model.model_id }).unwrap();
      setStatus(`Default model set to ${model.display_name}.`);
    } catch (err) {
      setError(extractApiError(err, 'Could not set default model'));
    }
  };

  return (
    <div className="space-y-5">
      {error && (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          {error}
        </div>
      )}
      {status && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
          {status}
        </div>
      )}

      <section className="vp-elevated rounded-xl border p-3.5 space-y-2.5">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--vp-muted)]">
          Global Default Model
        </h3>
        <form onSubmit={(e) => void handleSaveDefault(e)} className="flex flex-wrap items-end gap-2">
          <label className="min-w-[9rem] flex-1 text-xs">
            <span className="text-[var(--vp-muted)]">Provider</span>
            <select
              aria-label="Default model provider"
              value={defaultProviderId}
              onChange={(e) => {
                setDefaultProviderId(e.target.value);
                setDefaultModelId('');
              }}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none"
            >
              <option value="">All providers</option>
              {providers.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          <label className="min-w-[10rem] flex-1 text-xs">
            <span className="text-[var(--vp-muted)]">Model</span>
            <select
              aria-label="Default model"
              value={defaultModelId}
              onChange={(e) => setDefaultModelId(e.target.value)}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none"
            >
              <option value="">Choose model…</option>
              {candidatesForProvider.map((m) => (
                <option key={`${m.provider_id}:${m.model_id}`} value={m.model_id}>
                  {m.provider_name} · {m.display_name}
                </option>
              ))}
            </select>
          </label>
          <button
            type="submit"
            disabled={savingDefault}
            className="rounded-lg bg-sky-400 px-3 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-sky-300 disabled:opacity-50 cursor-pointer"
          >
            {savingDefault ? 'Saving…' : 'Set default'}
          </button>
        </form>
        <p className="text-[11px] text-[var(--vp-muted)]">
          Current default:{' '}
          {defaultSelection?.provider_id
            ? `${defaultSelection.provider_id} · ${defaultSelection.model_id}`
            : 'none selected yet'}
        </p>
      </section>

      <section className="space-y-2.5">
        <div className="flex items-center justify-between">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--vp-muted)]">
            Providers ({providers.length})
          </h3>
        </div>
        {loadingProviders && <p className="text-xs text-[var(--vp-muted)]">Loading providers…</p>}
        {!loadingProviders && providers.length === 0 && (
          <p className="rounded-xl border border-[var(--vp-border)] px-3 py-2.5 text-xs text-[var(--vp-muted)]">
            No providers yet. Add an OpenAI-compatible or Anthropic endpoint below.
          </p>
        )}
        <div className="space-y-2">
          {providers.map((provider) => {
            const keySource =
              provider.api_key_source === 'stored'
                ? 'Key stored'
                : provider.api_key_source === 'env'
                  ? 'Key from env'
                  : 'No key';
            return (
              <div key={provider.id} className="vp-elevated rounded-xl border p-3 space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="truncate text-sm font-medium">{provider.name}</span>
                      <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] text-[var(--vp-muted)]">
                        {provider.kind === 'anthropic' ? 'Anthropic' : 'OpenAI-compatible'}
                      </span>
                      <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] text-[var(--vp-muted)]">
                        {keySource}
                      </span>
                      {!provider.enabled && (
                        <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-300">
                          Disabled
                        </span>
                      )}
                    </div>
                    <p className="truncate text-[11px] text-[var(--vp-muted)]">{provider.base_url}</p>
                  </div>
                  <div className="flex shrink-0 items-center gap-1">
                    <button
                      type="button"
                      onClick={() => void handleToggleProvider(provider)}
                      className="rounded-lg border border-[var(--vp-border)] px-2 py-1 text-[11px] hover:bg-white/10 cursor-pointer"
                    >
                      {provider.enabled ? 'Disable' : 'Enable'}
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleTest(provider)}
                      disabled={busyProviderId === provider.id}
                      aria-label={`Test ${provider.name}`}
                      className="rounded-lg border border-[var(--vp-border)] p-1.5 hover:bg-white/10 disabled:opacity-50 cursor-pointer"
                      title="Test connection"
                    >
                      {busyProviderId === provider.id ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Wifi className="h-3.5 w-3.5" />
                      )}
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleRefresh(provider)}
                      disabled={busyProviderId === provider.id || !provider.supports_model_discovery}
                      aria-label={`Discover models for ${provider.name}`}
                      className="rounded-lg border border-[var(--vp-border)] p-1.5 hover:bg-white/10 disabled:opacity-50 cursor-pointer"
                      title="Discover models"
                    >
                      <RefreshCw className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => startEdit(provider)}
                      aria-label={`Edit ${provider.name}`}
                      className="rounded-lg border border-[var(--vp-border)] p-1.5 hover:bg-white/10 cursor-pointer"
                      title="Edit provider"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleDelete(provider)}
                      aria-label={`Delete ${provider.name}`}
                      className="rounded-lg border border-[var(--vp-border)] p-1.5 text-[var(--vp-muted)] hover:text-rose-400 hover:bg-white/10 cursor-pointer"
                      title="Delete provider"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
                {providerResults[provider.id] && (
                  <p className="rounded-lg bg-black/20 px-2 py-1 text-[11px] text-[var(--vp-muted)]">
                    {providerResults[provider.id]}
                  </p>
                )}
              </div>
            );
          })}
        </div>
      </section>

      <section className="vp-elevated rounded-xl border p-3.5 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--vp-muted)]">
            {editingId ? 'Edit Provider' : 'Add Provider'}
          </h3>
          {!editingId && (
            <div className="flex flex-wrap gap-1" aria-label="Quick provider presets">
              {PROVIDER_PRESETS.map((preset) => (
                <button
                  key={preset.label}
                  type="button"
                  onClick={() =>
                    setForm({
                      ...EMPTY_PROVIDER_FORM,
                      name: preset.name,
                      kind: preset.kind,
                      base_url: preset.base_url,
                      supports_model_discovery: preset.supports_model_discovery,
                    })
                  }
                  className="rounded-full border border-[var(--vp-border)] px-2 py-0.5 text-[10px] font-medium text-[var(--vp-muted)] hover:border-sky-400/50 hover:text-sky-400 cursor-pointer"
                >
                  {preset.label}
                </button>
              ))}
            </div>
          )}
        </div>
        <form onSubmit={(e) => void handleSubmitProvider(e)} className="space-y-2.5">
          <div className="grid gap-2.5 sm:grid-cols-2">
            <label className="text-xs">
              <span className="text-[var(--vp-muted)]">Name</span>
              <input
                type="text"
                aria-label="Provider name"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="Local Ollama"
                className="vp-surface mt-1 w-full rounded-lg border px-2.5 py-1.5 text-xs outline-none focus:border-sky-400/60"
              />
            </label>
            <label className="text-xs">
              <span className="text-[var(--vp-muted)]">Protocol</span>
              <select
                aria-label="Provider protocol"
                value={form.kind}
                onChange={(e) => setForm({ ...form, kind: e.target.value as ProviderKind })}
                className="vp-surface mt-1 w-full rounded-lg border px-2.5 py-1.5 text-xs outline-none"
              >
                <option value="openai_compatible">OpenAI-compatible</option>
                <option value="anthropic">Anthropic</option>
              </select>
            </label>
            <label className="text-xs sm:col-span-2">
              <span className="text-[var(--vp-muted)]">Base URL</span>
              <input
                type="url"
                aria-label="Provider base URL"
                value={form.base_url}
                onChange={(e) => setForm({ ...form, base_url: e.target.value })}
                placeholder="http://localhost:11434/v1"
                className="vp-surface mt-1 w-full rounded-lg border px-2.5 py-1.5 text-xs outline-none focus:border-sky-400/60"
              />
            </label>
            <label className="text-xs">
              <span className="text-[var(--vp-muted)]">API key (write-only)</span>
              <input
                type="password"
                aria-label="Provider API key"
                autoComplete="off"
                value={form.api_key}
                onChange={(e) => setForm({ ...form, api_key: e.target.value })}
                placeholder={apiKeyPlaceholder}
                className="vp-surface mt-1 w-full rounded-lg border px-2.5 py-1.5 text-xs outline-none focus:border-sky-400/60"
              />
            </label>
            <label className="text-xs">
              <span className="text-[var(--vp-muted)]">API key env var (optional)</span>
              <input
                type="text"
                aria-label="Provider API key env var"
                value={form.api_key_env}
                onChange={(e) => setForm({ ...form, api_key_env: e.target.value })}
                placeholder="LLM_API_KEY"
                className="vp-surface mt-1 w-full rounded-lg border px-2.5 py-1.5 text-xs outline-none focus:border-sky-400/60"
              />
            </label>
          </div>
          <label className="inline-flex items-center gap-2 text-xs">
            <input
              type="checkbox"
              checked={form.supports_model_discovery}
              onChange={(e) => setForm({ ...form, supports_model_discovery: e.target.checked })}
            />
            <span>Supports automatic model discovery</span>
          </label>
          <div className="flex items-center gap-2">
            <button
              type="submit"
              disabled={creating}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-400 px-3 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-sky-300 disabled:opacity-50 cursor-pointer"
            >
              <Plus className="h-3.5 w-3.5" />
              {editingId ? 'Save changes' : 'Add provider'}
            </button>
            {editingId && (
              <button
                type="button"
                onClick={resetForm}
                className="rounded-lg border border-[var(--vp-border)] px-3 py-1.5 text-xs hover:bg-white/10 cursor-pointer"
              >
                Cancel
              </button>
            )}
          </div>
        </form>
      </section>

      <section className="space-y-2.5">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--vp-muted)]">
          Models ({models.length})
        </h3>
        {loadingModels && <p className="text-xs text-[var(--vp-muted)]">Loading models…</p>}
        {!loadingModels && models.length === 0 && (
          <p className="rounded-xl border border-[var(--vp-border)] px-3 py-2.5 text-xs text-[var(--vp-muted)]">
            No models yet. Discover them from a provider or add one manually below.
          </p>
        )}
        <div className="space-y-2">
          {models.map((model) => {
            const key = `${model.provider_id}:${model.model_id}`;
            const isEditing = editingModel === key;
            return (
              <div key={key} className="vp-elevated rounded-xl border p-3 space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="truncate text-sm font-medium">{model.display_name}</span>
                      <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] text-[var(--vp-muted)]">
                        {model.provider_name}
                      </span>
                      <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] text-[var(--vp-muted)]">
                        {model.supports_tools === true
                          ? 'Tools'
                          : model.supports_tools === false
                            ? 'No tools'
                            : 'Tools unknown'}
                      </span>
                      <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] text-[var(--vp-muted)]">
                        {model.supports_vision === true
                          ? 'Vision'
                          : model.supports_vision === false
                            ? 'No vision'
                            : 'Vision unknown'}
                      </span>
                      {!model.enabled && (
                        <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-300">
                          Disabled
                        </span>
                      )}
                    </div>
                    <p className="truncate text-[11px] text-[var(--vp-muted)]">
                      {model.model_id} · {model.source}
                      {model.input_cost_per_1m != null || model.output_cost_per_1m != null
                        ? ` · $${model.input_cost_per_1m ?? '?'} in / $${model.output_cost_per_1m ?? '?'} out per 1M`
                        : ' · pricing unknown'}
                    </p>
                  </div>
                  <div className="flex shrink-0 items-center gap-1">
                    <button
                      type="button"
                      onClick={() => void handleProbeVision(model)}
                      disabled={probingModelKey === key || !model.available}
                      aria-label={`Test vision for ${model.model_id}`}
                      title="Probe image/vision capability with a tiny test PNG"
                      className="inline-flex items-center gap-1 rounded-lg border border-[var(--vp-border)] px-2 py-1 text-[11px] hover:bg-white/10 disabled:opacity-50 cursor-pointer"
                    >
                      {probingModelKey === key ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <Eye className="h-3 w-3" />
                      )}
                      <span>Test vision</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => void toggleModelEnabled(model)}
                      className="rounded-lg border border-[var(--vp-border)] px-2 py-1 text-[11px] hover:bg-white/10 cursor-pointer"
                    >
                      {model.enabled ? 'Disable' : 'Enable'}
                    </button>
                    <button
                      type="button"
                      onClick={() => (isEditing ? setEditingModel(null) : startEditModel(model))}
                      aria-label={`Edit ${model.model_id}`}
                      className="rounded-lg border border-[var(--vp-border)] p-1.5 hover:bg-white/10 cursor-pointer"
                      title="Edit capabilities & pricing"
                    >
                      {isEditing ? <Check className="h-3.5 w-3.5" /> : <Pencil className="h-3.5 w-3.5" />}
                    </button>
                  </div>
                </div>
                {probeResults[key] && (
                  <p
                    data-testid={`vision-probe-result-${model.model_id}`}
                    className={`rounded-lg px-2 py-1 text-[11px] ${
                      probeResults[key].ok
                        ? 'bg-emerald-500/10 text-emerald-300'
                        : 'bg-amber-500/10 text-amber-200'
                    }`}
                  >
                    {probeResults[key].text}
                  </p>
                )}
                {isEditing && (
                  <div className="grid gap-2 border-t border-[var(--vp-border)] pt-2 sm:grid-cols-2">
                    <label className="text-[11px]">
                      <span className="text-[var(--vp-muted)]">Display name</span>
                      <input
                        type="text"
                        aria-label={`Display name for ${model.model_id}`}
                        value={modelDraft.display_name}
                        onChange={(e) => setModelDraft({ ...modelDraft, display_name: e.target.value })}
                        className="vp-surface mt-1 w-full rounded-lg border px-2 py-1 text-xs outline-none"
                      />
                    </label>
                    <label className="text-[11px]">
                      <span className="text-[var(--vp-muted)]">Tool calling</span>
                      <select
                        aria-label={`Tool support for ${model.model_id}`}
                        value={modelDraft.supports_tools}
                        onChange={(e) => setModelDraft({ ...modelDraft, supports_tools: e.target.value })}
                        className="vp-surface mt-1 w-full rounded-lg border px-2 py-1 text-xs outline-none"
                      >
                        <option value="unknown">Unknown (learn on use)</option>
                        <option value="true">Supported</option>
                        <option value="false">Not supported</option>
                      </select>
                    </label>
                    <label className="text-[11px]">
                      <span className="text-[var(--vp-muted)]">Image / vision input</span>
                      <select
                        aria-label={`Vision support for ${model.model_id}`}
                        value={modelDraft.supports_vision}
                        onChange={(e) => setModelDraft({ ...modelDraft, supports_vision: e.target.value })}
                        className="vp-surface mt-1 w-full rounded-lg border px-2 py-1 text-xs outline-none"
                      >
                        <option value="unknown">Unknown (try on use)</option>
                        <option value="true">Supported</option>
                        <option value="false">Not supported</option>
                      </select>
                    </label>
                    <label className="text-[11px]">
                      <span className="text-[var(--vp-muted)]">Input $ / 1M tokens</span>
                      <input
                        type="number"
                        min="0"
                        step="0.01"
                        value={modelDraft.input_cost}
                        onChange={(e) => setModelDraft({ ...modelDraft, input_cost: e.target.value })}
                        className="vp-surface mt-1 w-full rounded-lg border px-2 py-1 text-xs outline-none"
                      />
                    </label>
                    <label className="text-[11px]">
                      <span className="text-[var(--vp-muted)]">Output $ / 1M tokens</span>
                      <input
                        type="number"
                        min="0"
                        step="0.01"
                        value={modelDraft.output_cost}
                        onChange={(e) => setModelDraft({ ...modelDraft, output_cost: e.target.value })}
                        className="vp-surface mt-1 w-full rounded-lg border px-2 py-1 text-xs outline-none"
                      />
                    </label>
                    <div className="sm:col-span-2">
                      <button
                        type="button"
                        onClick={() => void saveModel(model)}
                        className="rounded-lg bg-sky-400 px-3 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-sky-300 cursor-pointer"
                      >
                        Save overrides
                      </button>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>

      <section className="vp-elevated rounded-xl border p-3.5 space-y-2.5">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--vp-muted)]">
          Add Model Manually
        </h3>
        <form onSubmit={(e) => void handleAddManualModel(e)} className="grid gap-2 sm:grid-cols-2">
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">Provider</span>
            <select
              aria-label="Manual model provider"
              value={manualModel.providerId || providers[0]?.id || ''}
              onChange={(e) => setManualModel({ ...manualModel, providerId: e.target.value })}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none"
            >
              {providers.length === 0 && <option value="">No providers</option>}
              {providers.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">Model id</span>
            <input
              type="text"
              aria-label="Manual model id"
              value={manualModel.model_id}
              onChange={(e) => setManualModel({ ...manualModel, model_id: e.target.value })}
              placeholder="llama3.2:3b"
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none focus:border-sky-400/60"
            />
          </label>
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">Display name (optional)</span>
            <input
              type="text"
              aria-label="Manual model display name"
              value={manualModel.display_name}
              onChange={(e) => setManualModel({ ...manualModel, display_name: e.target.value })}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none"
            />
          </label>
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">Tool calling</span>
            <select
              aria-label="Manual model tool support"
              value={manualModel.supports_tools}
              onChange={(e) => setManualModel({ ...manualModel, supports_tools: e.target.value })}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none"
            >
              <option value="unknown">Unknown (learn on use)</option>
              <option value="true">Supported</option>
              <option value="false">Not supported</option>
            </select>
          </label>
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">Image / vision input</span>
            <select
              aria-label="Manual model vision support"
              value={manualModel.supports_vision}
              onChange={(e) => setManualModel({ ...manualModel, supports_vision: e.target.value })}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none"
            >
              <option value="unknown">Unknown (try on use)</option>
              <option value="true">Supported</option>
              <option value="false">Not supported</option>
            </select>
          </label>
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">Input $ / 1M tokens</span>
            <input
              type="number"
              min="0"
              step="0.01"
              value={manualModel.input_cost}
              onChange={(e) => setManualModel({ ...manualModel, input_cost: e.target.value })}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none"
            />
          </label>
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">Output $ / 1M tokens</span>
            <input
              type="number"
              min="0"
              step="0.01"
              value={manualModel.output_cost}
              onChange={(e) => setManualModel({ ...manualModel, output_cost: e.target.value })}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none"
            />
          </label>
          <div className="sm:col-span-2">
            <button
              type="submit"
              disabled={providers.length === 0}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-400 px-3 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-sky-300 disabled:opacity-50 cursor-pointer"
            >
              <Plus className="h-3.5 w-3.5" />
              Add model
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
