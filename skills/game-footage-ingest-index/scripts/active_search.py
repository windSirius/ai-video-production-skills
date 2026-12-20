"""Read only active manifests; old corpora and quarantine are never fallback inputs."""
import argparse,collections,hashlib,json,math,re,time
from pathlib import Path

def grams(s):
 s=re.sub(r'[^\w]','',s.lower());return [s[i:i+2] for i in range(len(s)-1)]
class Index:
 def __init__(self,rows,fields=('subject','action','ocr_text')):
  self.rows=rows;self.postings=collections.defaultdict(list);self.length=[]
  for i,r in enumerate(rows):
   words=grams(' '.join(str(r.get(f,'')) for f in fields));self.length.append(len(words))
   for w,count in collections.Counter(words).items():self.postings[w].append((i,count))
  self.avg=sum(self.length)/len(rows) or 1
 def scores(self,text):
  scores=[0.]*len(self.rows)
  for word in sorted(set(grams(text))):
   matches=self.postings.get(word,[]);idf=math.log(1+(len(self.rows)-len(matches)+.5)/(len(matches)+.5))
   for i,f in matches:scores[i]+=idf*f*2.2/(f+1.2*(.25+.75*self.length[i]/self.avg))
  return scores
 def search(self,text,k=3):
  scores=self.scores(text);return [dict(self.rows[i],score=scores[i]) for i in sorted(range(len(scores)),key=lambda i:(-scores[i],i))[:k]]
def load_manifest(path):
 m=json.loads(Path(path).read_text());p=Path(m['index_path']);data=p.read_bytes()
 if hashlib.sha256(data).hexdigest()!=m['index_sha256']:raise ValueError('Active index hash mismatch: rebuild pointer, do not fall back to old labels')
 return Index(json.loads(data),m['search_fields']),m
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--manifest',required=True);p.add_argument('--query',required=True);p.add_argument('--k',type=int,default=3);a=p.parse_args();i,m=load_manifest(a.manifest)
 print(json.dumps({'revision':m['revision'],'index_sha256':m['index_sha256'],'results':i.search(a.query,a.k),'note':'Candidate labels are hints, not current-use approval'},ensure_ascii=False,indent=2))
