import { Lock } from 'lucide-react';
import { useState, type FormEvent } from 'react';

interface Props {
  onSubmitToken: (token: string) => void;
}

export function AccessGate({ onSubmitToken }: Props) {
  const [token, setToken] = useState('');

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!token.trim()) return;
    onSubmitToken(token.trim());
  };

  return (
    <div className="flex min-h-dvh items-center justify-center p-4">
      <form
        onSubmit={submit}
        className="vp-surface w-full max-w-sm rounded-2xl border p-6 shadow-xl space-y-4"
      >
        <div className="flex items-center gap-2.5">
          <Lock className="h-5 w-5 text-sky-400" />
          <h1 className="text-base font-semibold">VoxPilot Access</h1>
        </div>
        <p className="text-xs text-[var(--vp-muted)]">
          This self-hosted server requires an access token. Enter the configured{' '}
          <code>VOXPILOT_ACCESS_TOKEN</code> to continue.
        </p>
        <input
          type="password"
          value={token}
          onChange={(e) => setToken(e.target.value)}
          placeholder="Access token"
          aria-label="Access token"
          className="vp-elevated w-full rounded-xl border px-3.5 py-2.5 text-sm outline-none focus:border-sky-400/60"
        />
        <button
          type="submit"
          className="w-full rounded-xl bg-sky-400 py-2.5 text-sm font-semibold text-zinc-950 hover:bg-sky-300 cursor-pointer"
        >
          Unlock
        </button>
      </form>
    </div>
  );
}
