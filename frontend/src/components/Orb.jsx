import { useEffect, useRef } from 'react';

function createSpherePoints(count = 110, radius = 56) {
  const pts = [];
  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < count; i += 1) {
    const y = 1 - (i / (count - 1)) * 2;
    const r = Math.sqrt(1 - y * y);
    const theta = goldenAngle * i;
    pts.push({
      x: Math.cos(theta) * r * radius,
      y: y * radius,
      z: Math.sin(theta) * r * radius,
    });
  }
  return pts;
}

function createRingPoints(segments = 48, radius = 78, plane = 'xy') {
  const pts = [];
  for (let i = 0; i < segments; i += 1) {
    const a = (i / segments) * Math.PI * 2;
    const c = Math.cos(a) * radius;
    const s = Math.sin(a) * radius;
    if (plane === 'xy') pts.push({ x: c, y: s, z: 0 });
    else if (plane === 'xz') pts.push({ x: c, y: 0, z: s });
    else pts.push({ x: 0, y: c, z: s });
  }
  return pts;
}

function rotate3D(p, rx, ry, rz) {
  const cy = Math.cos(ry);
  const sy = Math.sin(ry);
  const x1 = p.x * cy - p.z * sy;
  const z1 = p.x * sy + p.z * cy;

  const cx = Math.cos(rx);
  const sx = Math.sin(rx);
  const y2 = p.y * cx - z1 * sx;
  const z2 = p.y * sx + z1 * cx;

  const cz = Math.cos(rz);
  const sz = Math.sin(rz);
  return {
    x: x1 * cz - y2 * sz,
    y: x1 * sz + y2 * cz,
    z: z2,
  };
}

export default function Orb({ status = 'online', isThinking = false, isListening = false, isSpeaking = false }) {
  const canvasRef = useRef(null);
  const pointerRef = useRef({ rx: 0, ry: 0 });

  const stateClass = isListening
    ? 'reactor--listening'
    : isSpeaking
      ? 'reactor--speaking'
      : isThinking
        ? 'reactor--thinking'
        : status === 'offline'
          ? 'reactor--offline'
          : 'reactor--online';

  const statusText = isListening
    ? 'AUDIO // RECEIVING'
    : isSpeaking
      ? 'VOICE // TRANSMITTING'
      : isThinking
        ? 'NEURAL // COMPUTING'
        : status === 'offline'
          ? 'CORE // OFFLINE'
          : 'ARC CORE // NOMINAL';

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const ctx = canvas.getContext('2d');
    if (!ctx) return undefined;

    const spherePts = createSpherePoints(120, 52);
    const ring1 = createRingPoints(52, 74, 'xy');
    const ring2 = createRingPoints(52, 82, 'xz');
    const ring3 = createRingPoints(48, 66, 'yz');

    let animId = 0;
    let angle = 0;

    const renderFrame = () => {
      const dpr = window.devicePixelRatio || 1;
      const size = 210;
      if (canvas.width !== size * dpr) {
        canvas.width = size * dpr;
        canvas.height = size * dpr;
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, size, size);

      const cx = size / 2;
      const cy = size / 2;
      const fov = 240;

      const speed = isThinking ? 0.045 : isSpeaking ? 0.036 : isListening ? 0.028 : status === 'offline' ? 0.004 : 0.015;
      angle += speed;

      const primaryRgb = isThinking
        ? '255, 170, 43'
        : isListening
          ? '34, 229, 154'
          : status === 'offline'
            ? '255, 92, 114'
            : '0, 229, 255';

      // Inner 3D volumetric glow
      const pulse = 30 + Math.sin(angle * 3) * 4;
      const grad = ctx.createRadialGradient(cx, cy, 2, cx, cy, pulse + 18);
      grad.addColorStop(0, `rgba(255, 255, 255, ${status === 'offline' ? 0.35 : 0.95})`);
      grad.addColorStop(0.35, `rgba(${primaryRgb}, 0.65)`);
      grad.addColorStop(1, `rgba(${primaryRgb}, 0)`);
      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.arc(cx, cy, pulse + 18, 0, Math.PI * 2);
      ctx.fill();

      // Draw 3D gyroscopic rings
      const drawRing = (pts, rx, ry, rz, rgb, lineWidth) => {
        ctx.beginPath();
        pts.forEach((pt, idx) => {
          const r = rotate3D(pt, rx, ry, rz);
          const scale = fov / (fov + r.z);
          const sx = cx + r.x * scale;
          const sy = cy + r.y * scale;
          if (idx === 0) ctx.moveTo(sx, sy);
          else ctx.lineTo(sx, sy);
        });
        ctx.closePath();
        ctx.strokeStyle = `rgba(${rgb}, 0.55)`;
        ctx.lineWidth = lineWidth;
        ctx.stroke();
      };

      const tiltX = pointerRef.current.rx;
      const tiltY = pointerRef.current.ry;

      drawRing(ring1, angle * 0.8 + tiltX, angle * 0.4 + tiltY, 0.3, primaryRgb, 1.4);
      drawRing(ring2, 0.6 + tiltX, angle * 1.1 + tiltY, angle * 0.5, '255, 170, 43', 1.2);
      drawRing(ring3, angle * 0.6 + tiltX, -angle * 0.9 + tiltY, 0.9, primaryRgb, 1.1);

      // Project & depth-sort 3D hologram sphere vertices
      const projected = spherePts
        .map((pt) => {
          const r = rotate3D(pt, angle * 0.55 + tiltX, angle * 0.9 + tiltY, angle * 0.2);
          const scale = fov / (fov + r.z);
          return {
            sx: cx + r.x * scale,
            sy: cy + r.y * scale,
            z: r.z,
            scale,
          };
        })
        .sort((a, b) => b.z - a.z);

      projected.forEach((p) => {
        const depthAlpha = Math.max(0.18, Math.min(0.98, (1 - p.z / 70) * 0.68));
        ctx.fillStyle = `rgba(${primaryRgb}, ${depthAlpha})`;
        ctx.beginPath();
        ctx.arc(p.sx, p.sy, Math.max(1.1, p.scale * 2.1), 0, Math.PI * 2);
        ctx.fill();
      });

      animId = window.requestAnimationFrame(renderFrame);
    };

    animId = window.requestAnimationFrame(renderFrame);
    return () => window.cancelAnimationFrame(animId);
  }, [status, isThinking, isListening]);

  const handleMouseMove = (event) => {
    const rect = event.currentTarget.getBoundingClientRect();
    const nx = (event.clientX - rect.left) / rect.width - 0.5;
    const ny = (event.clientY - rect.top) / rect.height - 0.5;
    pointerRef.current = { rx: ny * 1.2, ry: nx * 1.2 };
  };

  const handleMouseLeave = () => {
    pointerRef.current = { rx: 0, ry: 0 };
  };

  return (
    <div className="reactor-stage">
      <div
        className={`reactor-3d-wrap ${stateClass}`}
        onMouseMove={handleMouseMove}
        onMouseLeave={handleMouseLeave}
        aria-label={statusText}
      >
        <canvas ref={canvasRef} className="reactor-canvas" />
      </div>

      <div className="reactor-wave" aria-hidden="true">
        {Array.from({ length: 14 }).map((_, i) => (
          <span key={i} className="wave-bar" style={{ animationDelay: `${i * 0.08}s` }} />
        ))}
      </div>

      <div className="reactor-readout">
        <span className={`status-dot ${status === 'offline' ? 'status-dot--offline' : 'status-dot--online'}`} />
        <span>{statusText}</span>
      </div>
    </div>
  );
}
