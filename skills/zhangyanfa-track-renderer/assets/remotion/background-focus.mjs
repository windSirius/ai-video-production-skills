// frame/start/end use the same clock. end is exclusive. radius is in 1920-wide design pixels.
export function backgroundFocus(frame, {start, end, fps=60, radius=8, dim=0.12, fadeSeconds=0.3}) {
  if (![frame,start,end,fps,radius,dim,fadeSeconds].every(Number.isFinite) || end<=start || fps<=0 || radius<0 || dim<0 || dim>1 || fadeSeconds<0) throw new Error('Invalid background focus range');
  if (frame<start || frame>=end) return {strength:0, blurPx:0, dimOpacity:0, overscan:1};
  const n=end-start, fade=Math.min(Math.round(fadeSeconds*fps),Math.floor((n-1)/2));
  const smooth=x=>{const t=Math.max(0,Math.min(1,x));return t*t*(3-2*t)};
  const strength=fade<1?1:smooth((frame-start)/fade)*smooth((end-1-frame)/fade);
  return {strength,blurPx:radius*strength,dimOpacity:dim*strength,overscan:1+0.025*strength};
}
