import { describe, expect, it, vi } from 'vitest';
import { MicCaptureManager } from '../audio/captureManager';

describe('Hardening: MicCaptureManager', () => {
  it('stops acquired mic tracks when AudioContext setup fails', async () => {
    const stopTrack = vi.fn();
    const fakeStream = {
      getTracks: () => [{ stop: stopTrack }],
    } as unknown as MediaStream;

    vi.stubGlobal('navigator', {
      mediaDevices: {
        getUserMedia: vi.fn(async () => fakeStream),
      },
    });
    vi.stubGlobal(
      'AudioContext',
      class BrokenAudioContext {
        state = 'running';
        audioWorklet = {
          addModule: vi.fn(async () => {
            throw new Error('worklet load failed');
          }),
        };
        close = vi.fn(async () => {});
      },
    );

    const manager = new MicCaptureManager();
    const onError = vi.fn();
    await expect(manager.start({ onFrame: vi.fn(), onError })).rejects.toThrow(
      'worklet load failed',
    );
    expect(stopTrack).toHaveBeenCalledTimes(1);
    expect(onError).toHaveBeenCalledWith('worklet load failed');
    vi.unstubAllGlobals();
  });
});
