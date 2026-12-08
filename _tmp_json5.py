import json
d=json.load(open('_tmp_alu_rtl.json'))
m=d['modules']['saturating_alu']
for name, info in m['netnames'].items():
    if any(k in name for k in ('head','tail','count','signal')):
        print(name, info['bits'])
