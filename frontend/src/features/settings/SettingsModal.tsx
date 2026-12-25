import { Cpu, Download, Moon, Settings2, Sun, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useAppDispatch, useAppSelector } from '../../app/hooks';
import { setSettingsTab } from '../chat/chatSlice';
import type {
  HardwareProfile,
  RuntimeInfo,
  SessionStats,
  SettingsTab,
  TurnMetrics,
} from '../../types/voxpilot';
import { DiagnosticsTab } from './DiagnosticsTab';
import { EnginesTab } from './EnginesTab';
import { ModelsTab } from './ModelsTab';
import { SpeechSettingsTab } from './SpeechSettingsTab';

interface Props {
  open: boolean;
  rate: number;
  theme: 'dark' | 'light';
  accessToken: string;
  activeConversationId?: string | null;
  systemPrompt?: string;
  hardware?: HardwareProfile;
  runtimeInfo?: RuntimeInfo;
  lastMetrics: TurnMetrics | null;
  sessionStats?: SessionStats;
  onClose: () => void;
  onRateChange: (rate: number) => void;
  onToggleTheme: () => void;
  onTokenChange: (token: string) => void;
  onSaveSystemPrompt?: (prompt: string) => Promise<void>;
  onExportConversation?: (format: 'md' | 'json') => Promise<void>;
}

const TABS: Array<{ id: SettingsTab; label: string }> = [
  { id: 'general', label: 'General' },
  { id: 'models', label: 'Models' },
  { id: 'speech', label: 'Speech & Language' },
  { id: 'engines', label: 'Engines' },
  { id: 'diagnostics', label: 'Diagnostics' },
];

export function SettingsModal({
  open,
  rate,
  theme,
  accessToken,
  activeConversationId,
  systemPrompt = '',
  hardware,
  runtimeInfo,
  lastMetrics,
  sessionStats,
  onClose,
  onRateChange,
  onToggleTheme,
  onTokenChange,
  onSaveSystemPrompt,
  onExportConversation,
}: Props) {
  const dispatch = useAppDispatch();
  const activeTab = useAppSelector((s) => s.chat.settingsTab);
  const [personaDraft, setPersonaDraft] = useState(systemPrompt);
  const [personaSaved, setPersonaSaved] = useState(false);

  useEffect(() => {
    setPersonaDraft(systemPrompt);
    setPersonaSaved(false);
  }, [systemPrompt, activeConversationId, open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-labelledby="settings-modal-title"
    >
      <div className="vp-surface flex max-h-[92dvh] w-full max-w-3xl flex-col rounded-2xl border shadow-2xl">
        <div className="flex shrink-0 items-center justify-between border-b border-[var(--vp-border)] px-5 py-4">
          <h2 id="settings-modal-title" className="inline-flex items-center gap-2 text-base font-semibold">
            <Settings2 className="h-4 w-4 text-sky-400" />
            Settings
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close settings"
            className="rounded-lg p-1.5 hover:bg-white/10 cursor-pointer"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div
          role="tablist"
          aria-label="Settings sections"
          className="flex shrink-0 gap-1 overflow-x-auto border-b border-[var(--vp-border)] px-4 pt-2"
        >
          {TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.id}
              onClick={() => dispatch(setSettingsTab(tab.id))}
              className={`shrink-0 rounded-t-lg px-3 py-2 text-xs font-medium transition-colors cursor-pointer ${
                activeTab === tab.id
                  ? 'border-b-2 border-sky-400 text-sky-400'
                  : 'text-[var(--vp-muted)] hover:text-[var(--vp-text)]'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className="flex-1 overflow-y-auto p-5 text-sm">
          {activeTab === 'general' && (
            <div className="space-y-5">
              <div className="flex items-center justify-between">
                <div>
                  <p className="font-medium">Appearance</p>
                  <p className="text-xs text-[var(--vp-muted)]">Switch dark or light canvas</p>
                </div>
                <button
                  type="button"
                  onClick={onToggleTheme}
                  className="inline-flex items-center gap-2 rounded-lg border border-[var(--vp-border)] px-3 py-1.5 text-xs font-medium hover:bg-white/5 cursor-pointer"
                >
                  {theme === 'dark' ? (
                    <Moon className="h-3.5 w-3.5" />
                  ) : (
                    <Sun className="h-3.5 w-3.5" />
                  )}
                  <span>{theme === 'dark' ? 'Dark' : 'Light'}</span>
                </button>
              </div>

              <div>
                <div className="flex items-center justify-between">
                  <label htmlFor="speech-rate" className="font-medium">
                    Speaking Pace
                  </label>
                  <span className="font-mono text-xs text-sky-400">{rate.toFixed(2)}x</span>
                </div>
                <input
                  id="speech-rate"
                  type="range"
                  min={0.75}
                  max={1.5}
                  step={0.05}
                  value={rate}
                  onChange={(e) => onRateChange(Number(e.target.value))}
                  className="mt-2 w-full accent-sky-400"
                />
              </div>

              <form onSubmit={(e) => e.preventDefault()}>
                <label htmlFor="access-token-input" className="block font-medium">
                  Server Access Token
                </label>
                <p className="text-xs text-[var(--vp-muted)]">
                  Optional token when VOXPILOT_ACCESS_TOKEN is configured for remote phone access.
                </p>
                <input
                  id="access-token-input"
                  type="password"
                  autoComplete="off"
                  value={accessToken}
                  onChange={(e) => onTokenChange(e.target.value)}
                  placeholder="Leave empty for local access"
                  className="vp-elevated mt-2 w-full rounded-lg border px-3 py-2 text-xs outline-none focus:border-sky-400/60"
                />
              </form>

              <div className="vp-elevated rounded-xl border p-3.5 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <label htmlFor="persona-prompt-input" className="font-medium">
                      Conversation Persona Prompt
                    </label>
                    <p className="text-xs text-[var(--vp-muted)]">
                      Custom instructions paired with the selected{' '}
                      <code className="text-sky-400">.voxpersona</code> voice.
                    </p>
                  </div>
                  {activeConversationId && onExportConversation && (
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => void onExportConversation('md')}
                        className="inline-flex items-center gap-1 rounded-lg border border-[var(--vp-border)] px-2.5 py-1 text-[11px] font-medium hover:bg-white/10 cursor-pointer"
                      >
                        <Download className="h-3 w-3" />
                        Export MD
                      </button>
                      <button
                        type="button"
                        onClick={() => void onExportConversation('json')}
                        className="inline-flex items-center gap-1 rounded-lg border border-[var(--vp-border)] px-2.5 py-1 text-[11px] font-medium hover:bg-white/10 cursor-pointer"
                      >
                        <Download className="h-3 w-3" />
                        Export JSON
                      </button>
                    </div>
                  )}
                </div>
                <textarea
                  id="persona-prompt-input"
                  rows={3}
                  disabled={!activeConversationId}
                  value={personaDraft}
                  onChange={(e) => {
                    setPersonaDraft(e.target.value);
                    setPersonaSaved(false);
                  }}
                  placeholder={
                    activeConversationId
                      ? 'e.g. You are a concise senior engineer reviewing the screen share…'
                      : 'Start or select a conversation to set persona instructions.'
                  }
                  className="vp-surface w-full rounded-lg border px-3 py-2 text-xs outline-none focus:border-sky-400/60 disabled:opacity-50"
                />
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={!activeConversationId || !onSaveSystemPrompt}
                    onClick={() => {
                      if (!onSaveSystemPrompt) return;
                      void onSaveSystemPrompt(personaDraft).then(() => setPersonaSaved(true));
                    }}
                    className="rounded-lg bg-sky-400 px-3 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-sky-300 disabled:opacity-50 cursor-pointer"
                  >
                    Save persona
                  </button>
                  {personaSaved && (
                    <span className="text-xs text-emerald-400">Saved</span>
                  )}
                </div>
              </div>

              {hardware && (
                <div className="vp-elevated rounded-xl border p-3.5 space-y-2 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-1.5 font-semibold">
                      <Cpu className="h-3.5 w-3.5 text-sky-400" />
                      Host Hardware
                    </span>
                    <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-[10px] font-medium text-emerald-400">
                      Speech $0.00/min
                    </span>
                  </div>
                  <div className="grid grid-cols-2 gap-y-1 text-[var(--vp-muted)]">
                    <span>Tier</span>
                    <span className="text-right font-mono text-[var(--vp-text)]">
                      {hardware.tier_label}
                    </span>
                    <span>GPU / VRAM</span>
                    <span className="text-right font-mono text-[var(--vp-text)]">
                      {hardware.gpu_name ? `${hardware.gpu_name} (${hardware.vram_mb} MB)` : 'CPU only'}
                    </span>
                    <span>STT Placement</span>
                    <span className="text-right font-mono text-[var(--vp-text)]">
                      {hardware.stt_model} ({hardware.stt_device})
                    </span>
                    <span>Recommended Clone TTS</span>
                    <span className="text-right font-mono text-[var(--vp-text)]">
                      {hardware.recommended_clone_tts ?? 'none'} ({hardware.tts_device})
                    </span>
                    {runtimeInfo && (
                      <>
                        <span>LLM Brain</span>
                        <span className="text-right font-mono text-[var(--vp-text)]">
                          {runtimeInfo.llm_provider} · {runtimeInfo.llm_model}
                        </span>
                        <span>Web Search</span>
                        <span className="text-right font-mono text-[var(--vp-text)]">
                          {runtimeInfo.search_backend}
                        </span>
                      </>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}
          {activeTab === 'models' && <ModelsTab />}
          {activeTab === 'speech' && <SpeechSettingsTab />}
          {activeTab === 'engines' && <EnginesTab />}
          {activeTab === 'diagnostics' && (
            <DiagnosticsTab
              hardware={hardware}
              runtimeInfo={runtimeInfo}
              lastMetrics={lastMetrics}
              sessionStats={sessionStats}
            />
          )}
        </div>
      </div>
    </div>
  );
}
