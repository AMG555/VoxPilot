import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Download,
  HardDrive,
  KeyRound,
  Loader2,
  Network,
  ShieldAlert,
  Timer,
  X,
} from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  useAcknowledgeEngineLicenseMutation,
  useCancelEngineJobMutation,
  useGetEngineJobQuery,
  useGetEnginesQuery,
  useGetHardwareQuery,
  useInstallEngineMutation,
} from '../../app/api';
import { extractApiError } from '../../app/apiError';
import type {
  EngineInfo,
  EngineInstallJob,
  LatencyBasis,
  LatencyRange,
} from '../../types/voxpilot';

function formatLatencyRange(range: LatencyRange): string {
  const fmt = (ms: number): string =>
    ms >= 10000 ? `${(ms / 1000).toFixed(0)} s` : `${(ms / 1000).toFixed(1)} s`;
  if (range.max_ms < 1000) {
    return `${range.min_ms}–${range.max_ms} ms`;
  }
  return `${fmt(range.min_ms)}–${fmt(range.max_ms)}`;
}

function latencyBasisLabel(basis: LatencyBasis): string {
  switch (basis) {
    case 'measured_reference':
      return 'Measured on reference class';
    case 'hardware_scaled':
      return 'Rough hardware-scaled estimate';
    case 'network_dependent':
      return 'Network-dependent estimate';
  }
}

function statusBadge(status: EngineInfo['status']): { label: string; className: string } {
  switch (status) {
    case 'ready':
      return { label: 'Ready', className: 'bg-emerald-500/15 text-emerald-300' };
    case 'remote_disabled':
      return { label: 'Remote disabled', className: 'bg-white/10 text-[var(--vp-muted)]' };
    case 'missing_package':
      return { label: 'Package missing', className: 'bg-amber-500/15 text-amber-300' };
    case 'weights_missing':
      return { label: 'Weights missing', className: 'bg-sky-500/15 text-sky-300' };
    case 'not_supported':
      return { label: 'Unsupported hardware', className: 'bg-rose-500/15 text-rose-300' };
    case 'restricted_ack_required':
      return { label: 'License ack required', className: 'bg-rose-500/15 text-rose-300' };
  }
}

function EngineJobProgress({
  jobId,
  onTerminal,
}: {
  jobId: string;
  onTerminal: (job: EngineInstallJob) => void;
}) {
  const [pollingInterval, setPollingInterval] = useState(1000);
  const { data: job, error } = useGetEngineJobQuery(jobId, { pollingInterval });
  const [cancelJob, { isLoading: cancelling }] = useCancelEngineJobMutation();
  const handledRef = useRef(false);

  useEffect(() => {
    if (!job) return;
    const terminal = ['ready', 'failed', 'cancelled'].includes(job.status);
    if (terminal) {
      setPollingInterval(0);
      if (!handledRef.current) {
        handledRef.current = true;
        onTerminal(job);
      }
    }
  }, [job, onTerminal]);

  if (error) {
    return <p className="text-[11px] text-rose-400">Job status unavailable: {extractApiError(error)}</p>;
  }
  if (!job) {
    return <p className="text-[11px] text-[var(--vp-muted)]">Starting install job…</p>;
  }
  const active = ['queued', 'downloading', 'verifying', 'installing'].includes(job.status);
  return (
    <div className="mt-2 space-y-1.5 rounded-lg border border-[var(--vp-border)] bg-black/10 p-2.5">
      <div className="flex items-center justify-between gap-2 text-[11px]">
        <span className="inline-flex items-center gap-1.5 font-medium">
          {active && <Loader2 className="h-3 w-3 animate-spin" />}
          <span>
            {job.status} · {job.progress_pct}%{job.message ? ` — ${job.message}` : ''}
          </span>
        </span>
        {active && (
          <button
            type="button"
            onClick={() => void cancelJob(job.id)}
            disabled={cancelling}
            className="rounded border border-[var(--vp-border)] px-2 py-0.5 text-[11px] hover:bg-white/10 disabled:opacity-50 cursor-pointer"
          >
            Cancel
          </button>
        )}
      </div>
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/10">
        <div
          className={`h-full rounded-full transition-all ${
            job.status === 'failed'
              ? 'bg-rose-400'
              : job.status === 'cancelled'
                ? 'bg-amber-400'
                : 'bg-sky-400'
          }`}
          style={{ width: `${Math.max(0, Math.min(100, job.progress_pct))}%` }}
        />
      </div>
      {job.error && <p className="text-[11px] text-rose-400">{job.error}</p>}
    </div>
  );
}

export function EnginesTab() {
  const { data: hardware } = useGetHardwareQuery();
  const { data: enginesData, isLoading, refetch } = useGetEnginesQuery();
  const [installEngine, { isLoading: starting }] = useInstallEngineMutation();
  const [acknowledgeLicense, { isLoading: acknowledging }] =
    useAcknowledgeEngineLicenseMutation();

  const [error, setError] = useState<string | null>(null);
  const [consentEngine, setConsentEngine] = useState<EngineInfo | null>(null);
  const [ackEngine, setAckEngine] = useState<EngineInfo | null>(null);
  const [restrictedAccepted, setRestrictedAccepted] = useState(false);
  const [ackAccepted, setAckAccepted] = useState(false);
  const [jobIds, setJobIds] = useState<Record<string, string>>({});

  const engines = enginesData?.engines ?? [];

  const handleJobTerminal = useCallback(
    (job: EngineInstallJob) => {
      if (job.status === 'ready') {
        void refetch();
      }
    },
    [refetch],
  );

  const startInstall = async (engine: EngineInfo, acceptRestricted: boolean) => {
    setError(null);
    try {
      const result = await installEngine({
        engineId: engine.id,
        acceptRestrictedLicense: acceptRestricted,
      }).unwrap();
      setJobIds((prev) => ({ ...prev, [engine.id]: result.job_id }));
      setConsentEngine(null);
      setRestrictedAccepted(false);
    } catch (err) {
      setError(extractApiError(err, 'Could not start engine install'));
      setConsentEngine(null);
    }
  };

  const acknowledgeRestricted = async (engine: EngineInfo) => {
    setError(null);
    try {
      await acknowledgeLicense({ engineId: engine.id }).unwrap();
      setAckEngine(null);
      setAckAccepted(false);
      void refetch();
    } catch (err) {
      setError(extractApiError(err, 'Could not acknowledge engine license'));
      setAckEngine(null);
    }
  };

  const gated = (engine: EngineInfo) =>
    Boolean(engine.manual_install_reason) || engine.weights.some((w) => w.gated);

  return (
    <div className="space-y-5">
      {error && (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          {error}
        </div>
      )}

      <section className="vp-elevated rounded-xl border p-3.5 space-y-2 text-xs">
        <div className="flex items-center justify-between">
          <span className="inline-flex items-center gap-1.5 text-sm font-semibold">
            <Cpu className="h-4 w-4 text-sky-400" />
            {hardware?.tier_label ?? enginesData?.tier_label ?? 'Hardware Tier'}
          </span>
          <span className="rounded bg-white/10 px-2 py-0.5 font-mono text-[10px] text-[var(--vp-muted)]">
            {hardware?.tier ?? enginesData?.hardware_tier ?? '–'}
          </span>
        </div>
        {hardware ? (
          <div className="grid grid-cols-2 gap-y-1 text-[var(--vp-muted)]">
            <span>CPU / RAM</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {hardware.cpu_cores} cores / {Math.round(hardware.ram_mb / 1024)} GB
            </span>
            <span>GPU / VRAM</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {hardware.gpu_name
                ? `${hardware.gpu_name} (${hardware.vram_mb} MB)`
                : hardware.mps_available
                  ? `Apple GPU (${hardware.vram_mb} MB)`
                  : 'CPU only'}
            </span>
            <span>SIMD</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {Object.entries(hardware.simd)
                .filter(([, on]) => on)
                .map(([flag]) => flag.toUpperCase())
                .join(' ') || 'none detected'}
            </span>
            <span>STT / TTS placement</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {hardware.stt_model} ({hardware.stt_device}) / {hardware.tts_device}
            </span>
            <span>Recommended engines</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {hardware.recommended_tts_engines.join(', ') || '–'}
            </span>
            <span>Clone recommendation</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {hardware.recommended_clone_tts ?? 'none (preset/fallback)'}
            </span>
          </div>
        ) : (
          <p className="text-[var(--vp-muted)]">Loading hardware profile…</p>
        )}
        <p className="text-[11px] text-[var(--vp-muted)]">
          Optional weights are never downloaded automatically. Installation is user-triggered,
          SHA-256 verified, and cancellable. Python extras are installed separately with pip.
        </p>
      </section>

      {hardware && hardware.latency_estimates.length > 0 && (
        <section
          data-testid="latency-estimates"
          className="vp-elevated rounded-xl border p-3.5 space-y-3 text-xs"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 text-sm font-semibold">
              <Timer className="h-4 w-4 text-amber-400" />
              Latency estimate (experimental)
            </span>
            <span className="rounded bg-amber-500/15 px-2 py-0.5 font-mono text-[10px] text-amber-200">
              not real-time
            </span>
          </div>
          <p className="text-[11px] text-amber-200/90">{hardware.latency_disclaimer}</p>
          <div className="space-y-2.5">
            {hardware.latency_estimates.map((estimate) => (
              <div
                key={estimate.id}
                className="rounded-lg border border-[var(--vp-border)] bg-black/10 p-2.5 space-y-1.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-1.5">
                  <span className="font-semibold">{estimate.label}</span>
                  <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] text-[var(--vp-muted)]">
                    {latencyBasisLabel(estimate.basis)}
                  </span>
                </div>
                <p className="text-[11px] text-[var(--vp-muted)]">{estimate.engine_reference}</p>
                <div className="grid grid-cols-2 gap-y-1 gap-x-2 text-[11px] text-[var(--vp-muted)]">
                  <span>Voice turn · first audio</span>
                  <span className="text-right font-mono text-[var(--vp-text)]">
                    {formatLatencyRange(estimate.voice_turn_first_audio_ms)}
                  </span>
                  <span>Voice turn · reply finished</span>
                  <span className="text-right font-mono text-[var(--vp-text)]">
                    {formatLatencyRange(estimate.voice_turn_complete_ms)}
                  </span>
                  <span>Typed message · first audio</span>
                  <span className="text-right font-mono text-[var(--vp-text)]">
                    {formatLatencyRange(estimate.text_turn_first_audio_ms)}
                  </span>
                  <span>Typed message · reply finished</span>
                  <span className="text-right font-mono text-[var(--vp-text)]">
                    {formatLatencyRange(estimate.text_turn_complete_ms)}
                  </span>
                  <span>Cold model load add-on</span>
                  <span className="text-right font-mono text-[var(--vp-text)]">
                    {formatLatencyRange(estimate.cold_start_add_ms)}
                  </span>
                </div>
                <p className="text-[10px] text-[var(--vp-muted)]">{estimate.reply_assumption}</p>
                <p className="text-[10px] text-[var(--vp-muted)]">{estimate.source_note}</p>
              </div>
            ))}
          </div>
        </section>
      )}

      {isLoading && <p className="text-xs text-[var(--vp-muted)]">Loading engine catalog…</p>}

      <div className="space-y-2.5">
        {engines.map((engine) => {
          const badge = statusBadge(engine.status);
          const totalMb = engine.weights.reduce((sum, w) => sum + w.size_mb, 0);
          const isGated = gated(engine);
          const activeJobId = jobIds[engine.id];
          const canInstall =
            engine.kind === 'local' &&
            engine.compatible_with_hardware &&
            !engine.ready &&
            !engine.restricted_ack_required &&
            !isGated &&
            engine.install_supported;
          const canAcknowledge = engine.status === 'restricted_ack_required';
          return (
            <div key={engine.id} className="vp-elevated rounded-xl border p-3.5 space-y-2 text-xs">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-sm font-semibold">{engine.display_name}</span>
                    <span className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${badge.className}`}>
                      {badge.label}
                    </span>
                    <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] text-[var(--vp-muted)]">
                      {engine.supports_cloning ? 'Clone + Preset' : 'Preset only'}
                    </span>
                    <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] text-[var(--vp-muted)]">
                      {engine.kind === 'remote' ? 'Remote' : 'Local'}
                    </span>
                    {engine.requires_network && (
                      <span className="inline-flex items-center gap-1 rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-300">
                        <Network className="h-2.5 w-2.5" /> Network
                      </span>
                    )}
                    {engine.restricted && (
                      <span className="inline-flex items-center gap-1 rounded bg-rose-500/15 px-1.5 py-0.5 text-[10px] text-rose-300">
                        <ShieldAlert className="h-2.5 w-2.5" /> Restricted license
                      </span>
                    )}
                  </div>
                  <p className="mt-1 text-[11px] text-[var(--vp-muted)]">{engine.notes}</p>
                </div>
                {canInstall && (
                  <button
                    type="button"
                    onClick={() => {
                      setRestrictedAccepted(false);
                      setConsentEngine(engine);
                    }}
                    className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-sky-400 px-2.5 py-1.5 text-[11px] font-semibold text-zinc-950 hover:bg-sky-300 cursor-pointer"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Install weights
                  </button>
                )}
                {canAcknowledge && (
                  <button
                    type="button"
                    onClick={() => {
                      setAckAccepted(false);
                      setAckEngine(engine);
                    }}
                    className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-rose-400 px-2.5 py-1.5 text-[11px] font-semibold text-zinc-950 hover:bg-rose-300 cursor-pointer"
                  >
                    <ShieldAlert className="h-3.5 w-3.5" />
                    Acknowledge license
                  </button>
                )}
              </div>

              <div className="grid grid-cols-2 gap-y-1 text-[11px] text-[var(--vp-muted)]">
                <span>Languages</span>
                <span className="text-right text-[var(--vp-text)]">
                  {engine.languages.includes('*')
                    ? 'All supported'
                    : `${engine.languages.length} · ${engine.languages.slice(0, 8).join(', ')}${
                        engine.languages.length > 8 ? '…' : ''
                      }`}
                </span>
                <span>Minimum tier / VRAM</span>
                <span className="text-right font-mono text-[var(--vp-text)]">
                  {engine.min_tier}
                  {engine.min_vram_mb > 0 ? ` · ${engine.min_vram_mb} MB` : ''}
                </span>
                <span>License</span>
                <span className="text-right text-[var(--vp-text)]">{engine.license}</span>
                {engine.weights.length > 0 && (
                  <>
                    <span>Download size</span>
                    <span className="text-right font-mono text-[var(--vp-text)]">
                      {totalMb >= 1024 ? `${(totalMb / 1024).toFixed(2)} GB` : `${totalMb} MB`}
                    </span>
                  </>
                )}
              </div>

              {engine.missing_package && engine.python_extra && (
                <p className="inline-flex items-start gap-1.5 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2 py-1.5 text-[11px] text-amber-200">
                  <KeyRound className="mt-0.5 h-3 w-3 shrink-0" />
                  <span>
                    Python package missing. Install with{' '}
                    <code className="font-mono">pip install -e &quot;.[{engine.python_extra}]&quot;</code>
                  </span>
                </p>
              )}

              {isGated && (
                <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-2 text-[11px] text-amber-200">
                  <p className="inline-flex items-center gap-1.5 font-medium">
                    <AlertTriangle className="h-3.5 w-3.5" />
                    Manual install required (gated weights)
                  </p>
                  <p className="mt-1">
                    {engine.manual_install_reason ??
                      'Some weights require accepting upstream terms on Hugging Face and authenticating before download.'}
                  </p>
                </div>
              )}

              {engine.kind === 'local' && !engine.compatible_with_hardware && (
                <p className="text-[11px] text-rose-300">
                  Requires at least {engine.min_tier}
                  {engine.min_vram_mb > 0 ? ` and ${engine.min_vram_mb} MB VRAM` : ''} — this host is
                  not compatible.
                </p>
              )}

              {engine.kind === 'remote' && engine.remote_disabled && (
                <p className="text-[11px] text-[var(--vp-muted)]">
                  Disabled by default. Enable it in Settings → Speech &amp; Language with explicit
                  consent.
                </p>
              )}

              {engine.ready && (
                <p className="inline-flex items-center gap-1.5 text-[11px] text-emerald-300">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Ready for routing
                </p>
              )}

              {activeJobId && (
                <EngineJobProgress
                  key={activeJobId}
                  jobId={activeJobId}
                  onTerminal={handleJobTerminal}
                />
              )}
            </div>
          );
        })}
      </div>

      {ackEngine && (
        <div
          className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs"
          role="dialog"
          aria-modal="true"
          aria-label={`Acknowledge ${ackEngine.display_name} license`}
        >
          <div className="vp-surface w-full max-w-md rounded-2xl border p-5 shadow-2xl space-y-3 text-xs">
            <div className="flex items-start justify-between gap-2">
              <h3 className="inline-flex items-center gap-1.5 text-sm font-semibold">
                <ShieldAlert className="h-4 w-4 text-rose-400" />
                Acknowledge {ackEngine.display_name} license
              </h3>
              <button
                type="button"
                onClick={() => setAckEngine(null)}
                aria-label="Cancel license acknowledgment"
                className="rounded p-1 hover:bg-white/10 cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <p className="text-[var(--vp-muted)]">
              Weights are already present on this server. Enabling routing requires accepting
              the upstream license terms.
            </p>
            <div className="rounded-lg border border-[var(--vp-border)] bg-black/10 px-2.5 py-2">
              <p className="font-medium">License</p>
              <p className="mt-0.5 text-[var(--vp-muted)]">{ackEngine.license}</p>
            </div>
            <div className="space-y-2 rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-2 text-rose-200">
              <p className="inline-flex items-center gap-1.5 font-medium">
                <ShieldAlert className="h-3.5 w-3.5" />
                Restricted weights — non-commercial use only
              </p>
              <label className="flex items-start gap-2">
                <input
                  type="checkbox"
                  aria-label="Accept restricted license"
                  checked={ackAccepted}
                  onChange={(e) => setAckAccepted(e.target.checked)}
                  className="mt-0.5"
                />
                <span>
                  I have read the license above and accept the restricted terms for these weights.
                </span>
              </label>
            </div>
            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setAckEngine(null)}
                className="rounded-lg border border-[var(--vp-border)] px-3 py-1.5 hover:bg-white/10 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={acknowledging || !ackAccepted}
                onClick={() => void acknowledgeRestricted(ackEngine)}
                className="rounded-lg bg-sky-400 px-3 py-1.5 font-semibold text-zinc-950 hover:bg-sky-300 disabled:opacity-50 cursor-pointer"
              >
                {acknowledging ? 'Saving…' : 'Acknowledge license'}
              </button>
            </div>
          </div>
        </div>
      )}

      {consentEngine && (
        <div
          className="fixed inset-0 z-[60] flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs"
          role="dialog"
          aria-modal="true"
          aria-label={`Install ${consentEngine.display_name}`}
        >
          <div className="vp-surface w-full max-w-md rounded-2xl border p-5 shadow-2xl space-y-3 text-xs">
            <div className="flex items-start justify-between gap-2">
              <h3 className="inline-flex items-center gap-1.5 text-sm font-semibold">
                <HardDrive className="h-4 w-4 text-sky-400" />
                Install {consentEngine.display_name} weights
              </h3>
              <button
                type="button"
                onClick={() => setConsentEngine(null)}
                aria-label="Cancel install consent"
                className="rounded p-1 hover:bg-white/10 cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <p className="text-[var(--vp-muted)]">
              This downloads{' '}
              {(() => {
                const mb = consentEngine.weights.reduce((sum, w) => sum + w.size_mb, 0);
                return mb >= 1024 ? `${(mb / 1024).toFixed(2)} GB` : `${mb} MB`;
              })()}{' '}
              into the server data directory and verifies each file with SHA-256. No Python
              packages are installed.
            </p>
            <div className="rounded-lg border border-[var(--vp-border)] bg-black/10 px-2.5 py-2">
              <p className="font-medium">License</p>
              <p className="mt-0.5 text-[var(--vp-muted)]">{consentEngine.license}</p>
            </div>
            {consentEngine.restricted || consentEngine.requires_ack ? (
              <div className="space-y-2 rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-2 text-rose-200">
                <p className="inline-flex items-center gap-1.5 font-medium">
                  <ShieldAlert className="h-3.5 w-3.5" />
                  Restricted weights — non-commercial use only
                </p>
                <label className="flex items-start gap-2">
                  <input
                    type="checkbox"
                    aria-label="Accept restricted license"
                    checked={restrictedAccepted}
                    onChange={(e) => setRestrictedAccepted(e.target.checked)}
                    className="mt-0.5"
                  />
                  <span>
                    I have read the license above and accept the restricted terms for these weights.
                  </span>
                </label>
              </div>
            ) : (
              <p className="text-[11px] text-[var(--vp-muted)]">
                By installing you confirm you want to download these optional weights now.
              </p>
            )}
            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setConsentEngine(null)}
                className="rounded-lg border border-[var(--vp-border)] px-3 py-1.5 hover:bg-white/10 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={
                  starting ||
                  ((consentEngine.restricted || consentEngine.requires_ack) && !restrictedAccepted)
                }
                onClick={() => void startInstall(consentEngine, restrictedAccepted)}
                className="rounded-lg bg-sky-400 px-3 py-1.5 font-semibold text-zinc-950 hover:bg-sky-300 disabled:opacity-50 cursor-pointer"
              >
                {starting ? 'Starting…' : 'Start download'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
