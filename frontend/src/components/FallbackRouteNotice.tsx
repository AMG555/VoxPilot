import { AlertTriangle, X } from 'lucide-react';
import type { VoiceRoute } from '../types/voxpilot';

interface Props {
  route: VoiceRoute | null | undefined;
  onDismiss?: () => void;
  compact?: boolean;
}

export function FallbackRouteNotice({ route, onDismiss, compact = false }: Props) {
  if (!route) return null;
  const message =
    route.notice ||
    `Requested voice ${route.requested_voice_id} was not available for ${route.language}; using ${route.resolved_voice_id}.`;
  return (
    <div
      role="status"
      data-testid="fallback-route-banner"
      className={`flex items-start justify-between gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 text-amber-200 ${
        compact ? 'px-3 py-2 text-[11px]' : 'px-3.5 py-2.5 text-xs'
      }`}
    >
      <div className="flex min-w-0 items-start gap-2">
        <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
        <div className="min-w-0 space-y-0.5">
          <p className="font-medium">{message}</p>
          <p className="text-[11px] text-amber-200/80">
            Language: {route.language} · Requested: {route.requested_voice_id} · Resolved:{' '}
            {route.resolved_voice_id} ({route.engine_id})
            {route.fallback_reason ? ` · Reason: ${route.fallback_reason}` : ''}
          </p>
        </div>
      </div>
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss fallback notice"
          className="shrink-0 rounded p-0.5 hover:bg-white/10 cursor-pointer"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
}
