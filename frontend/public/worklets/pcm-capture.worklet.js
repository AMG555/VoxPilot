class PcmCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.targetRate = 16000;
    this.frameSize = 512;
    this.pending = new Float32Array(0);
  }

  resample(input, inRate, outRate) {
    if (inRate === outRate) return input;
    const ratio = inRate / outRate;
    const outLen = Math.max(1, Math.floor(input.length / ratio));
    const out = new Float32Array(outLen);
    for (let i = 0; i < outLen; i++) {
      const pos = i * ratio;
      const idx = Math.floor(pos);
      const frac = pos - idx;
      const a = input[idx] ?? 0;
      const b = input[Math.min(idx + 1, input.length - 1)] ?? a;
      out[i] = a + (b - a) * frac;
    }
    return out;
  }

  process(inputs) {
    const channel = inputs[0]?.[0];
    if (!channel || channel.length === 0) return true;

    const downsampled = this.resample(channel, sampleRate, this.targetRate);
    const merged = new Float32Array(this.pending.length + downsampled.length);
    merged.set(this.pending, 0);
    merged.set(downsampled, this.pending.length);

    let offset = 0;
    while (offset + this.frameSize <= merged.length) {
      const slice = merged.subarray(offset, offset + this.frameSize);
      const pcm16 = new Int16Array(this.frameSize);
      let energy = 0;
      for (let i = 0; i < this.frameSize; i++) {
        const s = Math.max(-1, Math.min(1, slice[i]));
        energy += s * s;
        pcm16[i] = s < 0 ? s * 32768 : s * 32767;
      }
      const rms = Math.sqrt(energy / this.frameSize);
      this.port.postMessage({ pcm16: pcm16.buffer, rms }, [pcm16.buffer]);
      offset += this.frameSize;
    }

    this.pending = merged.slice(offset);
    return true;
  }
}

registerProcessor('pcm-capture-processor', PcmCaptureProcessor);
