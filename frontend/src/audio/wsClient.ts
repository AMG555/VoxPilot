import type {
  Attachment,
  Citation,
  ToolStatus,
  TurnMetrics,
  VoiceCallStatus,
  VoiceRoute,
} from '../types/voxpilot';

export type ServerWsEvent =
  | {
      type: 'session_ready';
      conversation_id: string;
      voice_id: string;
      rate: number;
      web_search: boolean;
      speak: boolean;
      language_directive: string;
      last_language: string;
      llm_provider_id: string | null;
      llm_model: string | null;
      resolved_llm_provider_id: string | null;
      resolved_llm_model: string | null;
    }
  | {
      type: 'config_updated';
      voice_id: string;
      rate: number;
      web_search: boolean;
      speak: boolean;
      language_directive: string;
      llm_provider_id: string | null;
      llm_model: string | null;
      resolved_llm_provider_id: string | null;
      resolved_llm_model: string | null;
    }
  | { type: 'status'; state: VoiceCallStatus; detail?: string }
  | {
      type: 'transcript';
      turn_id: number;
      message_id: string;
      role: 'user';
      text: string;
      language: string;
      language_source?: string;
      attachments?: Attachment[];
    }
  | ({ type: 'tool_event' } & ToolStatus)
  | { type: 'assistant_delta'; turn_id: number; delta: string }
  | {
      type: 'assistant_done';
      turn_id: number;
      message_id: string;
      text: string;
      language?: string;
      citations: Citation[];
    }
  | (VoiceRoute & { type: 'voice_route'; turn_id: number })
  | { type: 'audio_complete'; turn_id: number }
  | { type: 'interrupted'; turn_id: number }
  | { type: 'live_frame_ack'; source: 'screen' | 'camera'; size_bytes: number }
  | { type: 'live_frame_cleared' }
  | ({ type: 'metrics' } & TurnMetrics)
  | { type: 'notice'; level: 'info' | 'warn'; code?: string; message: string; turn_id?: number }
  | { type: 'error'; code: string; message: string; turn_id?: number }
  | { type: 'pong' };

export interface WsClientHandlers {
  onConnectionChange: (status: 'disconnected' | 'connecting' | 'connected' | 'error') => void;
  onEvent: (event: ServerWsEvent) => void;
  onAudioFrame: (turnId: number, sampleRate: number, pcmBytes: Uint8Array) => void;
}

const CLIENT_AUDIO_TAG = 0x01;
const SERVER_AUDIO_TAG = 0x02;

export function buildWsUrl(token: string): string {
  const configured = import.meta.env.VITE_WS_URL as string | undefined;
  let base: string;
  if (configured) {
    base = configured;
  } else {
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    base = `${proto}//${window.location.host}/ws`;
  }
  if (!token) return base;
  const sep = base.includes('?') ? '&' : '?';
  return `${base}${sep}token=${encodeURIComponent(token)}`;
}

export class VoxPilotWsClient {
  private ws: WebSocket | null = null;
  private seq = 0;
  private reconnectTimer: number | null = null;
  private pingTimer: number | null = null;
  private manuallyClosed = false;
  private token = '';
  private handlers: WsClientHandlers;

  constructor(handlers: WsClientHandlers) {
    this.handlers = handlers;
  }

  connect(token: string): void {
    this.token = token;
    this.manuallyClosed = false;
    this.clearTimers();
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
      this.ws.close();
    }

    this.handlers.onConnectionChange('connecting');
    const ws = new WebSocket(buildWsUrl(token));
    ws.binaryType = 'arraybuffer';

    ws.onopen = () => {
      this.handlers.onConnectionChange('connected');
      this.pingTimer = window.setInterval(() => {
        this.sendJson({ type: 'ping' });
      }, 25000);
    };

    ws.onmessage = (event: MessageEvent<string | ArrayBuffer>) => {
      if (event.data instanceof ArrayBuffer) {
        this.handleBinary(event.data);
        return;
      }
      if (typeof event.data === 'string') {
        try {
          const parsed = JSON.parse(event.data) as ServerWsEvent;
          this.handlers.onEvent(parsed);
        } catch (err) {
          console.error('Malformed WebSocket JSON frame:', err);
        }
      }
    };

    ws.onerror = () => {
      this.handlers.onConnectionChange('error');
    };

    ws.onclose = (ev) => {
      this.clearTimers();
      this.handlers.onConnectionChange('disconnected');
      if (!this.manuallyClosed && ev.code !== 4401) {
        this.reconnectTimer = window.setTimeout(() => this.connect(this.token), 2000);
      }
    };

    this.ws = ws;
  }

  disconnect(): void {
    this.manuallyClosed = true;
    this.clearTimers();
    this.ws?.close();
    this.ws = null;
  }

  sendJson(payload: Record<string, unknown>): void {
    if (this.ws?.readyState !== WebSocket.OPEN) return;
    this.ws.send(JSON.stringify(payload));
  }

  sendAudioFrame(pcm16: ArrayBuffer): void {
    if (this.ws?.readyState !== WebSocket.OPEN) return;
    const packet = new Uint8Array(5 + pcm16.byteLength);
    const view = new DataView(packet.buffer);
    view.setUint8(0, CLIENT_AUDIO_TAG);
    this.seq = (this.seq + 1) >>> 0;
    view.setUint32(1, this.seq, true);
    packet.set(new Uint8Array(pcm16), 5);
    this.ws.send(packet.buffer);
  }

  private handleBinary(buffer: ArrayBuffer): void {
    if (buffer.byteLength < 9) return;
    const view = new DataView(buffer);
    const tag = view.getUint8(0);
    if (tag !== SERVER_AUDIO_TAG) return;
    const turnId = view.getUint32(1, true);
    const sampleRate = view.getUint32(5, true);
    const pcmBytes = new Uint8Array(buffer, 9);
    this.handlers.onAudioFrame(turnId, sampleRate, pcmBytes);
  }

  private clearTimers(): void {
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.pingTimer !== null) {
      window.clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
  }
}
