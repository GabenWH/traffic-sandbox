from pathlib import Path
import bind_sorted as datum
text=Path("current.py").read_text().replace('folder=Path("current")','folder=Path("sorted_ports")')
exec(text.split("(folder/'build.py').write_text")[0])
src=src.replace(" issues=collections.defaultdict(set);shifts=[]"," issues=collections.defaultdict(set);shifts=[]\n mixed=datum.apply(P,L,E,registered,base,D,issues)").replace("  e['row']=h;groups", "  if e['node'] in mixed:issues[h].add('datum_boundary_review')\n  e['row']=h;groups")
src=src.replace(" if floor is not None:assert np.array_equal(rows[:n,[10,11,14]]", """ if floor is not None:
  diffs=np.flatnonzero(np.any(rows[:n,[10,11,14]]!=previous[:n,[10,11,14]],axis=1))
  print("lateral mismatch",[(i,L[i]["road"],L[i]["nodes"],L[i]["hold"],rows[i,[0,10,11,13,14]].tolist(),previous[i,[0,10,11,13,14]].tolist())for i in diffs],flush=True)
 if floor is not None:assert np.array_equal(rows[:n,[10,11,14]]""")
assert 'datum.apply' in src and 'datum_boundary_review' in src
exec(("(folder/'build.py').write_text"+text.split("(folder/'build.py').write_text")[1]).replace("'grade':grade","'grade':grade,'datum':datum"))
