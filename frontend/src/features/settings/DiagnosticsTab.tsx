import { Activity, Cpu, PiggyBank } from 'lucide-react';
import type {
  HardwareProfile,
  RuntimeInfo,
  SessionStats,
  TurnMetrics,
} from '../../types/voxpilot';

interface Props {
  hardware?: HardwareProfile;
  runtimeInfo?: RuntimeInfo;
  lastMetrics: TurnMetrics | null;
  sessionStats?: SessionStats;
}

const CLOUD_BASELINE_USD_PER_MIN = 0.066; // $0.006/min STT + $0.06/min TTS metered API baseline

interface StageBar {
  label: string;
  ms: number;
  colorClass: string;
}

function buildWaterfall(metrics: TurnMetrics): { stages: StageBar[]; maxMs: number } {
  const sttMs = Math.max(0, metrics.ms.stt_ms ?? 0);
  const searchMs = Math.max(0, metrics.ms.search_ms ?? 0);
  const llmRaw = Math.max(0, metrics.ms.llm_first_token ?? 0);
  const llmMs = Math.max(0, llmRaw - sttMs - searchMs);
  const ttsRaw = Math.max(0, metrics.ms.tts_first_audio ?? 0);
  const ttsMs = ttsRaw > llmRaw ? ttsRaw - llmRaw : 0;

  const stages: StageBar[] = [
    { label: 'STT', ms: sttMs, colorClass: 'bg-violet-400' },
    { label: 'Search', ms: searchMs, colorClass: 'bg-amber-400' },
    { label: 'LLM TTFT', ms: llmMs, colorClass: 'bg-sky-400' },
    { label: 'TTS TTFA', ms: ttsMs, colorClass: 'bg-emerald-400' },
  ].filter((stage) => stage.ms > 0);

  const total = stages.reduce((sum, s) => sum + s.ms, 0);
  return { stages, maxMs: Math.max(total, metrics.ms.turn_total ?? 0, 1) };
}

export function DiagnosticsTab({ hardware, runtimeInfo, lastMetrics, sessionStats }: Props) {
  const route = lastMetrics?.voice_route ?? null;
  const pricingKnown =
    lastMetrics?.pricing_known ?? lastMetrics?.usage.pricing_known ?? false;
  const llmCost = lastMetrics?.usage.llm_cost_usd;
  const waterfall = lastMetrics ? buildWaterfall(lastMetrics) : null;
  const speechMin = (sessionStats?.totalSpeechAudioSeconds ?? 0) / 60;
  const estSavedUsd = speechMin * CLOUD_BASELINE_USD_PER_MIN;

  return (
    <div className="space-y-4">
      {hardware && (
        <section className="vp-elevated rounded-xl border p-3.5 space-y-2 text-xs">
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-1.5 font-semibold">
              <Cpu className="h-3.5 w-3.5 text-sky-400" />
              Host Hardware
            </span>
            <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-[10px] font-medium text-emerald-400">
              Local speech $0.00/min
            </span>
          </div>
          <div className="grid grid-cols-2 gap-y-1 text-[var(--vp-muted)]">
            <span>Tier</span>
            <span className="text-right font-mono text-[var(--vp-text)]" data-testid="diag-tier">
              {hardware.tier_label} ({hardware.tier})
            </span>
            <span>CPU / RAM</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {hardware.cpu_cores} cores / {Math.round(hardware.ram_mb / 1024)} GB
            </span>
            <span>GPU / VRAM</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {hardware.gpu_name ? `${hardware.gpu_name} (${hardware.vram_mb} MB)` : 'CPU only'}
            </span>
            <span>SIMD</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {Object.entries(hardware.simd)
                .filter(([, on]) => on)
                .map(([flag]) => flag.toUpperCase())
                .join(' ') || 'none'}
            </span>
            <span>STT placement</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {hardware.stt_model} ({hardware.stt_device})
            </span>
            <span>TTS placement</span>
            <span className="text-right font-mono text-[var(--vp-text)]">{hardware.tts_device}</span>
            <span>Recommended clone TTS</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {hardware.recommended_clone_tts ?? 'none (preset/fallback)'}
            </span>
            <span>Recommended engines</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {hardware.recommended_tts_engines.join(', ') || '–'}
            </span>
          </div>
        </section>
      )}

      <section
        data-testid="speech-savings-card"
        className="vp-elevated rounded-xl border p-3.5 space-y-2 text-xs"
      >
        <div className="flex items-center justify-between gap-2">
          <span className="inline-flex items-center gap-1.5 font-semibold">
            <PiggyBank className="h-3.5 w-3.5 text-emerald-400" />
            Session Cost &amp; Speech Savings
          </span>
          <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-[10px] font-medium text-emerald-400">
            {sessionStats?.turnCount ?? 0} {(sessionStats?.turnCount ?? 0) === 1 ? 'turn' : 'turns'}
          </span>
        </div>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          <div className="rounded-lg border border-[var(--vp-border)] bg-black/15 p-2">
            <p className="text-[10px] text-[var(--vp-muted)]">LLM tokens</p>
            <p className="mt-0.5 font-mono text-sm font-semibold">
              {(sessionStats?.totalPromptTokens ?? 0) + (sessionStats?.totalCompletionTokens ?? 0)}
            </p>
          </div>
          <div className="rounded-lg border border-[var(--vp-border)] bg-black/15 p-2">
            <p className="text-[10px] text-[var(--vp-muted)]">Known LLM cost</p>
            <p className="mt-0.5 font-mono text-sm font-semibold">
              ${(sessionStats?.totalLlmCostUsd ?? 0).toFixed(4)}
            </p>
          </div>
          <div className="rounded-lg border border-[var(--vp-border)] bg-black/15 p-2">
            <p className="text-[10px] text-[var(--vp-muted)]">Speech audio</p>
            <p className="mt-0.5 font-mono text-sm font-semibold">
              {(sessionStats?.totalSpeechAudioSeconds ?? 0).toFixed(1)}s
            </p>
          </div>
          <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-2">
            <p className="text-[10px] text-emerald-300">Est. API saved</p>
            <p className="mt-0.5 font-mono text-sm font-semibold text-emerald-300">
              ${estSavedUsd.toFixed(4)}
            </p>
          </div>
        </div>
        <p className="text-[10px] text-[var(--vp-muted)]">
          Estimate assumes $0.006/min metered STT + $0.06/min metered TTS vs local $0.00/min speech.
        </p>
      </section>

      {runtimeInfo && (
        <section className="vp-elevated rounded-xl border p-3.5 space-y-2 text-xs">
          <p className="font-semibold">Runtime Configuration</p>
          <div className="grid grid-cols-2 gap-y-1 text-[var(--vp-muted)]">
            <span>Configured LLM</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {runtimeInfo.llm_provider} · {runtimeInfo.llm_model}
            </span>
            <span>Web search</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {runtimeInfo.search_backend}
            </span>
            <span>Language directive</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {runtimeInfo.language_directive}
            </span>
            <span>Fallback mode</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {runtimeInfo.voice_fallback_mode}
            </span>
            <span>Edge TTS</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {runtimeInfo.edge_tts_enabled ? 'enabled (preset only)' : 'disabled'}
            </span>
            <span>Remote STT rescue</span>
            <span className="text-right font-mono text-[var(--vp-text)]">
              {runtimeInfo.stt_remote_rescue_enabled ? 'enabled' : 'disabled'}
            </span>
          </div>
        </section>
      )}

      <section className="vp-elevated rounded-xl border p-3.5 space-y-2.5 text-xs">
        <p className="inline-flex items-center gap-1.5 font-semibold">
          <Activity className="h-3.5 w-3.5 text-sky-400" />
          Last Turn Telemetry
        </p>
        {!lastMetrics ? (
          <p className="text-[var(--vp-muted)]">No turns yet this session.</p>
        ) : (
          <div className="space-y-2.5">
            {waterfall && waterfall.stages.length > 0 && (
              <div className="space-y-1.5" data-testid="latency-waterfall">
                <div className="flex h-3 w-full overflow-hidden rounded-full bg-white/10">
                  {waterfall.stages.map((stage) => (
                    <div
                      key={stage.label}
                      style={{ width: `${Math.max(4, (stage.ms / waterfall.maxMs) * 100)}%` }}
                      className={stage.colorClass}
                      title={`${stage.label}: ${stage.ms} ms`}
                    />
                  ))}
                </div>
                <div className="flex flex-wrap gap-3 text-[11px] font-mono text-[var(--vp-muted)]">
                  {waterfall.stages.map((stage) => (
                    <span key={stage.label} className="inline-flex items-center gap-1.5">
                      <span className={`h-2 w-2 rounded-full ${stage.colorClass}`} />
                      <span>
                        {stage.label}: {stage.ms}ms
                      </span>
                    </span>
                  ))}
                </div>
              </div>
            )}

            <div className="space-y-1 font-mono text-[11px] text-[var(--vp-muted)]">
              <p>
                LLM 1st token: {lastMetrics.ms.llm_first_token ?? '–'}ms · TTS 1st audio:{' '}
                {lastMetrics.ms.tts_first_audio ?? '–'}ms · total:{' '}
                {lastMetrics.ms.turn_total ?? '–'}ms
              </p>
              <p>
                Resolved model: {lastMetrics.llm_provider_id ?? 'default'} /{' '}
                {lastMetrics.llm_model ?? lastMetrics.model ?? '–'}
                {lastMetrics.ephemeral_frame_source
                  ? ` · live frame: ${lastMetrics.ephemeral_frame_source}`
                  : ''}
              </p>
              <p>
                Tokens: {lastMetrics.usage.prompt_tokens ?? 0} in /{' '}
                {lastMetrics.usage.completion_tokens ?? 0} out · Cost:{' '}
                {pricingKnown && llmCost != null ? `$${llmCost.toFixed(4)}` : 'cost unknown'}
              </p>
              <p>
                Language: {lastMetrics.language ?? '–'} ({lastMetrics.language_source ?? '–'})
              </p>
              <p>
                STT: {lastMetrics.stt_engine ?? '–'} · remote rescue:{' '}
                {lastMetrics.stt_remote_rescue ? 'yes' : 'no'}
              </p>
              <p>
                TTS: {lastMetrics.tts_engine ?? '–'} · mode: {lastMetrics.voice_mode ?? '–'}
                {lastMetrics.voice_fallback_reason
                  ? ` · fallback: ${lastMetrics.voice_fallback_reason}`
                  : ''}
                {lastMetrics.tts_uses_network ? ' · network' : ''}
              </p>
              {route && (
                <p>
                  Route: {route.requested_voice_id} → {route.resolved_voice_id} ({route.engine_id})
                </p>
              )}
            </div>
          </div>
        )}
      </section>

      {sessionStats && sessionStats.recentTurns.length > 0 && (
        <section className="vp-elevated rounded-xl border p-3.5 space-y-2 text-xs">
          <p className="font-semibold">Recent Turns</p>
          <div className="overflow-x-auto">
            <table className="w-full text-left font-mono text-[11px]">
              <thead className="border-b border-[var(--vp-border)] text-[var(--vp-muted)]">
                <tr>
                  <th className="py-1 pr-2">Model</th>
                  <th className="py-1 pr-2">Lang</th>
                  <th className="py-1 pr-2">Frame</th>
                  <th className="py-1 pr-2">TTFT</th>
                  <th className="py-1">TTFA</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--vp-border)]">
                {sessionStats.recentTurns.map((turn, idx) => (
                  <tr key={`${turn.turn_id}-${idx}`}>
                    <td className="py-1 pr-2 truncate max-w-[9rem]">
                      {turn.llm_model ?? turn.model ?? '–'}
                    </td>
                    <td className="py-1 pr-2">{turn.language ?? '–'}</td>
                    <td className="py-1 pr-2">{turn.ephemeral_frame_source ?? '–'}</td>
                    <td className="py-1 pr-2">{turn.ms.llm_first_token ?? '–'}ms</td>
                    <td className="py-1">{turn.ms.tts_first_audio ?? '–'}ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
