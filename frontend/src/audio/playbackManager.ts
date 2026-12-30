export class AudioPlaybackManager {
  private context: AudioContext | null = null;
  private analyser: AnalyserNode | null = null;
  private activeSources = new Map<AudioBufferSourceNode, number>();
  private scheduledEnd = 0;
  private minTurnId = 0;
  private levelCallback: ((level: number) => void) | null = null;
  private meterTimer: number | null = null;

  setLevelListener(cb: ((level: number) => void) | null): void {
    this.levelCallback = cb;
  }

  async unlock(): Promise<void> {
    if (!this.context) {
      this.context = new AudioContext({ latencyHint: 'interactive' });
      this.analyser = this.context.createAnalyser();
      this.analyser.fftSize = 256;
      this.analyser.connect(this.context.destination);
    }
    if (this.context.state === 'suspended') {
      await this.context.resume();
    }
    // Play a 1-sample silent buffer inside user gesture for iOS Safari audio unlock.
    const buffer = this.context.createBuffer(1, 1, 22050);
    const src = this.context.createBufferSource();
    src.buffer = buffer;
    src.connect(this.context.destination);
    src.start(0);
    this.startMeter();
  }

  enqueuePcm16(turnId: number, sampleRate: number, pcmBytes: Uint8Array): void {
    if (!this.context || !this.analyser) return;
    // Server turn ids are authoritative and increase per turn. Drop frames at
    // or below an interrupted turn without advancing a speculative local id.
    if (turnId < this.minTurnId) return;
    // A newer turn supersedes any still-playing audio from older turns.
    this.stopTurnsBelow(turnId);
    this.minTurnId = turnId;

    const sampleCount = Math.floor(pcmBytes.byteLength / 2);
    if (sampleCount === 0) return;

    const view = new DataView(
      pcmBytes.buffer,
      pcmBytes.byteOffset,
      sampleCount * 2,
    );
    const floatData = new Float32Array(sampleCount);
    for (let i = 0; i < sampleCount; i++) {
      floatData[i] = view.getInt16(i * 2, true) / 32768.0;
    }

    const buffer = this.context.createBuffer(1, sampleCount, sampleRate);
    buffer.copyToChannel(floatData, 0);

    const src = this.context.createBufferSource();
    src.buffer = buffer;
    src.connect(this.analyser);

    const now = this.context.currentTime;
    const startAt = Math.max(now + 0.005, this.scheduledEnd);
    this.scheduledEnd = startAt + buffer.duration;

    this.activeSources.set(src, turnId);
    src.onended = () => {
      this.activeSources.delete(src);
      src.disconnect();
    };
    src.start(startAt);
  }

  private stopTurnsBelow(turnId: number): void {
    let stopped = false;
    for (const [src, srcTurn] of this.activeSources) {
      if (srcTurn >= turnId) continue;
      this.activeSources.delete(src);
      try {
        src.stop();
        src.disconnect();
      } catch {
        /* already stopped */
      }
      stopped = true;
    }
    if (stopped && this.activeSources.size === 0 && this.context) {
      this.scheduledEnd = this.context.currentTime;
    }
  }

  stopImmediate(): void {
    for (const src of this.activeSources.keys()) {
      try {
        src.stop();
        src.disconnect();
      } catch {
        /* already stopped */
      }
    }
    this.activeSources.clear();
    if (this.context) {
      this.scheduledEnd = this.context.currentTime;
    } else {
      this.scheduledEnd = 0;
    }
    this.levelCallback?.(0);
  }

  /** Reject any remaining frames for turns up to and including ``turnId``. */
  blockTurnsUpTo(turnId: number): void {
    this.minTurnId = Math.max(this.minTurnId, turnId + 1);
  }

  /** A new WebSocket session restarts server turn ids from the beginning. */
  resetTurnGuard(): void {
    this.minTurnId = 0;
  }

  dispose(): void {
    this.stopImmediate();
    if (this.meterTimer !== null) {
      window.clearInterval(this.meterTimer);
      this.meterTimer = null;
    }
    void this.context?.close().catch(() => {});
    this.context = null;
    this.analyser = null;
  }

  private startMeter(): void {
    if (this.meterTimer !== null) return;
    const data = new Uint8Array(128);
    this.meterTimer = window.setInterval(() => {
      if (!this.analyser || this.activeSources.size === 0) {
        this.levelCallback?.(0);
        return;
      }
      this.analyser.getByteTimeDomainData(data);
      let sum = 0;
      for (let i = 0; i < data.length; i++) {
        const dev = (data[i] - 128) / 128;
        sum += dev * dev;
      }
      const rms = Math.sqrt(sum / data.length);
      this.levelCallback?.(Math.min(1, rms / 0.18));
    }, 50);
  }
}
