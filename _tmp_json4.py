import json
d=json.load(open('_tmp_alu_rtl.json'))
m=d['modules']['saturating_alu']
print(m.keys())
for k,v in m.items():
    if 'net' in k or 'wire' in k:
        print(k, type(v), list(v.items())[:2] if isinstance(v,dict) else v[:2])
