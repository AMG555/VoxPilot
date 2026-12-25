import { useEffect, useRef } from 'react';
import type { VoiceCallStatus } from '../../types/voxpilot';

interface Props {
  status: VoiceCallStatus;
  micLevel: number;
  speakerLevel: number;
}

export function FluidOrbCanvas({ status, micLevel, speakerLevel }: Props) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const stateRef = useRef({ status, micLevel, speakerLevel });
  stateRef.current = { status, micLevel, speakerLevel };

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const reducedMotion =
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
    let rafId = 0;
    let smoothedLevel = 0;

    const draw = (timeMs: number) => {
      if (document.hidden && !reducedMotion) {
        rafId = window.requestAnimationFrame(draw);
        return;
      }
      const { status: st, micLevel: mic, speakerLevel: spk } = stateRef.current;
      const dpr = window.devicePixelRatio || 1;
      const size = 280;
      if (canvas.width !== size * dpr) {
        canvas.width = size * dpr;
        canvas.height = size * dpr;
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, size, size);

      const targetLevel = st === 'speaking' ? spk : st === 'listening' ? mic : 0.08;
      smoothedLevel = smoothedLevel * 0.8 + targetLevel * 0.2;

      const cx = size / 2;
      const cy = size / 2;
      const t = reducedMotion ? 0 : timeMs * 0.001;
      const baseRadius = 76 + smoothedLevel * 18;

      // Ambient halo
      const halo = ctx.createRadialGradient(cx, cy, baseRadius * 0.35, cx, cy, baseRadius * 1.65);
      if (st === 'searching') {
        halo.addColorStop(0, 'rgba(56, 189, 248, 0.38)');
        halo.addColorStop(1, 'rgba(56, 189, 248, 0)');
      } else if (st === 'thinking' || st === 'transcribing') {
        halo.addColorStop(0, 'rgba(148, 163, 184, 0.32)');
        halo.addColorStop(1, 'rgba(148, 163, 184, 0)');
      } else {
        halo.addColorStop(0, 'rgba(56, 189, 248, 0.44)');
        halo.addColorStop(1, 'rgba(14, 165, 233, 0)');
      }
      ctx.fillStyle = halo;
      ctx.beginPath();
      ctx.arc(cx, cy, baseRadius * 1.65, 0, Math.PI * 2);
      ctx.fill();

      // Fluid organic ring
      const points = 64;
      const waveAmp =
        st === 'speaking'
          ? 6 + smoothedLevel * 14
          : st === 'listening'
            ? 2 + smoothedLevel * 9
            : st === 'thinking' || st === 'searching'
              ? 3.5
              : 1.5;

      ctx.beginPath();
      for (let i = 0; i <= points; i++) {
        const angle = (i / points) * Math.PI * 2;
        const speed = st === 'thinking' || st === 'searching' ? 3.2 : 2.1;
        const harmonic =
          Math.sin(angle * 3 + t * speed) * waveAmp * 0.6 +
          Math.cos(angle * 5 - t * (speed * 1.3)) * waveAmp * 0.4;
        const r = baseRadius + harmonic;
        const x = cx + Math.cos(angle) * r;
        const y = cy + Math.sin(angle) * r;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.closePath();

      const grad = ctx.createRadialGradient(
        cx - baseRadius * 0.3,
        cy - baseRadius * 0.3,
        10,
        cx,
        cy,
        baseRadius + waveAmp,
      );
      if (st === 'thinking' || st === 'transcribing') {
        grad.addColorStop(0, '#f1f5f9');
        grad.addColorStop(0.55, '#64748b');
        grad.addColorStop(1, '#1e293b');
      } else {
        grad.addColorStop(0, '#e0f2fe');
        grad.addColorStop(0.5, '#38bdf8');
        grad.addColorStop(1, '#0369a1');
      }
      ctx.fillStyle = grad;
      ctx.fill();

      // Search radar sweep ring
      if (st === 'searching') {
        ctx.strokeStyle = 'rgba(186, 230, 253, 0.75)';
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(cx, cy, baseRadius + 16, t * 3.5, t * 3.5 + Math.PI * 0.85);
        ctx.stroke();
      }

      if (!reducedMotion) {
        rafId = window.requestAnimationFrame(draw);
      }
    };

    const onVisibility = () => {
      if (reducedMotion && !document.hidden) {
        draw(0);
      }
    };

    if (reducedMotion) {
      draw(0);
      document.addEventListener('visibilitychange', onVisibility);
    } else {
      rafId = window.requestAnimationFrame(draw);
    }
    return () => {
      if (rafId) window.cancelAnimationFrame(rafId);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      className="h-[280px] w-[280px]"
      aria-hidden="true"
    />
  );
}
