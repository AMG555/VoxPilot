import { Check, ChevronDown, Eye, Search, Settings2, Wrench, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { ModelOut, ProviderOut, Selection } from '../../types/voxpilot';

interface Props {
  providers: ProviderOut[];
  models: ModelOut[];
  defaultSelection: Selection | null;
  selectedProviderId: string | null;
  selectedModelId: string | null;
  resolvedProviderId: string | null;
  resolvedModelId: string | null;
  webSearchEnabled: boolean;
  open: boolean;
  onToggle: (open: boolean) => void;
  onSelect: (providerId: string, modelId: string) => void;
  onUseDefault: () => void;
  onManage: () => void;
}

export function ModelPicker({
  providers,
  models,
  defaultSelection,
  selectedProviderId,
  selectedModelId,
  resolvedProviderId,
  resolvedModelId,
  webSearchEnabled,
  open,
  onToggle,
  onSelect,
  onUseDefault,
  onManage,
}: Props) {
  const [query, setQuery] = useState('');
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) {
      setQuery('');
      return;
    }
    const handlePointerDown = (event: MouseEvent | TouchEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        onToggle(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        onToggle(false);
      }
    };
    document.addEventListener('mousedown', handlePointerDown);
    document.addEventListener('touchstart', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('touchstart', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [open, onToggle]);

  const activeProviderId = selectedProviderId ?? defaultSelection?.provider_id ?? resolvedProviderId;
  const activeModelId = selectedModelId ?? defaultSelection?.model_id ?? resolvedModelId;
  const activeModel = models.find(
    (m) => m.provider_id === activeProviderId && m.model_id === activeModelId,
  );
  const activeProvider = providers.find((p) => p.id === activeProviderId);
  const chipLabel = activeModel
    ? `${activeProvider?.name ?? activeModel.provider_name} · ${activeModel.display_name}`
    : providers.length === 0
      ? 'No provider configured'
      : 'Select model';

  const filtered = models.filter((m) => {
    const q = query.trim().toLowerCase();
    if (!q) return true;
    return (
      m.model_id.toLowerCase().includes(q) ||
      m.display_name.toLowerCase().includes(q) ||
      m.provider_name.toLowerCase().includes(q)
    );
  });

  const groups = providers.map((provider) => ({
    provider,
    items: filtered.filter((m) => m.provider_id === provider.id),
  }));
  const providerIds = new Set(providers.map((p) => p.id));
  const orphanModels = filtered.filter((m) => !providerIds.has(m.provider_id));

  const usesDefault = !selectedProviderId && !selectedModelId;

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        onClick={() => onToggle(!open)}
        aria-label={`Model picker: ${chipLabel}`}
        aria-expanded={open}
        className="inline-flex max-w-[13rem] items-center gap-1.5 rounded-full border border-[var(--vp-border)] px-2.5 py-1.5 text-xs font-medium hover:bg-white/5 cursor-pointer"
      >
        <span className="truncate">{chipLabel}</span>
        {activeModel?.supports_tools && <Wrench className="h-3 w-3 shrink-0 text-emerald-400" />}
        {activeModel?.supports_vision && (
          <Eye
            className="h-3 w-3 shrink-0 text-sky-400"
            data-testid="model-picker-vision-icon"
          />
        )}
        <ChevronDown className="h-3.5 w-3.5 shrink-0 text-[var(--vp-muted)]" />
      </button>

      {open && (
        <div className="vp-surface absolute right-0 z-40 mt-2 w-80 max-w-[92vw] rounded-xl border p-2 shadow-2xl">
          <div className="flex items-center gap-2 px-1 pb-2">
            <div className="vp-elevated flex min-w-0 flex-1 items-center gap-1.5 rounded-lg border px-2 py-1.5">
              <Search className="h-3.5 w-3.5 text-[var(--vp-muted)]" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search models or providers"
                aria-label="Search models"
                className="min-w-0 flex-1 bg-transparent text-xs outline-none"
              />
            </div>
            <button
              type="button"
              onClick={() => onToggle(false)}
              aria-label="Close model picker"
              className="rounded p-1 hover:bg-white/10 cursor-pointer"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>

          <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
            <button
              type="button"
              onClick={onUseDefault}
              className="flex w-full items-center justify-between rounded-lg px-2 py-1.5 text-left text-xs hover:bg-white/10 cursor-pointer"
            >
              <span>
                <span className="font-medium">Inherit global default</span>
                {defaultSelection?.model_id && (
                  <span className="ml-1.5 text-[var(--vp-muted)]">
                    {defaultSelection.model_id}
                  </span>
                )}
              </span>
              {usesDefault && <Check className="h-3.5 w-3.5 text-sky-400" />}
            </button>

            {groups.map(({ provider, items }) => (
              <div key={provider.id}>
                <p className="px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-[var(--vp-muted)]">
                  {provider.name}
                  {!provider.enabled && ' (disabled)'}
                </p>
                {!provider.enabled && (
                  <p className="px-2 pb-1 text-[11px] text-amber-400">
                    Provider is disabled — enable it in Settings → Models.
                  </p>
                )}
                {items.length === 0 && (
                  <p className="px-2 pb-1 text-[11px] text-[var(--vp-muted)]">
                    {provider.supports_model_discovery
                      ? 'No models discovered yet.'
                      : 'No manual models added yet.'}
                  </p>
                )}
                {items.map((model) => {
                  const disabledReason = !provider.enabled
                    ? 'Provider disabled'
                    : !model.enabled
                      ? 'Model disabled'
                      : !model.available
                        ? 'Unavailable'
                        : null;
                  const selected =
                    activeProviderId === model.provider_id && activeModelId === model.model_id;
                  return (
                    <button
                      key={`${model.provider_id}:${model.model_id}`}
                      type="button"
                      disabled={Boolean(disabledReason)}
                      onClick={() => onSelect(model.provider_id, model.model_id)}
                      className="flex w-full items-start justify-between gap-2 rounded-lg px-2 py-1.5 text-left text-xs hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-50 cursor-pointer"
                    >
                      <span className="min-w-0">
                        <span className="block truncate font-medium">{model.display_name}</span>
                        <span className="block truncate text-[11px] text-[var(--vp-muted)]">
                          {model.model_id}
                          {model.supports_tools === true && ' · Tools'}
                          {model.supports_tools === false && ' · No tools'}
                          {model.supports_vision === true && ' · Vision'}
                          {model.supports_vision === false && ' · No vision'}
                          {disabledReason && ` · ${disabledReason}`}
                        </span>
                      </span>
                      {selected && <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-sky-400" />}
                    </button>
                  );
                })}
              </div>
            ))}

            {orphanModels.map((model) => (
              <button
                key={`${model.provider_id}:${model.model_id}`}
                type="button"
                disabled
                className="flex w-full items-center justify-between rounded-lg px-2 py-1.5 text-left text-xs opacity-50"
              >
                <span>{model.provider_name} · {model.display_name} (unavailable)</span>
              </button>
            ))}
          </div>

          {activeModel?.supports_tools === false && webSearchEnabled && (
            <p className="mt-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-300">
              This model does not support tool calling. Web search will be skipped for turns
              using it.
            </p>
          )}

          {activeModel?.supports_vision === false && (
            <p className="mt-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-300">
              This model is marked as not accepting images. Image attachments are disabled until
              you update its Vision capability in Settings → Models or pick another model.
            </p>
          )}

          <div className="mt-2 border-t border-[var(--vp-border)] pt-2">
            <button
              type="button"
              onClick={onManage}
              className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs font-medium text-sky-400 hover:bg-white/5 cursor-pointer"
            >
              <Settings2 className="h-3.5 w-3.5" />
              Manage providers &amp; models
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
