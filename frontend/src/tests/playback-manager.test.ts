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

const PCM = new Uint8Array([0, 0]);

describe('AudioPlaybackManager turn guard', () => {
  beforeEach(() => {
    FakeAudioContext.instances = [];
    vi.stubGlobal('AudioContext', FakeAudioContext);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('accepts the next server turn after repeated interrupt blocks', async () => {
    const manager = new AudioPlaybackManager();
    await manager.unlock();
    const ctx = FakeAudioContext.instances[0];
    const base = ctx.sources.length;

    manager.enqueuePcm16(2, 24000, PCM);
    expect(ctx.sources.length).toBe(base + 1);

    // Local interrupt, server ack, and the next send each block through turn 2.
    manager.stopImmediate();
    manager.blockTurnsUpTo(2);
    manager.stopImmediate();
    manager.blockTurnsUpTo(2);
    manager.stopImmediate();
    manager.blockTurnsUpTo(2);

    // Interrupt bumped the server turn id once more before the new turn.
    manager.enqueuePcm16(4, 24000, PCM);
    expect(ctx.sources.length).toBe(base + 2);

    // Late frames from interrupted turns stay dropped.
    manager.enqueuePcm16(2, 24000, PCM);
    manager.enqueuePcm16(3, 24000, PCM);
    expect(ctx.sources.length).toBe(base + 2);

    // Further chunks of the current turn still play.
    manager.enqueuePcm16(4, 24000, PCM);
    expect(ctx.sources.length).toBe(base + 3);
  });

  it('remains lossless for consecutive turns without interrupts', async () => {
    const manager = new AudioPlaybackManager();
    await manager.unlock();
    const ctx = FakeAudioContext.instances[0];
    const base = ctx.sources.length;

    for (const turnId of [1, 2, 3]) {
      manager.stopImmediate();
      manager.blockTurnsUpTo(turnId - 1);
      manager.enqueuePcm16(turnId, 24000, PCM);
    }
    expect(ctx.sources.length).toBe(base + 3);
  });

  it('resets the guard for a new websocket session', async () => {
    const manager = new AudioPlaybackManager();
    await manager.unlock();
    const ctx = FakeAudioContext.instances[0];
    const base = ctx.sources.length;

    manager.blockTurnsUpTo(9);
    manager.enqueuePcm16(10, 24000, PCM);
    manager.enqueuePcm16(1, 24000, PCM);
    expect(ctx.sources.length).toBe(base + 1);

    manager.resetTurnGuard();
    manager.enqueuePcm16(1, 24000, PCM);
    expect(ctx.sources.length).toBe(base + 2);
  });

  it('stops active sources immediately', async () => {
    const manager = new AudioPlaybackManager();
    await manager.unlock();
    const ctx = FakeAudioContext.instances[0];
    manager.enqueuePcm16(1, 24000, PCM);
    const active = ctx.sources[ctx.sources.length - 1];
    manager.stopImmediate();
    expect(active.stopped).toBe(true);
  });
});
