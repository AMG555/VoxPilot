import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Provider } from 'react-redux';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { makeStore } from '../app/store';
import { VoiceLibraryModal } from '../features/voices/VoiceLibraryModal';
import type { VoiceProfile } from '../types/voxpilot';

const clonedVoice: VoiceProfile = {
  id: 'clone-ml',
  name: 'Anjali Clone',
  source: 'voxpersona',
  engine_id: 'omnivoice',
  language: 'ml-IN',
  gender: 'female',
  description: 'Imported map voice',
  reference_transcript: 'നമസ്കാരം',
  has_embedding: true,
  compatible_engines: ['omnivoice'],
  available_engines: ['omnivoice'],
  fallback_only: false,
  ready: true,
  created_at: '2026-01-01T00:00:00Z',
};

interface FetchCall {
  url: string;
  method: string;
  body?: unknown;
  authorization?: string | null;
}

function installFetch(handler: (call: FetchCall) => Response | Promise<Response>): FetchCall[] {
  const calls: FetchCall[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url =
        typeof input === 'string'
          ? input
          : input instanceof URL
            ? input.href
            : input.url;
      const headers = new Headers(init?.headers);
      let body: unknown;
      if (typeof init?.body === 'string') {
        try {
          body = JSON.parse(init.body);
        } catch {
          body = init.body;
        }
      }
      const call: FetchCall = {
        url,
        method: (init?.method ?? 'GET').toUpperCase(),
        body,
        authorization: headers.get('Authorization'),
      };
      calls.push(call);
      return handler(call);
    }),
  );
  return calls;
}

function renderModal() {
  return render(
    <Provider store={makeStore()}>
      <VoiceLibraryModal
        open={true}
        voices={[clonedVoice]}
        selectedVoiceId="clone-ml"
        accessToken=""
        language="auto"
        onClose={vi.fn()}
        onSelectVoice={vi.fn()}
      />
    </Provider>,
  );
}

beforeEach(() => {
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  Object.defineProperty(URL, 'createObjectURL', {
    configurable: true,
    writable: true,
    value: vi.fn(() => 'blob:studio-wav'),
  });
  Object.defineProperty(URL, 'revokeObjectURL', {
    configurable: true,
    writable: true,
    value: vi.fn(),
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('VoiceLibraryModal text-to-speech studio', () => {
  it('synthesizes arbitrary text via /api/tts and exposes a WAV download', async () => {
    const calls = installFetch(() => {
      return new Response(new Blob(['RIFFdemo'], { type: 'audio/wav' }), {
        status: 200,
        headers: {
          'Content-Type': 'audio/wav',
          'X-VoxPilot-Requested-Voice': 'clone-ml',
          'X-VoxPilot-Resolved-Voice': 'clone-ml',
          'X-VoxPilot-Engine': 'omnivoice',
          'X-VoxPilot-Voice-Mode': 'clone',
          'X-VoxPilot-Language': 'ml-IN',
          'X-VoxPilot-Uses-Network': 'false',
          'X-VoxPilot-Audio-Seconds': '1.50',
        },
      });
    });
    renderModal();

    const generate = screen.getByRole('button', { name: /generate speech/i });
    expect(generate).toBeDisabled();
    expect(screen.getByLabelText(/text to synthesize/i)).toHaveAttribute('maxlength', '4000');

    fireEvent.change(screen.getByLabelText(/text to synthesize/i), {
      target: { value: '  നമസ്കാരം, ഇത് ഒരു നറേഷൻ ആണ്.  ' },
    });
    fireEvent.change(screen.getByLabelText(/speech rate/i), { target: { value: '1.25' } });
    expect(generate).toBeEnabled();
    fireEvent.click(generate);

    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0].url).toMatch(/\/api\/tts$/);
    expect(calls[0].method).toBe('POST');
    expect(calls[0].body).toEqual({
      text: 'നമസ്കാരം, ഇത് ഒരു നറേഷൻ ആണ്.',
      voice_id: 'clone-ml',
      language: 'ml-IN',
      rate: 1.25,
    });

    const download = await screen.findByRole('link', { name: /download wav/i });
    expect(download).toHaveAttribute('href', 'blob:studio-wav');
    expect(download).toHaveAttribute('download', 'voxpilot-clone-ml.wav');
    expect(screen.getByText('Cloned voice')).toBeInTheDocument();
    expect(screen.getByText('omnivoice')).toBeInTheDocument();
    expect(screen.getByText('On-device synthesis')).toBeInTheDocument();
    expect(screen.getByText('1.5s')).toBeInTheDocument();
  });

  it('discloses fallback audio and surfaces API errors', async () => {
    let mode: 'fallback' | 'error' = 'fallback';
    installFetch(() => {
      if (mode === 'error') {
        return new Response(
          JSON.stringify({
            detail: { code: 'VOICE_FALLBACK_BLOCKED', message: 'Strict mode blocked fallback.' },
          }),
          { status: 503, headers: { 'Content-Type': 'application/json' } },
        );
      }
      return new Response(new Blob(['RIFFdemo'], { type: 'audio/wav' }), {
        status: 200,
        headers: {
          'Content-Type': 'audio/wav',
          'X-VoxPilot-Engine': 'edge-tts',
          'X-VoxPilot-Voice-Mode': 'fallback',
          'X-VoxPilot-Language': 'ml-IN',
          'X-VoxPilot-Resolved-Voice': 'edge:ml-IN-MohanNeural',
          'X-VoxPilot-Fallback-Reason': 'no_clone_engine_installed',
          'X-VoxPilot-Uses-Network': 'true',
          'X-VoxPilot-Audio-Seconds': '0.8',
        },
      });
    });
    renderModal();

    fireEvent.change(screen.getByLabelText(/text to synthesize/i), {
      target: { value: 'Fallback test text' },
    });
    fireEvent.click(screen.getByRole('button', { name: /generate speech/i }));

    await screen.findByRole('link', { name: /download wav/i });
    expect(screen.getByText('Fallback voice')).toBeInTheDocument();
    expect(
      screen.getByText(/Requested cloned voice was not used; fallback voice/i),
    ).toBeInTheDocument();
    expect(screen.getByText('Sent to network provider')).toBeInTheDocument();

    mode = 'error';
    fireEvent.change(screen.getByLabelText(/text to synthesize/i), {
      target: { value: 'Blocked request' },
    });
    fireEvent.click(screen.getByRole('button', { name: /generate speech/i }));
    expect(await screen.findByText('Strict mode blocked fallback.')).toBeInTheDocument();
  });
});
