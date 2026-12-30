import { Captions, Globe, Mic, MicOff, Monitor, MonitorOff, Pause, Play, Square, Video, VideoOff, X } from 'lucide-react';
import { useEffect } from 'react';
import { FallbackRouteNotice } from '../../components/FallbackRouteNotice';
import type { LiveFrameState } from '../vision/liveFrameSlice';
import type { UiNotice, VoiceCallStatus, VoiceProfile, VoiceRoute } from '../../types/voxpilot';
import { FluidOrbCanvas } from './FluidOrbCanvas';

interface Props {
  open: boolean;
  status: VoiceCallStatus;
  searchDetail: string;
  connectionStatus: 'disconnected' | 'connecting' | 'connected' | 'error';
  muted: boolean;
  showCaptions: boolean;
  micLevel: number;
  speakerLevel: number;
  liveUserCaption: string;
  liveAssistantCaption: string;
  liveLanguage?: string;
  liveLanguageSource?: string;
  fallbackRoute?: VoiceRoute | null;
  notices?: UiNotice[];
  selectedVoice?: VoiceProfile;
  liveFrame?: LiveFrameState;
  liveVisionAllowed?: boolean;
  liveScreenSupported?: boolean;
  liveCameraSupported?: boolean;
  onStartScreenShare?: () => void;
  onStartCameraShare?: () => void;
  onStopLiveShare?: () => void;
  onToggleLivePause?: () => void;
  onToggleMute: () => void;
  onToggleCaptions: () => void;
  onDismissFallback?: () => void;
  onDismissNotice?: (id: string) => void;
  onInterrupt: () => void;
  onEndCall: () => void;
}

const STATUS_LABELS: Record<VoiceCallStatus, string> = {
  idle: 'Ready — speak anytime',
  listening: 'Listening…',
  transcribing: 'Processing speech…',
  thinking: 'Thinking…',
  searching: 'Searching the web…',
  speaking: 'Speaking — talk anytime to interrupt',
};

export function VoiceOrbOverlay({
  open,
  status,
  searchDetail,
  connectionStatus,
  muted,
  showCaptions,
  micLevel,
  speakerLevel,
  liveUserCaption,
  liveAssistantCaption,
  liveLanguage,
  liveLanguageSource,
  fallbackRoute,
  notices = [],
  selectedVoice,
  liveFrame,
  liveVisionAllowed = false,
  liveScreenSupported = false,
  liveCameraSupported = false,
  onStartScreenShare = () => {},
  onStartCameraShare = () => {},
  onStopLiveShare = () => {},
  onToggleLivePause = () => {},
  onToggleMute,
  onToggleCaptions,
  onDismissFallback,
  onDismissNotice,
  onInterrupt,
  onEndCall,
}: Props) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onEndCall();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onEndCall]);

  if (!open) return null;

  const statusText =
    connectionStatus !== 'connected'
      ? 'Connecting…'
      : muted
        ? 'Microphone muted'
        : STATUS_LABELS[status];

  return (
    <div
      className="fixed inset-0 z-50 flex flex-col justify-between bg-[#090b0f]/98 text-zinc-100 px-5 pt-5 pb-[max(1.5rem,env(safe-area-inset-bottom))] backdrop-blur-md"
      role="dialog"
      aria-modal="true"
      aria-label="Live voice conversation"
    >
      <header className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5 min-w-0">
          <span
            className={`h-2.5 w-2.5 rounded-full ${
              connectionStatus === 'connected' ? 'bg-emerald-400' : 'bg-amber-400'
            }`}
          />
          <span className="truncate text-sm font-semibold">
            {selectedVoice?.name ?? 'Default Voice'}
          </span>
          <span className="rounded-full bg-white/10 px-2 py-0.5 text-[11px] text-zinc-300">
            {selectedVoice?.source === 'voxpersona' ? 'Cloned' : 'Preset'}
          </span>
        </div>

        <button
          type="button"
          onClick={onToggleCaptions}
          aria-pressed={showCaptions}
          aria-label="Toggle live captions"
          className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer ${
            showCaptions
              ? 'border-sky-400/50 bg-sky-500/15 text-sky-300'
              : 'border-white/15 text-zinc-400 hover:text-white'
          }`}
        >
          <Captions className="h-4 w-4" />
          <span>Captions</span>
        </button>
      </header>

      <div className="relative flex flex-1 flex-col items-center justify-center gap-6 px-4 text-center">
        {liveFrame?.active && (
          <div
            data-testid="voice-live-pip"
            className="absolute right-1 top-1 flex w-44 flex-col gap-1.5 rounded-2xl border border-emerald-400/40 bg-black/75 p-2 text-left shadow-xl backdrop-blur"
          >
            {liveFrame.previewUrl && (
              <img
                src={liveFrame.previewUrl}
                alt={`Live ${liveFrame.source ?? 'screen'} share`}
                className="h-24 w-full rounded-lg object-cover"
              />
            )}
            <div className="flex items-center justify-between gap-1">
              <span className="inline-flex items-center gap-1 text-[10px] font-medium text-emerald-300">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse" />
                {liveFrame.paused ? 'Paused' : `Live ${liveFrame.source ?? 'screen'}`}
              </span>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={onToggleLivePause}
                  aria-label={liveFrame.paused ? 'Resume share' : 'Pause share'}
                  className="rounded p-1 hover:bg-white/10 cursor-pointer"
                >
                  {liveFrame.paused ? <Play className="h-3 w-3" /> : <Pause className="h-3 w-3" />}
                </button>
                <button
                  type="button"
                  onClick={onStopLiveShare}
                  aria-label="Stop live share"
                  className="rounded p-1 text-rose-300 hover:bg-white/10 cursor-pointer"
                >
                  <X className="h-3 w-3" />
                </button>
              </div>
            </div>
          </div>
        )}
        <FluidOrbCanvas status={status} micLevel={micLevel} speakerLevel={speakerLevel} />

        <div className="space-y-2 max-w-lg">
          <p className="text-sm font-medium text-zinc-300">{statusText}</p>
          {status === 'searching' && searchDetail && (
            <p className="vp-shimmer inline-flex items-center gap-1.5 rounded-full border border-sky-400/30 bg-sky-500/10 px-3 py-1 text-xs text-sky-300">
              <Globe className="h-3.5 w-3.5" />
              <span>{searchDetail}</span>
            </p>
          )}
          {showCaptions && (liveAssistantCaption || liveUserCaption) && (
            <div className="space-y-1.5">
              {liveLanguage && (
                <span
                  data-testid="voice-caption-language"
                  className="inline-flex items-center rounded-full bg-white/10 px-2 py-0.5 text-[11px] font-medium text-zinc-300"
                >
                  {liveLanguage}
                  {liveLanguageSource ? ` · ${liveLanguageSource}` : ''}
                </span>
              )}
              <p className="text-sm leading-relaxed text-zinc-200 line-clamp-4">
                {liveAssistantCaption || `“${liveUserCaption}”`}
              </p>
            </div>
          )}
          {fallbackRoute && (
            <div className="w-full max-w-md text-left">
              <FallbackRouteNotice route={fallbackRoute} onDismiss={onDismissFallback} compact />
            </div>
          )}
          {notices.length > 0 && (
            <div className="w-full max-w-md space-y-1.5 text-left">
              {notices.map((notice) => (
                <div
                  key={notice.id}
                  role="alert"
                  className={`flex items-center justify-between gap-3 rounded-xl border px-3.5 py-2 text-xs ${
                    notice.level === 'error'
                      ? 'border-rose-500/30 bg-rose-500/10 text-rose-300'
                      : notice.level === 'warn'
                        ? 'border-amber-500/30 bg-amber-500/10 text-amber-200'
                        : 'border-sky-500/30 bg-sky-500/10 text-sky-200'
                  }`}
                >
                  <span>{notice.message}</span>
                  {onDismissNotice && (
                    <button
                      type="button"
                      onClick={() => onDismissNotice(notice.id)}
                      aria-label="Dismiss notice"
                      className="shrink-0 hover:opacity-70 cursor-pointer"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      <footer className="flex flex-wrap items-center justify-center gap-4">
        <button
          type="button"
          onClick={onToggleMute}
          aria-label={muted ? 'Unmute microphone' : 'Mute microphone'}
          aria-pressed={muted}
          className={`flex h-14 w-14 items-center justify-center rounded-full border transition-colors cursor-pointer ${
            muted
              ? 'border-amber-400/40 bg-amber-500/20 text-amber-300'
              : 'border-white/15 bg-white/10 text-white hover:bg-white/20'
          }`}
        >
          {muted ? <MicOff className="h-6 w-6" /> : <Mic className="h-6 w-6" />}
        </button>

        <button
          type="button"
          onClick={() =>
            liveFrame?.active && liveFrame.source === 'screen'
              ? onStopLiveShare()
              : onStartScreenShare()
          }
          disabled={!liveVisionAllowed || !liveScreenSupported}
          aria-label={
            liveFrame?.active && liveFrame.source === 'screen'
              ? 'Stop screen share'
              : 'Share screen in voice call'
          }
          aria-pressed={Boolean(liveFrame?.active && liveFrame.source === 'screen')}
          title={
            !liveScreenSupported
              ? 'Browser does not support screen capture'
              : !liveVisionAllowed
                ? 'Requires model with verified Vision support'
                : 'Share screen on voice turns'
          }
          className={`flex h-14 w-14 items-center justify-center rounded-full border transition-colors disabled:cursor-not-allowed disabled:opacity-35 cursor-pointer ${
            liveFrame?.active && liveFrame.source === 'screen'
              ? 'border-emerald-400/50 bg-emerald-500/20 text-emerald-300'
              : 'border-white/15 bg-white/10 text-white hover:bg-white/20'
          }`}
        >
          {liveFrame?.active && liveFrame.source === 'screen' ? (
            <MonitorOff className="h-5 w-5" />
          ) : (
            <Monitor className="h-5 w-5" />
          )}
        </button>

        <button
          type="button"
          onClick={() =>
            liveFrame?.active && liveFrame.source === 'camera'
              ? onStopLiveShare()
              : onStartCameraShare()
          }
          disabled={!liveVisionAllowed || !liveCameraSupported}
          aria-label={
            liveFrame?.active && liveFrame.source === 'camera'
              ? 'Stop live camera'
              : 'Share live camera in voice call'
          }
          aria-pressed={Boolean(liveFrame?.active && liveFrame.source === 'camera')}
          title={
            !liveCameraSupported
              ? 'Camera capture unavailable'
              : !liveVisionAllowed
                ? 'Requires model with verified Vision support'
                : 'Share camera frame on voice turns'
          }
          className={`flex h-14 w-14 items-center justify-center rounded-full border transition-colors disabled:cursor-not-allowed disabled:opacity-35 cursor-pointer ${
            liveFrame?.active && liveFrame.source === 'camera'
              ? 'border-emerald-400/50 bg-emerald-500/20 text-emerald-300'
              : 'border-white/15 bg-white/10 text-white hover:bg-white/20'
          }`}
        >
          {liveFrame?.active && liveFrame.source === 'camera' ? (
            <VideoOff className="h-5 w-5" />
          ) : (
            <Video className="h-5 w-5" />
          )}
        </button>

        {(status === 'speaking' || status === 'thinking' || status === 'searching') && (
          <button
            type="button"
            onClick={onInterrupt}
            aria-label="Interrupt response"
            className="flex h-14 w-14 items-center justify-center rounded-full border border-white/15 bg-white/10 text-white hover:bg-white/20 transition-colors cursor-pointer"
          >
            <Square className="h-5 w-5 fill-current" />
          </button>
        )}

        <button
          type="button"
          onClick={onEndCall}
          aria-label="End voice call"
          className="flex h-14 w-14 items-center justify-center rounded-full bg-rose-500 text-white hover:bg-rose-400 transition-colors cursor-pointer"
        >
          <X className="h-6 w-6" />
        </button>
      </footer>
    </div>
  );
}
