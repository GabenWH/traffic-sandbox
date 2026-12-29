from verify import *
d=Path('compiler/eureka')
got=catalogue(d)
want=json.load(open('eureka-hashes.json'))
assert got==want,[k for k in set(want)|set(got)if got.get(k)!=want.get(k)]
a=json.load(open(d/'urban.json'))
assert len(a)==413 and a['3062:end']==a['3038:end']=='integrated'
assert a['1788:end']=='prior hold terminal vs turn'
for k in ('5820:start','5172:end','6011:end','6015:end'):assert a[k]=='prior hold building'
assert len(list(csv.DictReader(open(d/'ledger.csv'))))==19118
print('Verified Eureka staged geometry and ledger. County runtime HOLD.')
