/** Synthesized Stark HUD sound effects using Web Audio API (no external audio assets needed). */

let sharedCtx = null;

function getCtx() {
  if (typeof window === 'undefined') return null;
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  if (!AudioCtx) return null;
  if (!sharedCtx) {
    sharedCtx = new AudioCtx();
  }
  if (sharedCtx.state === 'suspended') {
    sharedCtx.resume().catch(() => {});
  }
  return sharedCtx;
}

function playTone(ctx, freq, startOffset, duration, volume = 0.04, type = 'sine') {
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(freq, ctx.currentTime + startOffset);
  gain.gain.setValueAtTime(0.0001, ctx.currentTime + startOffset);
  gain.gain.exponentialRampToValueAtTime(volume, ctx.currentTime + startOffset + 0.015);
  gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + startOffset + duration);
  osc.connect(gain);
  gain.connect(ctx.destination);
  osc.start(ctx.currentTime + startOffset);
  osc.stop(ctx.currentTime + startOffset + duration + 0.02);
}

export function playHudChime(kind = 'ack', enabled = true) {
  if (!enabled) return;
  try {
    const ctx = getCtx();
    if (!ctx) return;
    if (kind === 'send') {
      playTone(ctx, 640, 0, 0.07, 0.035, 'triangle');
      playTone(ctx, 960, 0.05, 0.08, 0.03, 'sine');
    } else if (kind === 'ack') {
      playTone(ctx, 520, 0, 0.06, 0.03, 'sine');
      playTone(ctx, 780, 0.05, 0.09, 0.035, 'sine');
      playTone(ctx, 1040, 0.11, 0.12, 0.025, 'sine');
    } else if (kind === 'boot') {
      playTone(ctx, 320, 0, 0.1, 0.03, 'sine');
      playTone(ctx, 480, 0.08, 0.1, 0.03, 'sine');
      playTone(ctx, 640, 0.16, 0.14, 0.035, 'triangle');
      playTone(ctx, 960, 0.25, 0.18, 0.03, 'sine');
    } else if (kind === 'warn') {
      playTone(ctx, 260, 0, 0.14, 0.04, 'sawtooth');
      playTone(ctx, 210, 0.15, 0.16, 0.035, 'sawtooth');
    }
  } catch {
    // ignore browser audio context blocks
  }
}
