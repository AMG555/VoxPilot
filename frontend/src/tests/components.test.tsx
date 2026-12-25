import { fireEvent, render, screen } from '@testing-library/react';
import { Provider } from 'react-redux';
import { describe, expect, it, vi } from 'vitest';
import { makeStore } from '../app/store';
import { Composer } from '../features/chat/Composer';
import { DayGroupedSidebar } from '../features/sidebar/DayGroupedSidebar';
import { VoiceOrbOverlay } from '../features/voiceCall/VoiceOrbOverlay';
import { VoiceLibraryModal } from '../features/voices/VoiceLibraryModal';

describe('VoxPilot UI components', () => {
  it('toggles Composer send and voice actions cleanly', () => {
    const onSend = vi.fn();
    const onStartVoice = vi.fn();

    render(
      <Composer
        connected={true}
        isGenerating={false}
        webSearchEnabled={true}
        speakInChat={false}
        onToggleWebSearch={vi.fn()}
        onToggleSpeakInChat={vi.fn()}
        onSend={onSend}
        onInterrupt={vi.fn()}
        onStartVoiceCall={onStartVoice}
      />,
    );

    const voiceBtn = screen.getByRole('button', { name: /start voice mode/i });
    fireEvent.click(voiceBtn);
    expect(onStartVoice).toHaveBeenCalledTimes(1);

    const input = screen.getByLabelText(/message voxpilot/i);
    fireEvent.change(input, { target: { value: 'Hello world' } });

    const sendBtn = screen.getByRole('button', { name: /send message/i });
    fireEvent.click(sendBtn);
    expect(onSend).toHaveBeenCalledWith('Hello world');
  });

  it('groups conversations by date in sidebar', () => {
    const todayIso = new Date().toISOString();
    const yesterdayIso = new Date(Date.now() - 86_400_000).toISOString();

    render(
      <DayGroupedSidebar
        conversations={[
          {
            id: 'c1',
            title: 'Morning briefing',
            summary: '',
            voice_id: 'kokoro-af_heart',
            llm_provider_id: null,
            llm_model: null,
            language_directive: 'auto',
            last_language: '',
            created_at: todayIso,
            updated_at: todayIso,
          },
          {
            id: 'c2',
            title: 'Yesterday notes',
            summary: '',
            voice_id: 'kokoro-af_heart',
            llm_provider_id: null,
            llm_model: null,
            language_directive: 'auto',
            last_language: '',
            created_at: yesterdayIso,
            updated_at: yesterdayIso,
          },
        ]}
        activeId="c1"
        open={true}
        onClose={vi.fn()}
        onNewChat={vi.fn()}
        onSelect={vi.fn()}
        onDelete={vi.fn()}
        onOpenVoices={vi.fn()}
        onOpenSettings={vi.fn()}
      />,
    );

    expect(screen.getByText('Today')).toBeInTheDocument();
    expect(screen.getByText('Yesterday')).toBeInTheDocument();
    expect(screen.getByText('Morning briefing')).toBeInTheDocument();
  });

  it('rejects non-voxpersona extensions in VoiceLibraryModal', () => {
    const store = makeStore();
    render(
      <Provider store={store}>
        <VoiceLibraryModal
          open={true}
          voices={[]}
          selectedVoiceId="kokoro-af_heart"
          accessToken=""
          onClose={vi.fn()}
          onSelectVoice={vi.fn()}
        />
      </Provider>,
    );

    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    const badFile = new File(['abc'], 'voice.txt', { type: 'text/plain' });
    fireEvent.change(input, { target: { files: [badFile] } });

    expect(screen.getByText(/select a \.voxpersona or \.json/i)).toBeInTheDocument();
  });

  it('triggers mute, interrupt, and end call inside VoiceOrbOverlay', () => {
    const onMute = vi.fn();
    const onInterrupt = vi.fn();
    const onEnd = vi.fn();

    render(
      <VoiceOrbOverlay
        open={true}
        status="speaking"
        searchDetail=""
        connectionStatus="connected"
        muted={false}
        showCaptions={true}
        micLevel={0.1}
        speakerLevel={0.5}
        liveUserCaption="Hi"
        liveAssistantCaption="Hello!"
        onToggleMute={onMute}
        onToggleCaptions={vi.fn()}
        onInterrupt={onInterrupt}
        onEndCall={onEnd}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: /mute microphone/i }));
    fireEvent.click(screen.getByRole('button', { name: /interrupt response/i }));
    fireEvent.click(screen.getByRole('button', { name: /end voice call/i }));

    expect(onMute).toHaveBeenCalledTimes(1);
    expect(onInterrupt).toHaveBeenCalledTimes(1);
    expect(onEnd).toHaveBeenCalledTimes(1);
  });
});
