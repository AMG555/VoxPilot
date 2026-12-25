import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { VoiceOrbOverlay } from '../features/voiceCall/VoiceOrbOverlay';
import type { UiNotice } from '../types/voxpilot';

function renderOverlay(notices: UiNotice[], onDismissNotice = vi.fn()) {
  render(
    <VoiceOrbOverlay
      open={true}
      status="idle"
      searchDetail=""
      connectionStatus="connected"
      muted={false}
      showCaptions={true}
      micLevel={0}
      speakerLevel={0}
      liveUserCaption=""
      liveAssistantCaption=""
      notices={notices}
      onToggleMute={vi.fn()}
      onToggleCaptions={vi.fn()}
      onDismissNotice={onDismissNotice}
      onInterrupt={vi.fn()}
      onEndCall={vi.fn()}
    />,
  );
  return onDismissNotice;
}

describe('VoiceOrbOverlay notices', () => {
  it('shows voice call errors inside the overlay and dismisses them', () => {
    const onDismissNotice = vi.fn();
    renderOverlay(
      [
        {
          id: 'notice-1',
          level: 'error',
          message: 'faster-whisper is not installed. Install optional speech extras.',
        },
      ],
      onDismissNotice,
    );

    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent('faster-whisper is not installed');
    fireEvent.click(screen.getByRole('button', { name: /dismiss notice/i }));
    expect(onDismissNotice).toHaveBeenCalledWith('notice-1');
  });
});
