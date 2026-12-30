import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AudioPlaybackManager } from '../audio/playbackManager';

class FakeSource {
  buffer: unknown = null;
  onended: (() => void) | null = null;
  started = false;
  stopped = false;
  connect() {}
  disconnect() {}
  start() {
    this.started = true;
  }
  stop() {
    this.stopped = true;
  }
}

class FakeAudioContext {
  static instances: FakeAudioContext[] = [];
  state = 'running';
  currentTime = 0;
  destination = {};
  sources: FakeSource[] = [];

  constructor() {
    FakeAudioContext.instances.push(this);
  }

  createAnalyser() {
    return {
      fftSize: 0,
      connect() {},
      getByteTimeDomainData() {},
    };
  }

  createBuffer(_channels: number, length: number, sampleRate: number) {
    return {
      duration: length / sampleRate,
      copyToChannel() {},
    };
  }

  createBufferSource() {
    const source = new FakeSource();
    this.sources.push(source);
    return source;
  }

  async resume() {}

  async close() {}
}

const PCM = new Uint8Array([0, 0, 1, 0]);

describe('AudioPlaybackManager superseding turns', () => {
  beforeEach(() => {
    FakeAudioContext.instances = [];
    vi.stubGlobal('AudioContext', FakeAudioContext);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('stops older turn audio when a newer turn enqueues audio', async () => {
    const manager = new AudioPlaybackManager();
    await manager.unlock();
    const ctx = FakeAudioContext.instances[0];

    manager.enqueuePcm16(1, 24000, PCM);
    const base = ctx.sources.length;
    const turn1 = ctx.sources[ctx.sources.length - 1];
    expect(turn1.stopped).toBe(false);

    manager.enqueuePcm16(2, 24000, PCM);
    const turn2 = ctx.sources[ctx.sources.length - 1];
    expect(turn1.stopped).toBe(true);
    expect(turn2.stopped).toBe(false);

    // Late frames for the superseded turn stay dropped.
    manager.enqueuePcm16(1, 24000, PCM);
    expect(ctx.sources.length).toBe(base + 1);
  });

  it('keeps same-turn scheduled chunks playing until a newer turn arrives', async () => {
    const manager = new AudioPlaybackManager();
    await manager.unlock();
    const ctx = FakeAudioContext.instances[0];
    const base = ctx.sources.length;

    manager.enqueuePcm16(3, 24000, PCM);
    manager.enqueuePcm16(3, 24000, PCM);
    const first = ctx.sources[base];
    const second = ctx.sources[base + 1];
    expect(first.stopped).toBe(false);
    expect(second.stopped).toBe(false);

    manager.enqueuePcm16(4, 24000, PCM);
    expect(first.stopped).toBe(true);
    expect(second.stopped).toBe(true);
  });
});
