import json
d=json.load(open('_tmp_alu_rtl.json'))
m=d['modules']['saturating_alu']
wn=m.get('wire_names',{})
for i in [112,113,130,142,133,134,135,136,131,114,115,116,117,118,119,120,121,137,138,139,140,132,122,123,124,125,126,127,128,129]:
    print(i, wn.get(str(i)))
