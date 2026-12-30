import {
  Check,
  Download,
  Loader2,
  Play,
  ShieldAlert,
  Square,
  Trash2,
  Upload,
  Volume2,
  X,
} from 'lucide-react';
import { useEffect, useMemo, useRef, useState, type ChangeEvent, type DragEvent } from 'react';
import {
  useDeleteVoiceMutation,
  useImportVoxPersonaMutation,
  useSynthesizeSpeechMutation,
} from '../../app/api';
import { extractApiError } from '../../app/apiError';
import { COMMON_LANGUAGES, languageLabel } from '../language/languages';
import type { VoiceProfile } from '../../types/voxpilot';

interface Props {
  open: boolean;
  voices: VoiceProfile[];
  selectedVoiceId: string;
  accessToken: string;
  language?: string;
  onClose: () => void;
  onSelectVoice: (voiceId: string) => void;
}

interface PreviewNotice {
  mode: string;
  engine: string;
  reason: string;
  language: string;
}

interface StudioResult {
  url: string;
  requestedVoiceId: string;
  resolvedVoiceId: string;
  engine: string;
  mode: 'clone' | 'preset' | 'fallback';
  language: string;
  fallbackReason: string;
  usesNetwork: boolean;
  audioSeconds: number;
}

const MAX_STUDIO_CHARS = 4000;

function isEdgeVoice(voice: VoiceProfile): boolean {
  return voice.source === 'preset' && (voice.engine_id === 'edge-tts' || voice.id.startsWith('edge:'));
}

function isRemoteVoice(voice: VoiceProfile): boolean {
  return voice.source === 'preset' && voice.engine_id === 'openai-compatible-tts';
}

export function VoiceLibraryModal({
  open,
  voices,
  selectedVoiceId,
  accessToken,
  language,
  onClose,
  onSelectVoice,
}: Props) {
  const [dragActive, setDragActive] = useState(false);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [previewingId, setPreviewingId] = useState<string | null>(null);
  const [previewNotice, setPreviewNotice] = useState<PreviewNotice | null>(null);
  const [edgeLocale, setEdgeLocale] = useState('all');
  const [studioText, setStudioText] = useState('');
  const [studioRate, setStudioRate] = useState(1);
  const [studioLanguage, setStudioLanguage] = useState(
    language && language !== 'auto' ? language : '',
  );
  const [studioError, setStudioError] = useState<string | null>(null);
  const [studioResult, setStudioResult] = useState<StudioResult | null>(null);
  const [studioPlaying, setStudioPlaying] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const previewUrlRef = useRef<string | null>(null);
  const studioAudioRef = useRef<HTMLAudioElement | null>(null);
  const studioUrlRef = useRef<string | null>(null);

  const revokePreviewUrl = () => {
    if (previewUrlRef.current) {
      URL.revokeObjectURL(previewUrlRef.current);
      previewUrlRef.current = null;
    }
  };

  const revokeStudioUrl = () => {
    if (studioUrlRef.current) {
      URL.revokeObjectURL(studioUrlRef.current);
      studioUrlRef.current = null;
    }
  };

  const [importVoice, { isLoading: importing }] = useImportVoxPersonaMutation();
  const [deleteVoice] = useDeleteVoiceMutation();
  const [synthesizeSpeech, { isLoading: synthesizing }] = useSynthesizeSpeechMutation();

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    const previewAudio = audioRef.current;
    const studioAudio = studioAudioRef.current;
    return () => {
      window.removeEventListener('keydown', onKey);
      previewAudio?.pause();
      studioAudio?.pause();
      revokePreviewUrl();
      revokeStudioUrl();
    };
  }, [open, onClose]);

  useEffect(() => {
    studioAudioRef.current?.pause();
    revokeStudioUrl();
    setStudioResult(null);
    setStudioPlaying(false);
    setStudioError(null);
  }, [selectedVoiceId]);

  const edgeVoices = useMemo(() => voices.filter(isEdgeVoice), [voices]);
  const edgeLocales = useMemo(
    () => Array.from(new Set(edgeVoices.map((v) => v.language))).sort(),
    [edgeVoices],
  );
  const visibleEdgeVoices =
    edgeLocale === 'all' ? edgeVoices : edgeVoices.filter((v) => v.language === edgeLocale);

  if (!open) return null;

  const clonedVoices = voices.filter((v) => v.source === 'voxpersona');
  const remoteVoices = voices.filter(isRemoteVoice);
  const presetVoices = voices.filter(
    (v) => v.source === 'preset' && !isEdgeVoice(v) && !isRemoteVoice(v),
  );
  const selectedVoice = voices.find((v) => v.id === selectedVoiceId) ?? null;
  const studioTargetLanguage = studioLanguage || selectedVoice?.language || undefined;

  const handleSynthesize = async () => {
    const text = studioText.trim();
    if (!text) {
      setStudioError('Enter text to synthesize.');
      return;
    }
    if (text.length > MAX_STUDIO_CHARS) {
      setStudioError(`Text is limited to ${MAX_STUDIO_CHARS} characters per request.`);
      return;
    }
    setStudioError(null);
    studioAudioRef.current?.pause();
    setStudioPlaying(false);
    try {
      const result = await synthesizeSpeech({
        text,
        voice_id: selectedVoiceId,
        ...(studioTargetLanguage ? { language: studioTargetLanguage } : {}),
        rate: Number(studioRate.toFixed(2)),
      }).unwrap();
      revokeStudioUrl();
      const url = URL.createObjectURL(result.blob);
      studioUrlRef.current = url;
      setStudioResult({
        url,
        requestedVoiceId: result.requestedVoiceId || selectedVoiceId,
        resolvedVoiceId: result.resolvedVoiceId || selectedVoiceId,
        engine: result.engine,
        mode: result.mode,
        language: result.language,
        fallbackReason: result.fallbackReason,
        usesNetwork: result.usesNetwork,
        audioSeconds: result.audioSeconds,
      });
    } catch (err) {
      setStudioError(extractApiError(err, 'Speech synthesis failed'));
    }
  };

  const toggleStudioPlayback = async () => {
    const audio = studioAudioRef.current;
    if (!audio || !studioResult) return;
    if (studioPlaying) {
      audio.pause();
      setStudioPlaying(false);
      return;
    }
    try {
      audio.currentTime = 0;
      await audio.play();
      setStudioPlaying(true);
    } catch {
      setStudioPlaying(false);
      setStudioError('Playback was blocked by the browser. Download the WAV or press Play again.');
    }
  };

  const handleFile = async (file: File | undefined) => {
    if (!file) return;
    setStatusError(null);
    if (!file.name.endsWith('.voxpersona') && !file.name.endsWith('.json')) {
      setStatusError('Select a .voxpersona or .json voice profile exported from VoxForge.');
      return;
    }
    try {
      const imported = await importVoice(file).unwrap();
      onSelectVoice(imported.id);
    } catch (err: unknown) {
      setStatusError(extractApiError(err, 'Import failed'));
    }
  };

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragActive(false);
    void handleFile(e.dataTransfer.files[0]);
  };

  const onFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    void handleFile(e.target.files?.[0]);
    e.target.value = '';
  };

  const handlePreview = async (voice: VoiceProfile) => {
    if (previewingId === voice.id) {
      audioRef.current?.pause();
      revokePreviewUrl();
      setPreviewingId(null);
      return;
    }
    setStatusError(null);
    setPreviewNotice(null);
    setPreviewingId(voice.id);
    try {
      const headers: Record<string, string> = {};
      if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
      const base = import.meta.env.VITE_API_URL || '';
      const targetLanguage = language && language !== 'auto' ? language : voice.language;
      const params = new URLSearchParams();
      if (targetLanguage) params.set('language', targetLanguage);
      const resp = await fetch(
        `${base}/api/voices/${encodeURIComponent(voice.id)}/preview?${params.toString()}`,
        { headers },
      );
      if (!resp.ok) {
        const body = (await resp.json().catch(() => ({}))) as {
          detail?: { message?: string } | string;
          error?: string;
        };
        const message =
          typeof body.detail === 'string'
            ? body.detail
            : body.detail?.message || body.error || `Preview unavailable (HTTP ${resp.status})`;
        throw new Error(message);
      }
      const mode = resp.headers.get('X-VoxPilot-Voice-Mode') ?? '';
      const engine = resp.headers.get('X-VoxPilot-Engine') ?? '';
      const reason = resp.headers.get('X-VoxPilot-Fallback-Reason') ?? '';
      const resolvedLanguage = resp.headers.get('X-VoxPilot-Language') ?? targetLanguage;
      if (mode === 'fallback') {
        setPreviewNotice({ mode, engine, reason, language: resolvedLanguage });
      }
      const blob = await resp.blob();
      revokePreviewUrl();
      const url = URL.createObjectURL(blob);
      previewUrlRef.current = url;
      const audio = new Audio(url);
      audioRef.current?.pause();
      audioRef.current = audio;
      audio.onended = () => {
        setPreviewingId(null);
        revokePreviewUrl();
      };
      await audio.play();
    } catch (err) {
      revokePreviewUrl();
      setPreviewingId(null);
      setStatusError(err instanceof Error ? err.message : 'Preview playback failed');
    }
  };

  const handleDelete = async (voice: VoiceProfile) => {
    setStatusError(null);
    try {
      await deleteVoice(voice.id).unwrap();
      if (selectedVoiceId === voice.id) {
        const fallback = presetVoices[0] ?? voices.find((v) => v.id !== voice.id);
        if (fallback) onSelectVoice(fallback.id);
      }
    } catch (err) {
      setStatusError(extractApiError(err, `Could not delete ${voice.name}`));
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-labelledby="voice-modal-title"
    >
      <div className="vp-surface flex max-h-[90dvh] w-full max-w-2xl flex-col rounded-2xl border shadow-2xl">
        <div className="flex shrink-0 items-center justify-between border-b border-[var(--vp-border)] px-5 py-4">
          <div>
            <h2 id="voice-modal-title" className="text-base font-semibold">
              Voice Library
            </h2>
            <p className="text-xs text-[var(--vp-muted)]">
              Import <code className="text-sky-400">.voxpersona</code> profiles from VoxForge —
              runs locally with zero runtime VoxForge link.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close voice library"
            className="rounded-lg p-1.5 hover:bg-white/10 cursor-pointer"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-6">
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragActive(true);
            }}
            onDragLeave={() => setDragActive(false)}
            onDrop={onDrop}
            className={`rounded-xl border border-dashed p-5 text-center transition-colors ${
              dragActive
                ? 'border-sky-400 bg-sky-500/10'
                : 'border-[var(--vp-border)] hover:border-sky-400/40'
            }`}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".voxpersona,.json,application/json"
              onChange={onFileChange}
              className="hidden"
            />
            <Upload className="mx-auto h-6 w-6 text-sky-400" />
            <p className="mt-2 text-sm font-medium">
              Drop a <code className="text-sky-400">.voxpersona</code> voice file here
            </p>
            <p className="mt-1 text-xs text-[var(--vp-muted)]">
              Clone any voice in VoxForge, export its bundle, and drop it to speak locally.
            </p>
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={importing}
              className="mt-3 inline-flex items-center gap-2 rounded-lg bg-sky-400 px-3.5 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-sky-300 disabled:opacity-50 cursor-pointer"
            >
              {importing && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              <span>{importing ? 'Importing…' : 'Choose .voxpersona file'}</span>
            </button>
          </div>

          {statusError && (
            <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-300">
              {statusError}
            </div>
          )}

          {previewNotice && (
            <div className="flex items-start justify-between gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-200">
              <span>
                Fallback audio played: {previewNotice.engine || 'preset'} for{' '}
                {previewNotice.language}
                {previewNotice.reason ? ` (${previewNotice.reason})` : ''}. Original cloned voice
                was not used.
              </span>
              <button
                type="button"
                onClick={() => setPreviewNotice(null)}
                aria-label="Dismiss preview notice"
                className="hover:opacity-70 cursor-pointer"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          <section
            aria-labelledby="tts-studio-title"
            className="vp-elevated space-y-3 rounded-xl border p-3.5"
          >
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <h3
                  id="tts-studio-title"
                  className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[var(--vp-muted)]"
                >
                  <Volume2 className="h-3.5 w-3.5 text-sky-400" />
                  Text to Speech Studio
                </h3>
                <p className="mt-1 text-[11px] text-[var(--vp-muted)]">
                  Narrate up to {MAX_STUDIO_CHARS} characters with the selected voice and export a
                  WAV file.
                </p>
              </div>
              <span className="rounded-lg border border-[var(--vp-border)] px-2 py-1 text-[11px]">
                Voice: {selectedVoice?.name ?? selectedVoiceId}
              </span>
            </div>

            <label className="block text-xs">
              <span className="text-[var(--vp-muted)]">Text to synthesize</span>
              <textarea
                aria-label="Text to synthesize"
                value={studioText}
                maxLength={MAX_STUDIO_CHARS}
                rows={4}
                onChange={(e) => setStudioText(e.target.value)}
                placeholder="Type or paste narration, a script line, or any message…"
                className="vp-surface mt-1 w-full resize-y rounded-lg border px-2.5 py-2 text-xs leading-relaxed outline-none focus:border-sky-400/60"
              />
            </label>

            <div className="grid gap-2.5 sm:grid-cols-3">
              <label className="text-xs">
                <span className="text-[var(--vp-muted)]">Synthesis language</span>
                <select
                  aria-label="Synthesis language"
                  value={studioLanguage}
                  onChange={(e) => setStudioLanguage(e.target.value)}
                  className="vp-surface mt-1 w-full rounded-lg border px-2 py-1.5 text-xs outline-none"
                >
                  <option value="">
                    Voice language{selectedVoice ? ` (${selectedVoice.language})` : ''}
                  </option>
                  {COMMON_LANGUAGES.map((option) => (
                    <option key={option.tag} value={option.tag}>
                      {languageLabel(option.tag)}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-xs">
                <span className="text-[var(--vp-muted)]">
                  Speech rate ({studioRate.toFixed(2)}x)
                </span>
                <input
                  type="range"
                  aria-label="Speech rate"
                  min={0.75}
                  max={1.5}
                  step={0.05}
                  value={studioRate}
                  onChange={(e) => setStudioRate(Number(e.target.value))}
                  className="mt-2 w-full accent-sky-400"
                />
              </label>
              <div className="flex items-end justify-between gap-2 sm:justify-end">
                <span className="text-[10px] text-[var(--vp-muted)]">
                  {studioText.length}/{MAX_STUDIO_CHARS}
                </span>
                <button
                  type="button"
                  onClick={() => void handleSynthesize()}
                  disabled={synthesizing || !studioText.trim()}
                  aria-label="Generate speech"
                  className="inline-flex items-center gap-2 rounded-lg bg-sky-400 px-3.5 py-2 text-xs font-semibold text-zinc-950 hover:bg-sky-300 disabled:opacity-50 cursor-pointer"
                >
                  {synthesizing ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Volume2 className="h-3.5 w-3.5" />
                  )}
                  <span>{synthesizing ? 'Synthesizing…' : 'Generate speech'}</span>
                </button>
              </div>
            </div>

            {synthesizing && studioResult?.mode === 'clone' && (
              <p className="text-[11px] text-[var(--vp-muted)]">
                Cloned speech is synthesized locally and can take tens of seconds on a 4 GB GPU.
              </p>
            )}

            {studioError && (
              <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
                {studioError}
              </div>
            )}

            {studioResult && (
              <div className="space-y-2 rounded-xl border border-[var(--vp-border)] bg-black/10 p-3">
                <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                  <span
                    className={`rounded px-1.5 py-0.5 font-medium ${
                      studioResult.mode === 'clone'
                        ? 'bg-emerald-500/15 text-emerald-300'
                        : studioResult.mode === 'fallback'
                          ? 'bg-amber-500/15 text-amber-300'
                          : 'bg-sky-500/15 text-sky-300'
                    }`}
                  >
                    {studioResult.mode === 'clone'
                      ? 'Cloned voice'
                      : studioResult.mode === 'fallback'
                        ? 'Fallback voice'
                        : 'Preset voice'}
                  </span>
                  <span className="rounded bg-white/10 px-1.5 py-0.5 text-[var(--vp-muted)]">
                    {studioResult.engine || 'engine'}
                  </span>
                  <span className="rounded bg-white/10 px-1.5 py-0.5 text-[var(--vp-muted)]">
                    {studioResult.language || 'language'}
                  </span>
                  {studioResult.audioSeconds > 0 && (
                    <span className="rounded bg-white/10 px-1.5 py-0.5 text-[var(--vp-muted)]">
                      {studioResult.audioSeconds.toFixed(1)}s
                    </span>
                  )}
                  <span
                    className={`rounded px-1.5 py-0.5 ${
                      studioResult.usesNetwork
                        ? 'bg-amber-500/15 text-amber-300'
                        : 'bg-white/10 text-[var(--vp-muted)]'
                    }`}
                  >
                    {studioResult.usesNetwork ? 'Sent to network provider' : 'On-device synthesis'}
                  </span>
                </div>

                {studioResult.mode === 'fallback' && (
                  <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-2 text-[11px] text-amber-200">
                    Requested cloned voice was not used; fallback voice{' '}
                    <span className="font-mono">{studioResult.resolvedVoiceId}</span> generated
                    this clip
                    {studioResult.fallbackReason ? ` (${studioResult.fallbackReason})` : ''}.
                  </div>
                )}

                <audio
                  ref={studioAudioRef}
                  src={studioResult.url}
                  onEnded={() => setStudioPlaying(false)}
                  className="hidden"
                />
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void toggleStudioPlayback()}
                    aria-label={studioPlaying ? 'Pause generated speech' : 'Play generated speech'}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--vp-border)] px-2.5 py-1.5 text-xs hover:bg-white/10 cursor-pointer"
                  >
                    {studioPlaying ? (
                      <Square className="h-3 w-3 fill-current" />
                    ) : (
                      <Play className="h-3 w-3" />
                    )}
                    <span>{studioPlaying ? 'Pause' : 'Play'}</span>
                  </button>
                  <a
                    href={studioResult.url}
                    download={`voxpilot-${studioResult.resolvedVoiceId || selectedVoiceId}.wav`}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-sky-400 px-2.5 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-sky-300"
                  >
                    <Download className="h-3 w-3" />
                    Download WAV
                  </a>
                </div>
              </div>
            )}
          </section>

          <section className="space-y-2.5">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--vp-muted)]">
              Cloned Voices ({clonedVoices.length})
            </h3>
            {clonedVoices.length === 0 ? (
              <p className="rounded-xl border border-[var(--vp-border)] px-4 py-3 text-xs text-[var(--vp-muted)]">
                No cloned profiles imported yet.
              </p>
            ) : (
              <div className="space-y-2">
                {clonedVoices.map((voice) => (
                  <VoiceRow
                    key={voice.id}
                    voice={voice}
                    cloned
                    selected={voice.id === selectedVoiceId}
                    previewing={previewingId === voice.id}
                    onSelect={() => onSelectVoice(voice.id)}
                    onPreview={() => void handlePreview(voice)}
                    onDelete={() => void handleDelete(voice)}
                  />
                ))}
              </div>
            )}
          </section>

          <section className="space-y-2.5">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--vp-muted)]">
              Built-in Local Presets ({presetVoices.length})
            </h3>
            <div className="space-y-2">
              {presetVoices.map((voice) => (
                <VoiceRow
                  key={voice.id}
                  voice={voice}
                  selected={voice.id === selectedVoiceId}
                  previewing={previewingId === voice.id}
                  onSelect={() => onSelectVoice(voice.id)}
                  onPreview={() => void handlePreview(voice)}
                />
              ))}
            </div>
          </section>

          {edgeVoices.length > 0 && (
            <section className="space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--vp-muted)]">
                  Edge Preset Voices ({visibleEdgeVoices.length}/{edgeVoices.length})
                </h3>
                <select
                  aria-label="Filter Edge voices by locale"
                  value={edgeLocale}
                  onChange={(e) => setEdgeLocale(e.target.value)}
                  className="vp-elevated rounded-lg border px-2 py-1 text-[11px] outline-none"
                >
                  <option value="all">All locales</option>
                  {edgeLocales.map((locale) => (
                    <option key={locale} value={locale}>
                      {locale}
                    </option>
                  ))}
                </select>
              </div>
              <p className="text-[11px] text-[var(--vp-muted)]">
                Preset-only network voices. They cannot clone voices and are never labeled as
                cloned.
              </p>
              <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
                {visibleEdgeVoices.map((voice) => (
                  <VoiceRow
                    key={voice.id}
                    voice={voice}
                    presetBadge="Edge preset"
                    selected={voice.id === selectedVoiceId}
                    previewing={previewingId === voice.id}
                    onSelect={() => onSelectVoice(voice.id)}
                    onPreview={() => void handlePreview(voice)}
                  />
                ))}
              </div>
            </section>
          )}

          {remoteVoices.length > 0 && (
            <section className="space-y-2.5">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--vp-muted)]">
                Remote Presets ({remoteVoices.length})
              </h3>
              <p className="text-[11px] text-[var(--vp-muted)]">
                Preset-only remote voices. They cannot clone voices; reply text leaves this host.
              </p>
              <div className="space-y-2">
                {remoteVoices.map((voice) => (
                  <VoiceRow
                    key={voice.id}
                    voice={voice}
                    presetBadge="Remote preset"
                    selected={voice.id === selectedVoiceId}
                    previewing={previewingId === voice.id}
                    onSelect={() => onSelectVoice(voice.id)}
                    onPreview={() => void handlePreview(voice)}
                  />
                ))}
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}

function VoiceRow({
  voice,
  cloned = false,
  presetBadge,
  selected,
  previewing,
  onSelect,
  onPreview,
  onDelete,
}: {
  voice: VoiceProfile;
  cloned?: boolean;
  presetBadge?: string;
  selected: boolean;
  previewing: boolean;
  onSelect: () => void;
  onPreview: () => void;
  onDelete?: () => void;
}) {
  return (
    <div
      className={`vp-elevated flex items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 transition-colors ${
        selected ? 'border-sky-400/60 bg-sky-500/10' : ''
      }`}
    >
      <button
        type="button"
        onClick={onSelect}
        className="flex min-w-0 flex-1 items-center gap-3 text-left cursor-pointer"
      >
        <div
          className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full ${
            selected ? 'bg-sky-400 text-zinc-950' : 'bg-white/5 text-[var(--vp-muted)]'
          }`}
        >
          {selected ? <Check className="h-4 w-4" /> : <Volume2 className="h-4 w-4" />}
        </div>
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="truncate text-sm font-medium">{voice.name}</span>
            <span className="rounded bg-white/10 px-1.5 py-0.5 text-[10px] text-[var(--vp-muted)]">
              {voice.language}
            </span>
            {cloned &&
              (voice.fallback_only ? (
                <span className="inline-flex items-center gap-1 rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-300">
                  <ShieldAlert className="h-2.5 w-2.5" />
                  Fallback only
                </span>
              ) : (
                <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300">
                  Clone ready
                </span>
              ))}
            {presetBadge && (
              <span className="rounded bg-sky-500/15 px-1.5 py-0.5 text-[10px] font-medium text-sky-300">
                {presetBadge}
              </span>
            )}
          </div>
          <p className="truncate text-xs text-[var(--vp-muted)]">
            {voice.description || voice.reference_transcript || voice.engine_id}
          </p>
        </div>
      </button>

      <div className="flex items-center gap-1.5 shrink-0">
        <button
          type="button"
          onClick={onPreview}
          aria-label={`Preview ${voice.name}`}
          className="rounded-lg border border-[var(--vp-border)] p-1.5 text-xs hover:bg-white/10 cursor-pointer"
          title="Preview voice"
        >
          {previewing ? <Square className="h-3.5 w-3.5 fill-current" /> : <Play className="h-3.5 w-3.5" />}
        </button>
        {onDelete && (
          <button
            type="button"
            onClick={onDelete}
            aria-label={`Delete ${voice.name}`}
            className="rounded-lg border border-[var(--vp-border)] p-1.5 text-xs text-[var(--vp-muted)] hover:text-rose-400 hover:bg-white/10 cursor-pointer"
            title="Delete imported profile"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    </div>
  );
}
