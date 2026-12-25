import { Check, Globe, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { COMMON_LANGUAGES, isValidLanguageTag, languageLabel } from './languages';

interface Props {
  value: string;
  onChange: (tag: string) => void;
}

export function LanguagePill({ value, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const [customTag, setCustomTag] = useState('');
  const [error, setError] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const handlePointerDown = (event: MouseEvent | TouchEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        setOpen(false);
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
  }, [open]);

  const apply = (tag: string) => {
    setError(null);
    onChange(tag);
    setOpen(false);
  };

  const applyCustom = () => {
    const cleaned = customTag.trim();
    if (!cleaned || !isValidLanguageTag(cleaned)) {
      setError('Enter a valid BCP-47 tag such as ml-IN or es-ES');
      return;
    }
    setCustomTag('');
    apply(cleaned);
  };

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-label={`Language directive: ${value === 'auto' ? 'Auto' : value}`}
        aria-expanded={open}
        className="inline-flex max-w-[9.5rem] items-center gap-1.5 rounded-full border border-[var(--vp-border)] px-2.5 py-1.5 text-xs font-medium hover:bg-white/5 cursor-pointer"
      >
        <Globe className="h-3.5 w-3.5 shrink-0 text-sky-400" />
        <span className="truncate">{languageLabel(value)}</span>
      </button>

      {open && (
        <div className="vp-surface absolute right-0 z-40 mt-2 w-72 rounded-xl border p-2 shadow-2xl">
          <div className="flex items-center justify-between px-2 py-1">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-[var(--vp-muted)]">
              Reply language
            </span>
            <button
              type="button"
              onClick={() => setOpen(false)}
              aria-label="Close language selector"
              className="rounded p-1 hover:bg-white/10 cursor-pointer"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
          <div className="max-h-64 overflow-y-auto pr-1">
            <button
              type="button"
              onClick={() => apply('auto')}
              className="flex w-full items-center justify-between rounded-lg px-2 py-1.5 text-left text-xs hover:bg-white/10 cursor-pointer"
            >
              <span>
                <span className="font-medium">Auto</span>
                <span className="ml-1.5 text-[var(--vp-muted)]">detect from text or speech</span>
              </span>
              {value === 'auto' && <Check className="h-3.5 w-3.5 text-sky-400" />}
            </button>
            {COMMON_LANGUAGES.map((lang) => (
              <button
                key={lang.tag}
                type="button"
                onClick={() => apply(lang.tag)}
                className="flex w-full items-center justify-between rounded-lg px-2 py-1.5 text-left text-xs hover:bg-white/10 cursor-pointer"
              >
                <span>
                  {lang.label} <span className="text-[var(--vp-muted)]">{lang.tag}</span>
                </span>
                {value === lang.tag && <Check className="h-3.5 w-3.5 text-sky-400" />}
              </button>
            ))}
          </div>
          <div className="mt-2 border-t border-[var(--vp-border)] pt-2">
            <div className="flex gap-1.5">
              <input
                type="text"
                value={customTag}
                onChange={(e) => setCustomTag(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') applyCustom();
                }}
                placeholder="BCP-47 tag (e.g. ml-IN)"
                aria-label="Custom language tag"
                className="vp-elevated min-w-0 flex-1 rounded-lg border px-2 py-1.5 text-xs outline-none focus:border-sky-400/60"
              />
              <button
                type="button"
                onClick={applyCustom}
                className="rounded-lg bg-sky-400 px-2.5 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-sky-300 cursor-pointer"
              >
                Set
              </button>
            </div>
            {error && <p className="mt-1 px-1 text-[11px] text-rose-400">{error}</p>}
          </div>
        </div>
      )}
    </div>
  );
}
