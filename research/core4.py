"""Pinned PAPER replay. Single pass for both earlier studies and flow diagnostics."""
from collections import Counter,defaultdict
from pathlib import Path
import json,sys
from research import core
from research.retests import Returns
from research.core2 import frame
from zenalgo_channel import swings
from zenalgo_systems import zone_side_ok
from zenalgo_core import sequence
import zenalgo_config as C


def pivot_test(bars,z,s):
    pts=swings(bars)
    want='L' if s>0 else 'H'
    edge=z['lo' if s>0 else 'hi']
    for i,a,kind in reversed(pts):
        if kind.endswith(want) or (a-edge)*s<=0:continue
        for j,x,k in reversed(pts):
            if j<i and k.endswith(want) and (edge-x)*s>0:return True
    return False


class Study(core.Audit):
    def __init__(self,revision):
        super().__init__()
        self.revision=revision
        self.retests=Returns()
        self.tape=defaultdict(Counter)
        self.watch=Counter()
        self.struct=Counter()
        self.branches=defaultdict(Counter)

    def snapshot(self,st):
        super().snapshot(st)
        self.retests.visit(st)
        w=st.get('watch',{}).get('stats',{})
        if st.get('revision_sha','')!=self.revision:return
        for item in w.get('planSurvey',{}).values():
            self.watch['checks']+=item['checks']
            self.watch['missing']+=item['missing']
        for item in w.get('priceChecks',{}).values():self.watch.update(item['reasons'])
        for k,book in st.get('scenarios',{}).items():
            for a in book.values():
                if not a.get('five'):continue
                branch=a['signal_family']+('/early' if 'watch_leg' in a else '/regular')
                c=self.branches[branch]
                c['samples']+=1
                c['selected']+=int(bool(a.get('entry_plan')))
                c['complete']+=int(bool(a.get('sequence_confirmed')))
                c['watch']+=int(bool(a.get('watch_ready')))

    def inspect(self,st,k,d,at):
        super().inspect(st,k,d,at)
        if not d.get('core'):return
        c=self.tape[k];t=d['suite']['tape']
        c['n']+=1;c['valid']+=int(t['valid'])
        c[d['core'].get('fallback_reason') or d['core']['basis']]+=1
        if d['core'].get('fallback_reason')=='SHORT_CHAIN':
            hist={x['at']:x for x in st['measurements'][k]}
            for i in range(14):
                r=hist.get(t['at']-i*60)
                if not r or not r.get('valid'):
                    c['break_'+((r.get('reason') or 'invalid') if r else 'gap')]+=1
                    break
        if not d.get('data_quality'):return
        for side,x in d['engine']['sides'].items():
            for n,f,z in x['choices']:
                if z['name']=='M5' or n=='Breakout Expansion' or not zone_side_ok(d['price'],z,int(side)):continue
                if any((p['system'],p['side'],p['family'],p['zone'])==(n,int(side),f,z) for p in d['suite']['candidates']):continue
                fr=frame(st,k,d)
                if fr:
                    self.struct['miss']+=1
                    self.struct['older_X']+=int(pivot_test(fr['m15'],z,int(side)))

    def classify(self,st,k,d,p,flags):
        super().classify(st,k,d,p,flags)
        if 'common' not in flags:return
        s=p['side'];key=f"{p['system']}/{p['family']}/{s}"
        a=st.get('scenarios',{}).get(k,{}).get(key)
        pos=st['positions'].get(k,{})
        if pos.get('entry_cycle')==st['updated'] and pos.get('scenario') and pos['scenario']['setup_id'].startswith(k+'/'+key+'/'):
            a=pos['scenario']
        if a and a.get('watch_ready') and d.get('data_quality') and sequence(a,p,d,d['data_quality']['decision_timestamp']):
            flags.add('strict_memory')
        if d.get('core',{}).get('basis')=='DEALS_14_OI' and d['core']['passed'][str(s)]:
            flags.add('strict_flow')
        if 'tape_against' not in flags:flags.add('no_opposition')

    def report(self,root,tip):
        self.retests.report()
        self.retests.simulate(root,tip)
        print('STRUCTURE',self.struct,'SURVEY',self.watch,'BRANCH',dict(self.branches))
        for k,v in self.tape.items():print('COVER',k,dict(v))
        result=json.loads((root/'core.json').read_text())
        for k,v in result['systems'].items():
            print('SYSTEM',k,core.simple(v['common']),[v[m]['trades'] for m in
                ('independent','sequence','strict_memory','strict_flow')],v['common']['sample_ok'])
        (root/'observations.json').write_text(json.dumps(dict(tape=self.tape,survey=self.watch,
            structure=self.struct,branches=self.branches,events=self.retests.events),allow_nan=False))


if __name__=='__main__':
    tip,count,path=sys.argv[1:4]
    study=Study(sys.argv[4])
    core.main(tip,int(count),Path(path),audit=study,extra=('strict_flow','strict_memory','no_opposition'))
    study.report(Path(path),tip)
