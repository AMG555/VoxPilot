import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { makeStore } from '../app/store';
import { friendlyMicError } from '../audio/captureManager';
import {
  clearVoiceNotices,
  dismissNoticesByCode,
  pushNotice,
} from '../features/chat/chatSlice';
import { VoiceOrbOverlay } from '../features/voiceCall/VoiceOrbOverlay';
import { openCall, setCallStatus, setMuted } from '../features/voiceCall/voiceCallSlice';

function renderOverlay(props: {
  muted: boolean;
  connectionStatus: 'disconnected' | 'connecting' | 'connected' | 'error';
  status?: 'idle' | 'speaking';
}) {
  render(
    <VoiceOrbOverlay
      open={true}
      status={props.status ?? 'idle'}
      searchDetail=""
      connectionStatus={props.connectionStatus}
      muted={props.muted}
      showCaptions={true}
      micLevel={0}
      speakerLevel={0}
      liveUserCaption=""
      liveAssistantCaption=""
      onToggleMute={vi.fn()}
      onToggleCaptions={vi.fn()}
      onInterrupt={vi.fn()}
      onEndCall={vi.fn()}
    />,
  );
}

describe('voice call UX hardening', () => {
  it('maps browser capture errors to actionable copy without raw DOM text', () => {
    const denied = friendlyMicError({ name: 'NotAllowedError' });
    expect(denied).toMatch(/permission was denied/i);
    expect(denied).toMatch(/microphone button/i);
    expect(denied).not.toBe('Permission denied');
    expect(friendlyMicError({ name: 'NotFoundError' })).toMatch(/no microphone was found/i);
    expect(friendlyMicError({ name: 'NotReadableError' })).toMatch(/busy or unavailable/i);
    expect(friendlyMicError(undefined)).toMatch(/unable to start microphone capture/i);
  });

  it('dedupes repeat notices and clears only voice-scoped notices', () => {
    const store = makeStore();
    store.dispatch(
      pushNotice({
        level: 'error',
        message: 'mic denied',
        scope: 'voice',
        code: 'MIC_UNAVAILABLE',
      }),
    );
    store.dispatch(
      pushNotice({
        level: 'error',
        message: 'mic denied',
        scope: 'voice',
        code: 'MIC_UNAVAILABLE',
      }),
    );
    store.dispatch(pushNotice({ level: 'error', message: 'chat failure', scope: 'chat' }));
    expect(store.getState().chat.notices).toHaveLength(2);

    store.dispatch(dismissNoticesByCode('MIC_UNAVAILABLE'));
    expect(store.getState().chat.notices.map((n) => n.message)).toEqual(['chat failure']);

    store.dispatch(
      pushNotice({ level: 'warn', message: 'tts failed', scope: 'voice', code: 'TTS' }),
    );
    store.dispatch(clearVoiceNotices());
    expect(store.getState().chat.notices.map((n) => n.message)).toEqual(['chat failure']);
  });

  it('prioritises connection status over muted status and resets stale call state', () => {
    const { unmount } = render(
      <div>
        <VoiceOrbOverlay
          open={true}
          status="speaking"
          searchDetail=""
          connectionStatus="disconnected"
          muted={true}
          showCaptions={true}
          micLevel={0}
          speakerLevel={0}
          liveUserCaption=""
          liveAssistantCaption=""
          onToggleMute={vi.fn()}
          onToggleCaptions={vi.fn()}
          onInterrupt={vi.fn()}
          onEndCall={vi.fn()}
        />
      </div>,
    );
    expect(screen.getByText('Connecting…')).toBeInTheDocument();
    expect(screen.queryByText('Microphone muted')).not.toBeInTheDocument();
    unmount();

    renderOverlay({ muted: true, connectionStatus: 'connected' });
    expect(screen.getByText('Microphone muted')).toBeInTheDocument();

    const store = makeStore();
    store.dispatch(openCall());
    store.dispatch(setCallStatus({ status: 'speaking', detail: 'search' }));
    store.dispatch(setMuted(true));
    store.dispatch(openCall());
    expect(store.getState().voiceCall).toMatchObject({
      status: 'idle',
      searchDetail: '',
      muted: false,
      micLevel: 0,
      speakerLevel: 0,
    });
  });
});
