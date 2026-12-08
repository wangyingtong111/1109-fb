import json
for fn in ['_tmp_alu_rtl.json','_tmp_alu16_rtl.json']:
    d=json.load(open(fn))
    m=d['modules']['saturating_alu']
    print(fn, 'cells', len(m['cells']))
    for name,c in m['cells'].items():
        if c['type'] in ('$dff','$sdff','$adff','$aldff','$dffe'):
            print(' ',name, c['type'], c.get('parameters',{}).get('WIDTH'))
