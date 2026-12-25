export interface CaptureCallbacks {
  onFrame: (pcm16: ArrayBuffer, rms: number) => void;
  onError: (message: string) => void;
}

export class MicCaptureManager {
  private stream: MediaStream | null = null;
  private context: AudioContext | null = null;
  private sourceNode: MediaStreamAudioSourceNode | null = null;
  private workletNode: AudioWorkletNode | null = null;
  private running = false;

  get isRunning(): boolean {
    return this.running;
  }

  async start(callbacks: CaptureCallbacks): Promise<void> {
    if (this.running) return;
    if (!navigator.mediaDevices?.getUserMedia) {
      const message =
        window.location.protocol !== 'https:' && window.location.hostname !== 'localhost'
          ? 'Microphone access requires HTTPS on phones and remote hosts.'
          : 'Microphone capture is not supported in this browser.';
      callbacks.onError(message);
      throw new Error(message);
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      this.stream = stream;
      const ctx = new AudioContext();
      this.context = ctx;
      if (ctx.state === 'suspended') {
        await ctx.resume();
      }
      await ctx.audioWorklet.addModule('/worklets/pcm-capture.worklet.js');

      const source = ctx.createMediaStreamSource(stream);
      this.sourceNode = source;
      const worklet = new AudioWorkletNode(ctx, 'pcm-capture-processor');
      this.workletNode = worklet;
      worklet.port.onmessage = (event: MessageEvent<{ pcm16: ArrayBuffer; rms: number }>) => {
        if (!this.running) return;
        callbacks.onFrame(event.data.pcm16, event.data.rms);
      };

      // Connect through a zero-gain sink so WebAudio pulls frames without looping mic to speakers.
      const silentGain = ctx.createGain();
      silentGain.gain.value = 0;
      source.connect(worklet);
      worklet.connect(silentGain);
      silentGain.connect(ctx.destination);

      this.running = true;
    } catch (error) {
      const message =
        error instanceof Error ? error.message : 'Unable to start microphone capture';
      callbacks.onError(message);
      this.stop();
      throw error;
    }
  }

  stop(): void {
    this.running = false;
    this.workletNode?.disconnect();
    this.sourceNode?.disconnect();
    this.stream?.getTracks().forEach((track) => track.stop());
    void this.context?.close().catch(() => {});
    this.workletNode = null;
    this.sourceNode = null;
    this.stream = null;
    this.context = null;
  }
}
