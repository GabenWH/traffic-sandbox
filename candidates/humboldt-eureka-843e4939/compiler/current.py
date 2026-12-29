from pathlib import Path
import hashlib,subprocess,sys,grade
if not __debug__:raise RuntimeError()
root=Path('./fifth').resolve();data=root/'data'
p=next(Path("saved").glob("H*json"))
assert hashlib.sha256(p.read_bytes()).hexdigest()=='843e49397283e86892a212ef5c4bbfddc9652607d3a4838bec52fae60c3b8064'
folder=Path("current");folder.mkdir(exist_ok=True)
js=(root/'resolve.js').read_text().replace("require('./src/graph_model')","require('../fifth/src/graph_model')")
old=next(t for t in js.splitlines() if 'const grade=' in t)
js=js.replace(old,r""" const grade=g=>assert(g==null||typeof g==='string'&&g.trim().length>0&&!/[\x00-\x1f]/.test(g),'invalid grade '+g)""")
(folder/'resolve.js').write_text(js)
subprocess.run(['node',folder/'resolve.js',data/'baseline.json.gz',p,folder/'resolved.json.gz',data/'contract.json'],check=True)
import ports;ports.stable(folder,p)
exec(Path('compile_local.py').read_text().split('ns={**vars(b)')[0])
src=src.replace(' statistics=inventory(data,base,D,L,E,out)',' statistics=inventory(data,base,D,L,E,out)\n grade.register(data,base,D,L,E,out)')
src=src.replace('  if not e.get(\'source\') or e.get(\'turn\') or s[\'edited\']',"""  if e.get('grade_status')=='hold':issues[h].add('grade_review')
  elif e.get('grade_status') in ('deck','approach'):pass
  elif not e.get('source') or e.get('turn') or s['edited']""").replace("if s['grade'] and t['grade'] and s['grade']!=t['grade']:","if s['grade'] and t['grade'] and s['grade']!=t['grade'] and e.get('grade_status')!='approach':")
assert 'grade.register' in src and "'deck','approach'" in src
(folder/'build.py').write_text(src)
ns={**vars(b),'__name__':'local_build','grade':grade}
exec(compile(src,str(root/'build.py'),'exec'),ns)
ns.update(inventory=verified,canonical=canonical)
assert {p.name:b.sha(p)for p in data.iterdir()if p.is_file()and p.name!='export.json'}==b.read(root/'pinned.json')
print(ns['build'](b.read(folder/'stable.json.gz'),b.read(data/'baseline.json.gz'),b.read(p)['graph'],data,folder,Path('floor')))
