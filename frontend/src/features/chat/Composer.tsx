import {
  ArrowUp,
  AudioLines,
  Camera,
  Globe,
  ImagePlus,
  Monitor,
  MonitorOff,
  Pause,
  Pin,
  Play,
  Square,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react';
import { useRef, useState, type ClipboardEvent, type FormEvent, type KeyboardEvent } from 'react';
import type { LiveFrameState } from '../vision/liveFrameSlice';
import type { PendingAttachment } from '../../types/voxpilot';
import { attachmentDataUrl, MAX_IMAGES_PER_MESSAGE } from './attachments';

interface Props {
  connected: boolean;
  isGenerating: boolean;
  webSearchEnabled: boolean;
  speakInChat: boolean;
  pendingAttachments?: PendingAttachment[];
  imageInputDisabled?: boolean;
  imageDisabledReason?: string | null;
  liveFrame?: LiveFrameState;
  liveScreenSupported?: boolean;
  liveVisionAllowed?: boolean;
  liveModelLabel?: string;
  onAddFiles?: (files: File[]) => void;
  onRemoveAttachment?: (localId: string) => void;
  onStartScreenShare?: () => void;
  onStopLiveShare?: () => void;
  onToggleLivePause?: () => void;
  onPinLiveSnapshot?: () => void;
  onToggleWebSearch: () => void;
  onToggleSpeakInChat: () => void;
  onSend: (text: string) => void;
  onInterrupt: () => void;
  onStartVoiceCall: () => void;
}

const IMAGE_ACCEPT = 'image/png,image/jpeg,image/webp,image/gif';

export function Composer({
  connected,
  isGenerating,
  webSearchEnabled,
  speakInChat,
  pendingAttachments = [],
  imageInputDisabled = false,
  imageDisabledReason,
  liveFrame,
  liveScreenSupported = false,
  liveVisionAllowed = false,
  liveModelLabel = 'active LLM',
  onAddFiles = () => {},
  onRemoveAttachment = () => {},
  onStartScreenShare = () => {},
  onStopLiveShare = () => {},
  onToggleLivePause = () => {},
  onPinLiveSnapshot = () => {},
  onToggleWebSearch,
  onToggleSpeakInChat,
  onSend,
  onInterrupt,
  onStartVoiceCall,
}: Props) {
  const [draft, setDraft] = useState('');
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const cameraInputRef = useRef<HTMLInputElement | null>(null);

  const hasText = draft.trim().length > 0;
  const hasAttachments = pendingAttachments.length > 0;
  const canAttachMore =
    !imageInputDisabled && pendingAttachments.length < MAX_IMAGES_PER_MESSAGE;
  const canSubmit = (hasText || hasAttachments) && connected;

  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    const cleaned = draft.trim();
    if ((!cleaned && !hasAttachments) || !connected) return;
    if (hasAttachments && imageInputDisabled) return;
    onSend(cleaned);
    setDraft('');
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
    }
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  };

  const handleInput = () => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  };

  const handlePickedFiles = (files: FileList | null) => {
    if (!files || files.length === 0 || imageInputDisabled) return;
    const images = Array.from(files).filter((file) => file.type.startsWith('image/'));
    if (images.length > 0) {
      onAddFiles(images);
    }
  };

  const handlePaste = (event: ClipboardEvent<HTMLTextAreaElement>) => {
    if (imageInputDisabled) return;
    const files = event.clipboardData?.files;
    if (!files || files.length === 0) return;
    const images = Array.from(files).filter((file) => file.type.startsWith('image/'));
    if (images.length === 0) return;
    event.preventDefault();
    onAddFiles(images);
  };

  return (
    <form
      onSubmit={submit}
      className="vp-surface mx-auto w-full max-w-3xl rounded-3xl border px-3.5 py-2.5 shadow-lg focus-within:border-sky-400/50 transition-colors"
    >
      {liveFrame?.active && (
        <div
          data-testid="live-share-strip"
          className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-emerald-400/30 bg-emerald-500/10 px-2.5 py-2"
        >
          <div className="flex min-w-0 items-center gap-2.5">
            {liveFrame.previewUrl && (
              <img
                src={liveFrame.previewUrl}
                alt={`Live ${liveFrame.source ?? 'screen'} preview`}
                className="h-11 w-16 shrink-0 rounded-lg border border-white/15 object-cover"
              />
            )}
            <div className="min-w-0">
              <p className="flex items-center gap-1.5 text-xs font-medium text-emerald-300">
                <span className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
                <span>
                  {liveFrame.paused
                    ? `Paused ${liveFrame.source ?? 'screen'}`
                    : `Sharing ${liveFrame.source ?? 'screen'}`}
                </span>
                {liveFrame.changed && !liveFrame.paused && (
                  <span className="rounded bg-amber-400/20 px-1.5 py-0.5 text-[10px] text-amber-200">
                    Updated
                  </span>
                )}
              </p>
              <p className="truncate text-[10px] text-[var(--vp-muted)]">
                Sent only to {liveModelLabel} on your turns. Not saved unless pinned.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={onToggleLivePause}
              aria-label={liveFrame.paused ? 'Resume live share' : 'Pause live share'}
              className="rounded-lg border border-white/15 p-1.5 text-zinc-200 hover:bg-white/10 cursor-pointer"
              title={liveFrame.paused ? 'Resume' : 'Pause'}
            >
              {liveFrame.paused ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
            </button>
            <button
              type="button"
              onClick={onPinLiveSnapshot}
              aria-label="Pin current frame to chat"
              className="rounded-lg border border-white/15 p-1.5 text-zinc-200 hover:bg-white/10 cursor-pointer"
              title="Pin snapshot to chat history"
            >
              <Pin className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={onStopLiveShare}
              aria-label="Stop screen share"
              className="rounded-lg bg-rose-500/80 px-2 py-1 text-[11px] font-medium text-white hover:bg-rose-500 cursor-pointer"
            >
              Stop
            </button>
          </div>
        </div>
      )}

      {hasAttachments && (
        <div className="mb-2 space-y-1.5" data-testid="attachment-tray">
          <div className="flex flex-wrap gap-2">
            {pendingAttachments.map((att) => (
              <div
                key={att.localId}
                className="relative h-16 w-16 overflow-hidden rounded-xl border border-[var(--vp-border)] bg-black/20"
              >
                <img
                  src={attachmentDataUrl(att.media_type, att.data_base64)}
                  alt={`Pending attachment ${att.name}`}
                  className="h-full w-full object-cover"
                />
                <button
                  type="button"
                  onClick={() => onRemoveAttachment(att.localId)}
                  aria-label={`Remove ${att.name}`}
                  className="absolute right-0.5 top-0.5 inline-flex h-5 w-5 items-center justify-center rounded-full bg-black/70 text-zinc-200 hover:bg-black cursor-pointer"
                >
                  <X className="h-3 w-3" />
                </button>
              </div>
            ))}
          </div>
          <p data-testid="attachment-disclosure" className="text-[10px] text-[var(--vp-muted)]">
            Images stay in your local conversation store and are sent only to the selected LLM
            model for this turn.
          </p>
        </div>
      )}

      <textarea
        ref={textareaRef}
        rows={1}
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onInput={handleInput}
        onKeyDown={handleKeyDown}
        onPaste={handlePaste}
        placeholder={
          hasAttachments
            ? 'Ask about the attached image(s), or send as-is…'
            : 'Ask anything, search the web, or start a voice call…'
        }
        aria-label="Message VoxPilot"
        className="w-full resize-none bg-transparent px-1 py-1 text-sm leading-relaxed outline-none placeholder:text-[var(--vp-muted)]"
      />

      <div className="mt-1.5 flex items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={onToggleWebSearch}
            aria-pressed={webSearchEnabled}
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer ${
              webSearchEnabled
                ? 'border-sky-400/40 bg-sky-500/15 text-sky-400'
                : 'border-[var(--vp-border)] text-[var(--vp-muted)] hover:text-[var(--vp-text)]'
            }`}
          >
            <Globe className="h-3.5 w-3.5" />
            <span>Search</span>
          </button>

          <button
            type="button"
            onClick={onToggleSpeakInChat}
            aria-pressed={speakInChat}
            title={speakInChat ? 'Spoken replies enabled in chat' : 'Muted in text chat'}
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer ${
              speakInChat
                ? 'border-sky-400/40 bg-sky-500/15 text-sky-400'
                : 'border-[var(--vp-border)] text-[var(--vp-muted)] hover:text-[var(--vp-text)]'
            }`}
          >
            {speakInChat ? <Volume2 className="h-3.5 w-3.5" /> : <VolumeX className="h-3.5 w-3.5" />}
            <span>Read aloud</span>
          </button>

          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            disabled={!canAttachMore}
            aria-label="Attach image"
            title={
              imageInputDisabled
                ? (imageDisabledReason ?? 'Selected model does not support images')
                : 'Attach image'
            }
            className="inline-flex items-center gap-1.5 rounded-full border border-[var(--vp-border)] px-2.5 py-1 text-xs font-medium text-[var(--vp-muted)] hover:text-[var(--vp-text)] disabled:cursor-not-allowed disabled:opacity-40 cursor-pointer"
          >
            <ImagePlus className="h-3.5 w-3.5" />
            <span>Image</span>
          </button>

          <button
            type="button"
            onClick={() => cameraInputRef.current?.click()}
            disabled={!canAttachMore}
            aria-label="Take photo"
            title={
              imageInputDisabled
                ? (imageDisabledReason ?? 'Selected model does not support images')
                : 'Take photo (opens camera picker on mobile)'
            }
            className="inline-flex items-center gap-1.5 rounded-full border border-[var(--vp-border)] px-2.5 py-1 text-xs font-medium text-[var(--vp-muted)] hover:text-[var(--vp-text)] disabled:cursor-not-allowed disabled:opacity-40 cursor-pointer"
          >
            <Camera className="h-3.5 w-3.5" />
            <span>Camera</span>
          </button>

          <button
            type="button"
            onClick={() => (liveFrame?.active ? onStopLiveShare() : onStartScreenShare())}
            disabled={!liveFrame?.active && (!liveVisionAllowed || !liveScreenSupported)}
            aria-label={liveFrame?.active ? 'Stop live screen share' : 'Share screen'}
            aria-pressed={Boolean(liveFrame?.active)}
            data-testid="composer-screen-share-btn"
            title={
              !liveScreenSupported
                ? 'Screen sharing is not supported in this browser (use Camera on mobile)'
                : !liveVisionAllowed
                  ? 'Requires a model with verified Vision support — run Test vision in Settings → Models'
                  : liveFrame?.active
                    ? 'Stop sharing screen'
                    : 'Share screen (ephemeral on-turn frames)'
            }
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-40 cursor-pointer ${
              liveFrame?.active
                ? 'border-emerald-400/50 bg-emerald-500/15 text-emerald-300'
                : 'border-[var(--vp-border)] text-[var(--vp-muted)] hover:text-[var(--vp-text)]'
            }`}
          >
            {liveFrame?.active ? (
              <MonitorOff className="h-3.5 w-3.5" />
            ) : (
              <Monitor className="h-3.5 w-3.5" />
            )}
            <span>{liveFrame?.active ? 'Stop' : 'Screen'}</span>
          </button>

          <input
            ref={fileInputRef}
            type="file"
            accept={IMAGE_ACCEPT}
            multiple
            aria-label="Attach image file"
            className="hidden"
            onChange={(e) => {
              handlePickedFiles(e.target.files);
              e.target.value = '';
            }}
          />
          <input
            ref={cameraInputRef}
            type="file"
            accept="image/*"
            capture="environment"
            aria-label="Capture photo"
            className="hidden"
            onChange={(e) => {
              handlePickedFiles(e.target.files);
              e.target.value = '';
            }}
          />

          {imageInputDisabled && (
            <span
              data-testid="vision-disabled-note"
              className="text-[10px] text-amber-300"
              title={imageDisabledReason ?? undefined}
            >
              Images off
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          {isGenerating ? (
            <button
              type="button"
              onClick={onInterrupt}
              aria-label="Stop response"
              className="inline-flex h-9 w-9 items-center justify-center rounded-full bg-zinc-200 text-zinc-900 hover:bg-white transition-colors cursor-pointer"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
            </button>
          ) : canSubmit ? (
            <button
              type="submit"
              disabled={!connected}
              aria-label="Send message"
              className="inline-flex h-9 w-9 items-center justify-center rounded-full bg-sky-400 text-zinc-950 hover:bg-sky-300 disabled:opacity-40 transition-colors cursor-pointer"
            >
              <ArrowUp className="h-4 w-4 stroke-[2.4]" />
            </button>
          ) : (
            <button
              type="button"
              onClick={onStartVoiceCall}
              aria-label="Start voice mode"
              title="Voice mode"
              className="inline-flex h-9 items-center gap-1.5 rounded-full bg-sky-400 px-3.5 text-xs font-semibold text-zinc-950 hover:bg-sky-300 transition-colors cursor-pointer"
            >
              <AudioLines className="h-4 w-4" />
              <span>Voice</span>
            </button>
          )}
        </div>
      </div>
    </form>
  );
}
