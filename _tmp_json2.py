import json
for fn in ['_tmp_alu_rtl.json','_tmp_alu16_rtl.json']:
    d=json.load(open(fn))
    m=d['modules']['saturating_alu']
    print(fn)
    for name,c in m['cells'].items():
        if c['type']=='$dff':
            print(' ',name, c['parameters']['WIDTH'], c['connections'])
