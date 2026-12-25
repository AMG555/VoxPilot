import { Check, Copy, ShieldAlert, X } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import type { ChatMessage } from '../../types/voxpilot';
import { attachmentDataUrl } from './attachments';
import { CitationList } from './CitationList';

function CopyCodeBlock({ children }: { children: ReactNode }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = () => {
    const raw = extractText(children);
    void navigator.clipboard?.writeText(raw).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    });
  };

  return (
    <div className="relative group">
      <button
        type="button"
        onClick={handleCopy}
        aria-label="Copy code"
        className="absolute right-2.5 top-2.5 rounded-md border border-white/10 bg-black/50 p-1.5 text-zinc-300 opacity-0 group-hover:opacity-100 focus:opacity-100 hover:text-white transition-opacity cursor-pointer"
      >
        {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
      </button>
      <pre>{children}</pre>
    </div>
  );
}

function extractText(node: ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(extractText).join('');
  if (node && typeof node === 'object' && 'props' in node) {
    const props = (node as { props?: { children?: ReactNode } }).props;
    return props?.children ? extractText(props.children) : '';
  }
  return '';
}

export function MessageBubble({ message }: { message: ChatMessage }) {
  const [preview, setPreview] = useState<{ src: string; alt: string } | null>(null);
  const attachments = message.attachments ?? [];

  if (message.role === 'user') {
    return (
      <div className="flex justify-end">
        <div className="vp-elevated max-w-[85%] rounded-2xl rounded-br-sm border px-4 py-2.5 text-sm leading-relaxed whitespace-pre-wrap">
          {attachments.length > 0 && (
            <div className="mb-2 flex flex-wrap justify-end gap-2">
              {attachments.map((att, index) => {
                const src = attachmentDataUrl(att.media_type, att.data_base64);
                const alt = `Attached image ${index + 1}`;
                return (
                  <button
                    key={att.id || `${index}-${att.size_bytes}`}
                    type="button"
                    onClick={() => setPreview({ src, alt })}
                    aria-label={`Open ${alt.toLowerCase()}`}
                    className="overflow-hidden rounded-xl border border-[var(--vp-border)] cursor-zoom-in"
                  >
                    <img
                      src={src}
                      alt={alt}
                      data-testid="message-attachment-image"
                      className="max-h-44 max-w-[11rem] object-cover"
                    />
                  </button>
                );
              })}
            </div>
          )}
          {message.content && <span>{message.content}</span>}
          {preview && (
            <div
              role="dialog"
              aria-label="Image preview"
              onClick={() => setPreview(null)}
              className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4"
            >
              <div className="relative max-h-full max-w-4xl">
                <img
                  src={preview.src}
                  alt={preview.alt}
                  className="max-h-[85dvh] max-w-full rounded-xl object-contain"
                />
                <button
                  type="button"
                  onClick={(event) => {
                    event.stopPropagation();
                    setPreview(null);
                  }}
                  aria-label="Close image preview"
                  className="absolute right-2 top-2 inline-flex h-8 w-8 items-center justify-center rounded-full bg-black/70 text-zinc-200 hover:bg-black cursor-pointer"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="flex justify-start">
      <div className="w-full max-w-none text-[15px] leading-7">
        <div className="vp-prose">
          <ReactMarkdown
            remarkPlugins={[remarkGfm]}
            components={{
              pre: ({ children }) => <CopyCodeBlock>{children}</CopyCodeBlock>,
            }}
          >
            {message.content}
          </ReactMarkdown>
        </div>
        <CitationList citations={message.citations} />
        {message.voice_route?.mode === 'fallback' && (
          <div
            data-testid="message-fallback-badge"
            className="mt-2 inline-flex flex-wrap items-center gap-1.5 rounded-full border border-amber-500/30 bg-amber-500/10 px-2.5 py-1 text-[11px] text-amber-300"
          >
            <ShieldAlert className="h-3 w-3" />
            <span>
              Fallback voice · {message.voice_route.resolved_voice_id}{' '}
              ({message.voice_route.language})
              {message.voice_route.fallback_reason
                ? ` · ${message.voice_route.fallback_reason}`
                : ''}
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
