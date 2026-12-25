import type { EphemeralFrame, LiveFrameSource } from '../types/voxpilot';

export const MAX_LIVE_FRAME_SIDE = 1280;
export const PREVIEW_FRAME_SIDE = 320;
export const DIFF_SAMPLE_INTERVAL_MS = 2500;
export const DIFF_THRESHOLD = 0.06;

export interface CapturedLiveFrame {
  frame: EphemeralFrame;
  previewUrl: string;
  changed: boolean;
}

export function supportsScreenShare(): boolean {
  return (
    typeof navigator !== 'undefined' &&
    typeof navigator.mediaDevices?.getDisplayMedia === 'function'
  );
}

export function supportsLiveCamera(): boolean {
  return (
    typeof navigator !== 'undefined' &&
    typeof navigator.mediaDevices?.getUserMedia === 'function'
  );
}

/** Mean absolute normalized luma delta between two equal-length grayscale buffers. */
export function computeLumaDelta(prev: Uint8ClampedArray | null, next: Uint8ClampedArray): number {
  if (!prev || prev.length !== next.length || next.length === 0) return 1;
  let total = 0;
  for (let i = 0; i < next.length; i += 1) {
    total += Math.abs(next[i] - prev[i]);
  }
  return total / (next.length * 255);
}

function estimateBytes(base64: string): number {
  const compact = base64.replace(/\s/g, '');
  const padding = compact.endsWith('==') ? 2 : compact.endsWith('=') ? 1 : 0;
  return Math.max(0, Math.floor((compact.length * 3) / 4) - padding);
}

function stripDataPrefix(dataUrl: string): string {
  const comma = dataUrl.indexOf(',');
  return comma >= 0 ? dataUrl.slice(comma + 1) : dataUrl;
}

/** Manages ephemeral screen/camera MediaStreams outside Redux state. */
export class LiveCaptureManager {
  private stream: MediaStream | null = null;
  private video: HTMLVideoElement | null = null;
  private timer: number | null = null;
  private source: LiveFrameSource | null = null;
  private paused = false;
  private prevLuma: Uint8ClampedArray | null = null;
  private latestFrame: EphemeralFrame | null = null;
  private onFrameCb: ((captured: CapturedLiveFrame) => void) | null = null;
  private onEndedCb: (() => void) | null = null;

  get isActive(): boolean {
    return this.stream !== null;
  }

  get currentSource(): LiveFrameSource | null {
    return this.source;
  }

  get currentFrame(): EphemeralFrame | null {
    return this.latestFrame;
  }

  setPaused(paused: boolean): void {
    this.paused = paused;
  }

  async start(
    source: LiveFrameSource,
    opts: {
      onFrame: (captured: CapturedLiveFrame) => void;
      onEnded: () => void;
    },
  ): Promise<void> {
    this.stop();
    if (source === 'screen' && !supportsScreenShare()) {
      throw new Error('Screen sharing is not supported in this browser.');
    }
    if (source === 'camera' && !supportsLiveCamera()) {
      throw new Error('Camera capture is not supported in this browser.');
    }

    const stream =
      source === 'screen'
        ? await navigator.mediaDevices.getDisplayMedia({
            video: {
              frameRate: { ideal: 2, max: 5 },
              width: { ideal: 1280 },
            },
            audio: false,
          })
        : await navigator.mediaDevices.getUserMedia({
            video: {
              facingMode: 'environment',
              width: { ideal: 1280 },
              frameRate: { ideal: 2, max: 5 },
            },
            audio: false,
          });

    this.stream = stream;
    this.source = source;
    this.paused = false;
    this.prevLuma = null;
    this.onFrameCb = opts.onFrame;
    this.onEndedCb = opts.onEnded;

    const track = stream.getVideoTracks()[0];
    if (track) {
      track.addEventListener('ended', () => {
        if (this.stream === stream) {
          this.stop();
          opts.onEnded();
        }
      });
    }

    const video = document.createElement('video');
    video.srcObject = stream;
    video.muted = true;
    video.playsInline = true;
    this.video = video;
    await video.play().catch(() => {
      /* Track may still render on drawImage once ready. */
    });

    // Capture immediately so first turn has fresh visual context.
    this.captureNow(true);
    this.timer = window.setInterval(() => {
      if (!this.paused) {
        this.captureNow(false);
      }
    }, DIFF_SAMPLE_INTERVAL_MS);
  }

  captureNow(force = false): CapturedLiveFrame | null {
    if (!this.video || !this.source) return null;
    const vw = this.video.videoWidth || 0;
    const vh = this.video.videoHeight || 0;
    if (vw === 0 || vh === 0) return null;

    // 16x16 luma signature for low-cost change detection.
    const diffCanvas = document.createElement('canvas');
    diffCanvas.width = 16;
    diffCanvas.height = 16;
    const diffCtx = diffCanvas.getContext('2d');
    let changed = force;
    if (diffCtx) {
      diffCtx.drawImage(this.video, 0, 0, 16, 16);
      const rgba = diffCtx.getImageData(0, 0, 16, 16).data;
      const luma = new Uint8ClampedArray(256);
      for (let i = 0; i < 256; i += 1) {
        const off = i * 4;
        luma[i] = Math.round(rgba[off] * 0.299 + rgba[off + 1] * 0.587 + rgba[off + 2] * 0.114);
      }
      const delta = computeLumaDelta(this.prevLuma, luma);
      changed = force || delta >= DIFF_THRESHOLD;
      if (changed) {
        this.prevLuma = luma;
      }
    }

    if (!changed && !force) return null;

    const maxSide = Math.max(vw, vh);
    const scale = Math.min(1, MAX_LIVE_FRAME_SIDE / maxSide);
    const tw = Math.max(1, Math.round(vw * scale));
    const th = Math.max(1, Math.round(vh * scale));
    const canvas = document.createElement('canvas');
    canvas.width = tw;
    canvas.height = th;
    const ctx = canvas.getContext('2d');
    if (!ctx) return null;
    ctx.drawImage(this.video, 0, 0, tw, th);
    const fullUrl = canvas.toDataURL('image/jpeg', 0.78);
    const base64 = stripDataPrefix(fullUrl);
    const frame: EphemeralFrame = {
      source: this.source,
      media_type: 'image/jpeg',
      data_base64: base64,
      size_bytes: estimateBytes(base64),
    };
    this.latestFrame = frame;

    const pScale = Math.min(1, PREVIEW_FRAME_SIDE / maxSide);
    const pCanvas = document.createElement('canvas');
    pCanvas.width = Math.max(1, Math.round(vw * pScale));
    pCanvas.height = Math.max(1, Math.round(vh * pScale));
    const pCtx = pCanvas.getContext('2d');
    const previewUrl = pCtx
      ? (pCtx.drawImage(this.video, 0, 0, pCanvas.width, pCanvas.height),
        pCanvas.toDataURL('image/jpeg', 0.65))
      : fullUrl;

    const captured: CapturedLiveFrame = { frame, previewUrl, changed: !force };
    this.onFrameCb?.(captured);
    return captured;
  }

  stop(): void {
    if (this.timer !== null) {
      window.clearInterval(this.timer);
      this.timer = null;
    }
    if (this.stream) {
      for (const track of this.stream.getTracks()) {
        track.stop();
      }
      this.stream = null;
    }
    if (this.video) {
      this.video.srcObject = null;
      this.video = null;
    }
    this.source = null;
    this.paused = false;
    this.prevLuma = null;
    this.latestFrame = null;
    this.onFrameCb = null;
    this.onEndedCb = null;
  }

  notifyEnded(): void {
    this.onEndedCb?.();
  }
}
