import { ChevronDown, ChevronUp, ExternalLink, Globe } from 'lucide-react';
import { useState } from 'react';
import type { Citation } from '../../types/voxpilot';

export function CitationList({ citations }: { citations: Citation[] }) {
  const [expanded, setExpanded] = useState(false);
  if (!citations.length) return null;

  return (
    <div className="mt-3 pt-2.5 border-t border-[var(--vp-border)]">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="inline-flex items-center gap-1.5 rounded-full border border-[var(--vp-border)] px-3 py-1 text-xs font-medium text-[var(--vp-muted)] hover:text-[var(--vp-text)] hover:bg-white/5 transition-colors cursor-pointer"
      >
        <Globe className="h-3.5 w-3.5 text-sky-400" />
        <span>Sources ({citations.length})</span>
        {expanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
      </button>

      {expanded && (
        <ul className="mt-2 grid gap-2 sm:grid-cols-2">
          {citations.map((cit, idx) => (
            <li key={`${cit.url}-${idx}`}>
              <a
                href={cit.url}
                target="_blank"
                rel="noopener noreferrer"
                className="vp-elevated flex flex-col gap-1 rounded-xl border p-2.5 text-xs hover:border-sky-400/50 transition-colors"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate font-medium text-sky-400">{cit.domain}</span>
                  <ExternalLink className="h-3 w-3 shrink-0 text-[var(--vp-muted)]" />
                </div>
                <span className="line-clamp-1 font-medium">{cit.title}</span>
                {cit.snippet && (
                  <span className="line-clamp-2 text-[11px] text-[var(--vp-muted)]">
                    {cit.snippet}
                  </span>
                )}
              </a>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
