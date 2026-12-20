// Frame inputs use the same integer clock as the frozen subtitle contract.
export function fadeFrames(duration, fps) {
  if (!Number.isInteger(duration) || duration < 1 || !(fps > 0)) throw new Error('Invalid duration/fps');
  return duration < Math.ceil(0.6 * fps) ? 0 : Math.min(Math.round(0.75 * fps), Math.floor(duration * 0.4));
}
export function captionOpacity(frame, start, end, fps) {
  const n = fadeFrames(end - start, fps);
  if (frame < start || frame >= end) return 0;
  if (n === 0) return 1;
  const t = Math.max(0, Math.min(1, (frame - start) / n));
  return t * t * (3 - 2 * t);
}
