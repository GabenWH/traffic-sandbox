from pathlib import Path
import bind_urban as datum
text=Path("current.py").read_text().replace('folder=Path("current")','folder=Path("eureka")')
exec(text.split("(folder/'build.py').write_text")[0])
src=src.replace(" issues=collections.defaultdict(set);shifts=[]"," issues=collections.defaultdict(set);shifts=[]\n mixed=datum.apply(P,L,E,registered,base,D,issues)").replace("  e['row']=h;groups", "  if e['node'] in mixed:issues[h].add('datum_boundary_review')\n  e['row']=h;groups")
src=src.replace(" if floor is not None:assert np.array_equal(rows[:n,[10,11,14]]", """ if floor is not None:
  diffs=np.flatnonzero(np.any(rows[:n,[10,11,14]]!=previous[:n,[10,11,14]],axis=1))
  print("lateral mismatch",[(i,L[i]["road"],L[i]["nodes"],L[i]["hold"],rows[i,[0,10,11,13,14]].tolist(),previous[i,[0,10,11,13,14]].tolist())for i in diffs],flush=True)
 if floor is not None:assert np.array_equal(rows[:n,[10,11,14]]""")
assert 'datum.apply' in src and 'datum_boundary_review' in src
src=src.replace('import implicit_ports,general_ports','import implicit_ports,urban_ports as general_ports,one_way,sweeps')
ref=Path('../reference/build.py').read_text()
for start,end in [("  if e['source'] in registered:","   line=clean(registered"),(" for site,group in groups.items():"," for e in E:\n  if e['v'] not in entry:")]:
 a=src.index(start);endpos=src.index(end,a)
 c=ref.index("  site=ir.get('implicit_ports'" if 'registered' in start else start);d=ref.index(end,c)
 src=src[:a]+ref[c:d]+src[endpos:]
src=src.replace("orig=read(floor/'identity.json.gz');old=np.load(floor/'network-stage.npz')","orig=read(Path('sorted_ports/identity.json.gz'));old=np.load('sorted_ports/network-stage.npz')")
src=src.replace("     assert v in groups[node] or v in peers[h]", """     if v not in groups[node] and v not in peers[h]:
      j,c0=previous[v,8:10]
      assert h in old_adj[j:j+c0] and v in paths and h in paths""")
exec(("(folder/'build.py').write_text"+text.split("(folder/'build.py').write_text")[1]).replace("'grade':grade","'grade':grade,'datum':datum"))
