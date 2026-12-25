"""Readable logs of the runs on the 78-fault set: one Markdown file per fault and arm, every attempt,
the model's reasoning in full, long calls and tool results shortened in the middle.

    python make_logs.py OUT ARM=RUN_ROOT [ARM=RUN_ROOT ...]
"""
import json,re,sys
from pathlib import Path
OUT=Path(sys.argv[1]); LIM=1200; USER=Path.home().name
R=dict(a.split('=',1) for a in sys.argv[2:])
def clean(s): return re.sub(r'(?i)[A-Z]:(?:\\+|/)Users(?:\\+|/)[^\\/\s"\']+','<home>',re.sub(r'(?i)/c/Users/[^/\s"\']+','<home>',s)).replace(USER,'<user>')
def short(s): return s if len(s)<=LIM else s[:LIM*2//3]+f'\n... [{len(s)-LIM} characters left out] ...\n'+s[-LIM//3:]
def fence(s):
    n=max([2]+[len(m) for m in re.findall(r'`{3,}',s)])+1; return '`'*n+'text\n'+s.rstrip()+'\n'+'`'*n
rows=[]
for arm,root in R.items():
    for p in sorted(Path(root).glob('ex-*')):
        if not re.fullmatch(r'ex-(rr|ca)-\d\d(\.lost\d)?',p.name) or p.name.endswith('-00'): continue
        fs=[f for f in p.rglob('trajectory_seed-0*.json') if 'partial' not in f.name]; fs.sort(key=lambda f:(0,int(re.search(r'attempt(\d+)',f.name)[1])) if 'attempt' in f.name else (1,0))
        if '.lost' in p.name and (p.parent/p.name.split('.')[0]).is_dir(): continue  # run again and graded
        md=[f'# {p.name}, {arm}\n']; r=None; steps=0
        if '.lost' in p.name: md.append('This run was set aside (the grade of a given-up attempt was not recorded) and is not counted in the result table.\n')
        for k,f in enumerate(fs,1):
            d=json.loads(f.read_text('utf-8')); r=d.get('reward'); steps+=d.get('n_steps') or 0
            md.append(f"## Attempt {k} of {len(fs)}: {d.get('n_steps')} steps, {round(d.get('elapsed_sec') or 0)} s, stopped by `{d.get('exit_reason')}`, hidden-test grade {d.get('reward')}\n")
            u=next((m['content'] for m in d.get('messages',[]) if m['role']=='user'),'')
            md.append('<details><summary>What the model was given</summary>\n\n'+fence(u if isinstance(u,str) else json.dumps(u,ensure_ascii=False))+'\n\n</details>\n')
            for i,s in enumerate(d['steps'],1):
                a=s['assistant']; md.append(f'### Step {i}\n')
                if a.get('reasoning_content'): md.append('**Reasoning**\n\n'+fence(a['reasoning_content'])+'\n')
                if a.get('content'): md.append('**Answer**\n\n'+fence(a['content'])+'\n')
                obs=s.get('observations') or []
                for j,c in enumerate(a.get('tool_calls') or []):
                    fn=c['function']; md.append(f"**Call** `{fn['name']}`\n\n"+fence(short(fn['arguments'] if isinstance(fn['arguments'],str) else json.dumps(fn['arguments'],ensure_ascii=False)))+'\n')
                    if j<len(obs): md.append('**Result**\n\n'+fence(short(str(obs[j].get('observation'))))+'\n')
        t=clean('\n'.join(md)); q=OUT/arm/f'{p.name}.md'; q.parent.mkdir(parents=True,exist_ok=True); q.write_text(t,'utf-8',newline='\n'); rows.append((arm,p.name,len(fs),steps,r,len(t.encode())))
import collections; c=collections.defaultdict(list)
for r in rows: c[r[0]].append(r)
for a,x in c.items(): print(a,'faults',len(x),'passed',sum((r[4] or 0)>=1 for r in x),'MB %.1f'%(sum(r[5] for r in x)/1e6),'largest %.0f KB'%(max(r[5] for r in x)/1e3))
