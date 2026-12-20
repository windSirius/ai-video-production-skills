import React from 'react';
import {captionOpacity} from './fade-timing.mjs';

// Host loads the approved font and supplies approved display text.
// Character offsets use JavaScript string indexes; never search ambiguous repeated phrases.
type Props = {
  frame: number; startFrame: number; endFrame: number; fps: number;
  text: string; redStart: number; redEnd: number;
  width: number; height: number; fontFamily: string;
  fitScale?: number; centerYRatio?: number;
};
export const FadeEmphasis: React.FC<Props> = (p) => {
  if (p.redStart < 0 || p.redEnd > p.text.length || p.redStart >= p.redEnd)
    throw new Error('Invalid source-text highlight range');
  if (p.frame < p.startFrame || p.frame >= p.endFrame) return null;
  const scale = Math.min(p.width / 1920, p.height / 1080) * (p.fitScale ?? 1);
  return <div data-caption-instance="single" style={{
    position:'absolute',left:0,width:'100%',top:`${100*(p.centerYRatio ?? 508/1080)}%`,
    transform:'translateY(-50%)',display:'flex',justifyContent:'center',alignItems:'center',
    whiteSpace:'nowrap',fontFamily:p.fontFamily,fontSize:76*scale,lineHeight:1.3,
    WebkitTextStroke:Math.max(1,6*scale)+'px #080a10',paintOrder:'stroke fill',
    color:'#fffaf3',textShadow:'0 3px 10px #000b,0 1px 3px #000',
    opacity:captionOpacity(p.frame,p.startFrame,p.endFrame,p.fps),pointerEvents:'none',
  }}><span>{p.text.slice(0,p.redStart)}</span><span style={{
    fontSize:108*scale,color:'#ff465e',marginLeft:14*scale,
  }}>{p.text.slice(p.redStart,p.redEnd)}</span><span>{p.text.slice(p.redEnd)}</span></div>;
};
