import { Languages, Radio, ShieldAlert, Timer, Volume2 } from 'lucide-react';
import { useEffect, useState } from 'react';
import {
  useGetEnginesQuery,
  useGetSettingsQuery,
  useUpdateSettingsMutation,
} from '../../app/api';
import { extractApiError } from '../../app/apiError';
import { COMMON_LANGUAGES, isValidLanguageTag } from '../language/languages';

function parseVoiceMap(text: string): Record<string, string> {
  const map: Record<string, string> = {};
  for (const line of text.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    const idx = trimmed.indexOf('=');
    if (idx <= 0) continue;
    const key = trimmed.slice(0, idx).trim();
    const value = trimmed.slice(idx + 1).trim();
    if (key && value) map[key] = value;
  }
  return map;
}

function formatVoiceMap(map: Record<string, string>): string {
  return Object.entries(map)
    .map(([k, v]) => `${k}=${v}`)
    .join('\n');
}

export function SpeechSettingsTab() {
  const { data: settings, isLoading } = useGetSettingsQuery();
  const { data: enginesData } = useGetEnginesQuery();
  const [updateSettings, { isLoading: saving }] = useUpdateSettingsMutation();

  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);

  const [languageDirective, setLanguageDirective] = useState('auto');
  const [fallbackMode, setFallbackMode] = useState<'language_fallback' | 'strict'>(
    'language_fallback',
  );
  const [preferredEngine, setPreferredEngine] = useState('auto');
  const [omniSteps, setOmniSteps] = useState('0');

  const [sttEnabled, setSttEnabled] = useState(false);
  const [sttBaseUrl, setSttBaseUrl] = useState('');
  const [sttModel, setSttModel] = useState('whisper-1');
  const [sttTimeout, setSttTimeout] = useState('15');
  const [sttApiKey, setSttApiKey] = useState('');
  const [rescueEnabled, setRescueEnabled] = useState(false);
  const [rescueMinAudio, setRescueMinAudio] = useState('0.25');

  const [ttsEnabled, setTtsEnabled] = useState(false);
  const [ttsBaseUrl, setTtsBaseUrl] = useState('');
  const [ttsModel, setTtsModel] = useState('');
  const [ttsTimeout, setTtsTimeout] = useState('30');
  const [ttsApiKey, setTtsApiKey] = useState('');
  const [ttsVoiceMap, setTtsVoiceMap] = useState('');

  useEffect(() => {
    if (!settings) return;
    setLanguageDirective(settings.language_directive);
    setFallbackMode(settings.voice_fallback_mode);
    setPreferredEngine(settings.tts_preferred_engine);
    setOmniSteps(String(settings.omnivoice_num_step));
    setSttEnabled(settings.remote_stt.enabled);
    setSttBaseUrl(settings.remote_stt.base_url);
    setSttModel(settings.remote_stt.model);
    setSttTimeout(String(settings.remote_stt.timeout_s));
    setRescueEnabled(settings.stt_remote_rescue.enabled);
    setRescueMinAudio(String(settings.stt_remote_rescue.min_audio_seconds));
    setTtsEnabled(settings.remote_tts.enabled);
    setTtsBaseUrl(settings.remote_tts.base_url);
    setTtsModel(settings.remote_tts.model);
    setTtsTimeout(String(settings.remote_tts.timeout_s));
    setTtsVoiceMap(formatVoiceMap(settings.remote_tts.voice_map));
  }, [settings]);

  if (isLoading || !settings) {
    return <p className="text-xs text-[var(--vp-muted)]">Loading speech settings…</p>;
  }

  const run = async (fn: () => Promise<unknown>, successMessage: string) => {
    setError(null);
    setStatus(null);
    try {
      await fn();
      setStatus(successMessage);
    } catch (err) {
      setError(extractApiError(err, 'Could not save settings'));
    }
  };

  const saveRouting = () => {
    const directive = languageDirective.trim() || 'auto';
    if (directive !== 'auto' && !isValidLanguageTag(directive)) {
      setError('Language directive must be “auto” or a valid BCP-47 tag such as ml-IN.');
      return;
    }
    void run(
      () =>
        updateSettings({
          language_directive: directive,
          voice_fallback_mode: fallbackMode,
          tts_preferred_engine: preferredEngine || 'auto',
        }).unwrap(),
      'Language & routing settings saved.',
    );
  };

  const saveOmniSpeed = () => {
    const raw = omniSteps.trim();
    const steps = Number(raw);
    if (
      raw === '' ||
      !Number.isInteger(steps) ||
      (steps !== 0 && (steps < 4 || steps > 64))
    ) {
      setError(
        'OmniVoice steps must be 0 (bundle default) or an integer from 4 to 64.',
      );
      setStatus(null);
      return;
    }
    void run(
      () => updateSettings({ omnivoice_num_step: steps }).unwrap(),
      'OmniVoice speed setting saved.',
    );
  };

  const saveStt = () => {
    const body: Parameters<typeof updateSettings>[0] = {
      remote_stt: {
        enabled: sttEnabled,
        base_url: sttBaseUrl.trim(),
        model: sttModel.trim() || 'whisper-1',
        timeout_s: Number(sttTimeout) || 15,
      },
      stt_remote_rescue: {
        enabled: rescueEnabled,
        min_audio_seconds: Number(rescueMinAudio) || 0.25,
      },
    };
    if (sttApiKey) body.remote_stt = { ...body.remote_stt, api_key: sttApiKey };
    void run(async () => {
      await updateSettings(body).unwrap();
      setSttApiKey('');
    }, 'Remote STT & rescue settings saved.');
  };

  const saveTts = () => {
    const body: Parameters<typeof updateSettings>[0] = {
      remote_tts: {
        enabled: ttsEnabled,
        base_url: ttsBaseUrl.trim(),
        model: ttsModel.trim(),
        timeout_s: Number(ttsTimeout) || 30,
        voice_map: parseVoiceMap(ttsVoiceMap),
      },
    };
    if (ttsApiKey) body.remote_tts = { ...body.remote_tts, api_key: ttsApiKey };
    void run(async () => {
      await updateSettings(body).unwrap();
      setTtsApiKey('');
    }, 'Remote TTS settings saved.');
  };

  const ttsEngines = enginesData?.engines ?? [];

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

      <section className="vp-elevated rounded-xl border p-3.5 space-y-3">
        <h3 className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[var(--vp-muted)]">
          <Languages className="h-3.5 w-3.5 text-sky-400" />
          Language &amp; Voice Routing
        </h3>
        <div className="grid gap-2.5 sm:grid-cols-2">
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">Default language directive</span>
            <input
              type="text"
              list="speech-language-tags"
              aria-label="Default language directive"
              value={languageDirective}
              onChange={(e) => setLanguageDirective(e.target.value)}
              placeholder="auto or ml-IN"
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none focus:border-sky-400/60"
            />
            <datalist id="speech-language-tags">
              <option value="auto" />
              {COMMON_LANGUAGES.map((l) => (
                <option key={l.tag} value={l.tag}>
                  {l.label}
                </option>
              ))}
            </datalist>
          </label>
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">Voice fallback mode</span>
            <select
              aria-label="Voice fallback mode"
              value={fallbackMode}
              onChange={(e) =>
                setFallbackMode(e.target.value === 'strict' ? 'strict' : 'language_fallback')
              }
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none"
            >
              <option value="language_fallback">Language fallback — substitute matching preset</option>
              <option value="strict">Strict — never substitute voice</option>
            </select>
          </label>
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">Preferred TTS engine</span>
            <select
              aria-label="Preferred TTS engine"
              value={preferredEngine}
              onChange={(e) => setPreferredEngine(e.target.value)}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none"
            >
              <option value="auto">Auto (catalog priority)</option>
              {ttsEngines.map((engine) => (
                <option key={engine.id} value={engine.id}>
                  {engine.display_name} ({engine.kind})
                </option>
              ))}
            </select>
          </label>
        </div>
        <p className="text-[11px] text-[var(--vp-muted)]">
          Strict mode returns VOICE_FALLBACK_BLOCKED instead of speaking with a different voice.
        </p>
        <button
          type="button"
          onClick={saveRouting}
          disabled={saving}
          className="rounded-lg bg-sky-400 px-3 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-sky-300 disabled:opacity-50 cursor-pointer"
        >
          Save routing settings
        </button>
      </section>

      <section
        data-testid="omnivoice-speed-settings"
        className="vp-elevated rounded-xl border p-3.5 space-y-3"
      >
        <h3 className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[var(--vp-muted)]">
          <Timer className="h-3.5 w-3.5 text-amber-400" />
          OmniVoice Clone Speed (Optional)
        </h3>
        <div className="grid gap-2.5 sm:grid-cols-2 sm:items-end">
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">
              Denoising steps (0 = bundle default, 4–64 override)
            </span>
            <input
              type="number"
              min="0"
              max="64"
              step="1"
              aria-label="OmniVoice denoising steps"
              value={omniSteps}
              onChange={(e) => setOmniSteps(e.target.value)}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none focus:border-sky-400/60"
            />
          </label>
          <button
            type="button"
            onClick={saveOmniSpeed}
            disabled={saving}
            className="rounded-lg bg-sky-400 px-3 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-sky-300 disabled:opacity-50 cursor-pointer"
          >
            Save OmniVoice speed
          </button>
        </div>
        <div className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-2 text-[11px] text-amber-200">
          <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>
            Quality/speed tradeoff, not real-time synthesis. Default (0) leaves every
            imported voice bundle unchanged (the verification bundle uses 24 steps;
            fallback 16). Lower values cut warm synthesis time roughly in proportion,
            but may degrade voice similarity, prosody, or stability and have not been
            listener-validated. Overrides all OmniVoice voices until reset to 0.
          </span>
        </div>
        <p className="text-[11px] text-[var(--vp-muted)]">
          Warm direct-synthesis probe on the 4 GB GTX 1650 reference host, one
          55-character English sentence: ~10.2 s at 24 steps vs ~4.3 s at 12 steps
          (LLM, VAD, and playback excluded).{' '}
          <span>
            {settings.omnivoice_num_step === 0
              ? 'Current status: bundle default.'
              : `Current status: ${settings.omnivoice_num_step} steps override.`}
          </span>
        </p>
      </section>

      <section className="vp-elevated rounded-xl border p-3.5 space-y-2.5">
        <h3 className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[var(--vp-muted)]">
          <Volume2 className="h-3.5 w-3.5 text-sky-400" />
          Edge TTS (Optional Preset Provider)
        </h3>
        <label className="flex items-start gap-2 text-xs">
          <input
            type="checkbox"
            aria-label="Enable Edge TTS preset voices"
            checked={settings.edge_tts_enabled}
            disabled={saving}
            onChange={(e) =>
              void run(
                () => updateSettings({ edge_tts_enabled: e.target.checked }).unwrap(),
                e.target.checked ? 'Edge TTS enabled.' : 'Edge TTS disabled.',
              )
            }
            className="mt-0.5"
          />
          <span>
            <span className="font-medium">Enable Edge TTS preset voices</span>
            <span className="block text-[11px] text-[var(--vp-muted)]">
              Disabled by default. Preset voices only — cannot clone voices.
            </span>
          </span>
        </label>
        <div className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-2 text-[11px] text-amber-200">
          <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{settings.edge_tts_disclosure}</span>
        </div>
        <p className="text-[11px] text-[var(--vp-muted)]">
          Current status: {settings.edge_tts_enabled ? 'Enabled — Edge voices listed as presets' : 'Disabled'}
        </p>
      </section>

      <section className="vp-elevated rounded-xl border p-3.5 space-y-3">
        <h3 className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[var(--vp-muted)]">
          <Radio className="h-3.5 w-3.5 text-sky-400" />
          Remote STT &amp; Rescue
        </h3>
        <div className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-2 text-[11px] text-amber-200">
          <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{settings.remote_stt_disclosure}</span>
        </div>
        <div className="grid gap-2.5 sm:grid-cols-2">
          <label className="flex items-center gap-2 text-xs">
            <input
              type="checkbox"
              checked={sttEnabled}
              onChange={(e) => setSttEnabled(e.target.checked)}
            />
            <span>Enable remote STT endpoint</span>
          </label>
          <label className="flex items-center gap-2 text-xs">
            <input
              type="checkbox"
              checked={rescueEnabled}
              onChange={(e) => setRescueEnabled(e.target.checked)}
            />
            <span>Enable rescue on uncertain / empty / unavailable local STT</span>
          </label>
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">Endpoint base URL</span>
            <input
              type="url"
              aria-label="Remote STT base URL"
              value={sttBaseUrl}
              onChange={(e) => setSttBaseUrl(e.target.value)}
              placeholder="https://speech.example/v1"
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none focus:border-sky-400/60"
            />
          </label>
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">Model</span>
            <input
              type="text"
              aria-label="Remote STT model"
              value={sttModel}
              onChange={(e) => setSttModel(e.target.value)}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none"
            />
          </label>
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">Timeout (s)</span>
            <input
              type="number"
              min="1"
              max="120"
              aria-label="Remote STT timeout"
              value={sttTimeout}
              onChange={(e) => setSttTimeout(e.target.value)}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none"
            />
          </label>
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">Minimum audio (s) before rescue</span>
            <input
              type="number"
              min="0"
              max="10"
              step="0.05"
              aria-label="Rescue minimum audio seconds"
              value={rescueMinAudio}
              onChange={(e) => setRescueMinAudio(e.target.value)}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none"
            />
          </label>
          <label className="text-xs sm:col-span-2">
            <span className="text-[var(--vp-muted)]">API key (write-only)</span>
            <input
              type="password"
              autoComplete="off"
              aria-label="Remote STT API key"
              value={sttApiKey}
              onChange={(e) => setSttApiKey(e.target.value)}
              placeholder={settings.has_remote_stt_key ? '•••• stored — leave blank to keep' : 'Optional'}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none focus:border-sky-400/60"
            />
          </label>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={saveStt}
            disabled={saving}
            className="rounded-lg bg-sky-400 px-3 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-sky-300 disabled:opacity-50 cursor-pointer"
          >
            Save STT settings
          </button>
          {settings.has_remote_stt_key && (
            <button
              type="button"
              onClick={() =>
                void run(
                  () => updateSettings({ remote_stt: { api_key: '' } }).unwrap(),
                  'Stored remote STT key cleared.',
                )
              }
              disabled={saving}
              className="rounded-lg border border-[var(--vp-border)] px-3 py-1.5 text-xs hover:bg-white/10 cursor-pointer"
            >
              Clear stored key
            </button>
          )}
        </div>
      </section>

      <section className="vp-elevated rounded-xl border p-3.5 space-y-3">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--vp-muted)]">
          Remote TTS (Optional Preset Provider)
        </h3>
        <div className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-2 text-[11px] text-amber-200">
          <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{settings.remote_tts_disclosure}</span>
        </div>
        <div className="grid gap-2.5 sm:grid-cols-2">
          <label className="flex items-center gap-2 text-xs sm:col-span-2">
            <input
              type="checkbox"
              checked={ttsEnabled}
              onChange={(e) => setTtsEnabled(e.target.checked)}
            />
            <span>Enable remote TTS endpoint (preset/fallback only, never cloning)</span>
          </label>
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">Endpoint base URL</span>
            <input
              type="url"
              aria-label="Remote TTS base URL"
              value={ttsBaseUrl}
              onChange={(e) => setTtsBaseUrl(e.target.value)}
              placeholder="https://speech.example/v1"
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none focus:border-sky-400/60"
            />
          </label>
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">Model</span>
            <input
              type="text"
              aria-label="Remote TTS model"
              value={ttsModel}
              onChange={(e) => setTtsModel(e.target.value)}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none"
            />
          </label>
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">Timeout (s)</span>
            <input
              type="number"
              min="1"
              max="120"
              aria-label="Remote TTS timeout"
              value={ttsTimeout}
              onChange={(e) => setTtsTimeout(e.target.value)}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none"
            />
          </label>
          <label className="text-xs">
            <span className="text-[var(--vp-muted)]">API key (write-only)</span>
            <input
              type="password"
              autoComplete="off"
              aria-label="Remote TTS API key"
              value={ttsApiKey}
              onChange={(e) => setTtsApiKey(e.target.value)}
              placeholder={settings.has_remote_tts_key ? '•••• stored — leave blank to keep' : 'Optional'}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none focus:border-sky-400/60"
            />
          </label>
          <label className="text-xs sm:col-span-2">
            <span className="text-[var(--vp-muted)]">Voice map — one per line, language=voice</span>
            <textarea
              aria-label="Remote TTS voice map"
              rows={3}
              value={ttsVoiceMap}
              onChange={(e) => setTtsVoiceMap(e.target.value)}
              placeholder={'default=alloy\nml-IN=voice-ml\nen-US=voice-en'}
              className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 font-mono text-xs outline-none focus:border-sky-400/60"
            />
          </label>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={saveTts}
            disabled={saving}
            className="rounded-lg bg-sky-400 px-3 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-sky-300 disabled:opacity-50 cursor-pointer"
          >
            Save TTS settings
          </button>
          {settings.has_remote_tts_key && (
            <button
              type="button"
              onClick={() =>
                void run(
                  () => updateSettings({ remote_tts: { api_key: '' } }).unwrap(),
                  'Stored remote TTS key cleared.',
                )
              }
              disabled={saving}
              className="rounded-lg border border-[var(--vp-border)] px-3 py-1.5 text-xs hover:bg-white/10 cursor-pointer"
            >
              Clear stored key
            </button>
          )}
        </div>
      </section>
    </div>
  );
}
