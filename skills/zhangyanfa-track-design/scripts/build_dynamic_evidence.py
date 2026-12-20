#!/usr/bin/env python3
"""Build a source-coordinate-driven Foxjiu evidence subcomposition. Local R&D tool."""
import argparse, hashlib, html, importlib.util, json, math, re, shutil
from pathlib import Path
from PIL import Image, ImageFont

def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def require(test, message):
    if not test: raise ValueError(message)

def build(config, output, style_path, font_path, gsap_path, checker_path):
    dependency_paths = {'style': Path(style_path).expanduser().resolve(),
                        'font': Path(font_path).expanduser().resolve(),
                        'gsap': Path(gsap_path).expanduser().resolve(),
                        'checker': Path(checker_path).expanduser().resolve()}
    for role, path in dependency_paths.items():
        require(path.is_file() and path.stat().st_size > 0,
                f'{role} dependency must be a readable non-empty local file: {path}')
    style_path, font_path = dependency_paths['style'], dependency_paths['font']
    gsap_path, checker_path = dependency_paths['gsap'], dependency_paths['checker']
    c=json.loads(Path(config).read_text());style=json.loads(Path(style_path).read_text())
    require(c.get('background','transparent') in ['transparent','green'],
            'background must be transparent or green')
    require(re.fullmatch(r'[a-z][a-z0-9_-]*',c['id']) is not None,'id must be a CSS-safe lowercase identifier')
    fps=c.get('fps',30);frames=c['duration_frames'];width,height=c.get('canvas',[1280,720])
    require(fps in [24,25,30,50,60] and isinstance(frames,int) and frames>0,'Use positive integer duration_frames and a supported fps')
    require(width*1440==height*2560 and width in [1280,2560],'This component supports 720p or 2K 16:9')
    require(c['layout'] in ['B_native','B_transcription','B_portrait'],'Choose an existing B-card layout')
    require(digest(font_path)==style['font']['sha256'],'Font hash differs from the approved style')
    source=Path(c['source']['path']).expanduser().resolve()
    require(source.exists(),'Source screenshot does not exist')
    require(digest(source)==c['source']['sha256'],'Source screenshot hash mismatch')
    image=Image.open(source);iw,ih=image.size;crop=c['crop_xyxy'];x0,y0,x1,y1=crop
    require(all(isinstance(v,int) for v in crop) and 0<=x0<x1<=iw and 0<=y0<y1<=ih,'crop_xyxy must be an in-bounds integer rectangle')
    ratio=width/2560;g={k:v*ratio for k,v in style['geometry'][c['layout']].items()}
    # Positions are based on the approved 720p-equivalent frame and scale uniformly.
    s=width/1280;qx,qy,qw,qh=24*s,61*s,g['width']-48*s,g['height']-152*s
    cw,ch=x1-x0,y1-y0;scale=min((qw-16*s)/cw,(qh-22*s)/ch)
    ix,iy=qx+(qw-cw*scale)/2,qy+(qh-6*s-ch*scale)/2
    line_px=c['source_line_height_px']*scale
    require(line_px>=c.get('min_readable_line_px_at_720',30)*s,
            f'Primary quote line renders at {line_px/s:.1f}px at 720p; tighten crop or split the quote')
    texts=[c['title'],c.get('meaning',''),c['source_label']]
    spec=importlib.util.spec_from_file_location('fox_card_checker',checker_path);checker=importlib.util.module_from_spec(spec);spec.loader.exec_module(checker)
    points=checker.font_codepoints(font_path);missing=sorted({z for t in texts for z in t if not z.isspace() and ord(z) not in points})
    require(not missing,'Missing glyphs in approved font: '+''.join(missing))
    sizes=[style['typography'][k]*ratio for k in ['B_title_px','B_body_px','B_source_px']]
    for text,size,name in zip(texts,sizes,['title','meaning','source_label']):
        font=ImageFont.truetype(str(font_path),round(size));require(font.getlength(text)<=g['width']-48*s,f'{name} overflows; shorten or split without shrinking below the style')
    projected=[]
    for i,h in enumerate(c.get('highlights',[])):
        a,b,z,d=h['source_xyxy'];start,end=h['start_frame'],h['end_frame'];reveal=h.get('reveal_frames',8)
        require(all(isinstance(v,(int,float)) and math.isfinite(v) for v in [a,b,z,d]),'Highlight coordinates must be finite')
        require(x0<=a<z<=x1 and y0<=b<d<=y1,'Highlight lies outside the source crop')
        require(all(isinstance(v,int) for v in [start,end,reveal]) and 0<=start<end<=frames and 0<=reveal<=end-start,'Highlight timing must be an in-range integer-frame window')
        projected.append({'id':f'h{i}','x':ix+(a-x0)*scale,'y':iy+(d-y0)*scale+2*s,'width':(z-a)*scale,'height':3*s,'start_frame':start,'end_frame':end,'reveal_frames':reveal,'source_xyxy':h['source_xyxy']})
    out=Path(output).resolve();assets=out/'assets';comps=out/'compositions';assets.mkdir(parents=True,exist_ok=True);comps.mkdir(exist_ok=True)
    image.crop(crop).save(assets/'quote.png');shutil.copy2(source,assets/'source-full.png')
    for src,name in [(font_path,'font.otf'),(gsap_path,'gsap.min.js')]:
        dest=assets/name
        if dest.exists() or dest.is_symlink():dest.unlink()
        dest.symlink_to(Path(src).expanduser().resolve())
    pal=style['palette'];e=html.escape;cid=c['id'];duration=frames/fps
    rgba=f"rgba({int(pal['panel'][1:3],16)},{int(pal['panel'][3:5],16)},{int(pal['panel'][5:7],16)},{pal['panel_alpha']/255})"
    source_y=g['height']-35*s;meaning_y=g['height']-77*s
    css=f'''@font-face{{font-family:Fox;src:url('assets/font.otf')}}
#root{{position:absolute;inset:0;width:100%;height:100%;font-family:Fox;color:{pal['text']}}}
.card{{position:absolute;left:{g['x']}px;top:{g['y']}px;width:{g['width']}px;height:{g['height']}px;background:{rgba};border:{style['drawing']['border_px']*ratio}px solid {pal['line']};border-radius:{style['drawing']['corner_radius']*ratio}px;box-sizing:border-box;overflow:hidden}}
.title,.meaning,.source{{position:absolute;left:{24*s}px;white-space:nowrap;margin:0;line-height:1.1}}
.title{{top:{17*s}px;font-size:{sizes[0]}px;color:{pal['title']}}}.meaning{{top:{meaning_y}px;font-size:{sizes[1]}px}}.source{{top:{source_y}px;font-size:{sizes[2]}px;color:{pal['source']}}}
.paper{{position:absolute;left:{qx}px;top:{qy}px;width:{qw}px;height:{qh}px;background:white}}
.quote{{position:absolute;left:{ix}px;top:{iy}px;width:{cw*scale}px;height:{ch*scale}px}}
.mark{{position:absolute;transform-origin:left center;background:{pal['accent']};opacity:0}}
'''
    marks=''.join(f'<div class="mark" id="{h["id"]}" style="left:{h["x"]}px;top:{h["y"]}px;width:{h["width"]}px;height:{h["height"]}px"></div>' for h in projected)
    body=f'<div class="card"><div class="title">{e(c["title"])}</div><div class="paper"></div><img class="quote" src="assets/quote.png" alt="原文截图局部"><div class="meaning">{e(c.get("meaning",""))}</div><div class="source">{e(c["source_label"])}</div>{marks}</div>'
    js='const tl=gsap.timeline({paused:true});'
    for h in projected:
        start=h['start_frame']/fps;end=h['end_frame']/fps;dur=h['reveal_frames']/fps;sel='#'+h['id']
        js+=f"tl.set('{sel}',{{opacity:1,scaleX:0}},{start!r});tl.to('{sel}',{{scaleX:1,duration:{dur!r},ease:'power2.out'}},{start!r});tl.set('{sel}',{{opacity:0.25}},{end!r});"
    js+=f"window.__timelines['{cid}']=tl;"
    child=f'<!doctype html><html><body><template><style>{css}</style><div id="root" data-composition-id="{cid}" data-width="{width}" data-height="{height}" data-duration="{duration!r}">{body}</div><script>{js}</script></template></body></html>'
    (comps/f'{cid}.html').write_text(child)
    bg='transparent' if c.get('background','transparent')=='transparent' else '#00ff00'
    root=f'''<!doctype html><html><head><meta charset="UTF-8"><script src="assets/gsap.min.js"></script><style>*{{box-sizing:border-box;margin:0}}html,body{{width:{width}px;height:{height}px;overflow:hidden;background:{bg}}}#root{{position:relative;width:100%;height:100%;background:{bg}}}</style></head><body><div id="root" data-composition-id="main" data-width="{width}" data-height="{height}" data-duration="{duration!r}" data-fps="{fps}"><div id="{cid}" data-composition-id="{cid}" data-composition-src="compositions/{cid}.html" data-start="0" data-duration="{duration!r}" data-track-index="1" data-width="{width}" data-height="{height}"></div></div><script>window.__timelines['main']=gsap.timeline({{paused:true}});</script></body></html>'''
    (out/'index.html').write_text(root)
    (out/'hyperframes.json').write_text(json.dumps({'$schema':'https://hyperframes.heygen.com/schema/hyperframes.json','media':{'autoProxy':False},'authoringSkill':'general-video'},indent=2))
    (out/'package.json').write_text(json.dumps({'name':cid,'private':True,'type':'module','scripts':{'check':'npx --yes hyperframes@0.8.79 check','render':'npx --yes hyperframes@0.8.79 render'}},indent=2))
    receipt={'config_sha256':digest(config),'source':{'path':str(source),'sha256':digest(source)},'style_sha256':digest(style_path),'font_sha256':digest(font_path),'canvas':[width,height],'geometry':g,'fps':fps,'duration_frames':frames,'crop_xyxy':crop,'contain':{'scale':scale,'image_xywh':[ix,iy,cw*scale,ch*scale]},'source_line_rendered_px':line_px,'projected_highlights':projected,'background':bg,'claim':'generated experiment; not a production approval','font_distribution':'font is linked locally; do not redistribute it'}
    receipt['builder_sha256'] = digest(__file__)
    receipt['dependencies'] = {role: {'path': str(path), 'sha256': digest(path)}
                               for role, path in dependency_paths.items()}
    (out/'component_receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2));shutil.copy2(config,out/'input.json');print(json.dumps({'output':str(out),'status':'built','line_px':line_px},ensure_ascii=False))
    return receipt

if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('config',type=Path);a.add_argument('output',type=Path);a.add_argument('--style',type=Path,default=Path(__file__).resolve().parents[1]/'assets/foxjiu-evidence-card-v1.json');a.add_argument('--font',type=Path,default=Path.home()/'Library/Fonts/WenYue_XinQingNianTi_J-W8.otf');a.add_argument('--gsap',type=Path,required=True);a.add_argument('--checker',type=Path,default=Path(__file__).resolve().parents[1]/'scripts/render_evidence_cards.py');args=a.parse_args();build(args.config,args.output,args.style,args.font,args.gsap,args.checker)
