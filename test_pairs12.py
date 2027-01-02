import os,json
from unittest import TestCase
from unittest.mock import patch
import zenalgo_config as C
from zenalgo import fresh,cycle
from zenalgo_fixture import Fixture
from zenalgo_adapter import export
from zenalgo_warm import wanted
from zenalgo_passive_data import KEY,FLAG,attach,size,MAX_TOTAL_BYTES,MAX_SYMBOL_BYTES
from test_zenalgo_passive_data import dense_inputs,row_for

ORDER=tuple(x+'_USDT' for x in 'SOL LINK LTC APT ORDI SUI NEAR ETH XRP DOGE BNB AVAX'.split())


class Universe(TestCase):
    def test_order_eth(self):
        self.assertEqual(C.SYMBOLS,ORDER)
        self.assertEqual(wanted()['ETH_USDT'],C.HISTORY)
        f=Fixture()
        with patch.object(f,'request',wraps=f.request) as req:
            s=cycle(fresh(),f)
        s['mode']='FIXTURE'
        self.assertEqual(tuple(s['rows']),ORDER)
        self.assertEqual(tuple(x['symbol'] for x in export(s)[0]['instruments']),ORDER)
        urls=[a.args[0] for a in req.call_args_list]
        self.assertEqual(sum('/kline/ETH_USDT?interval=Min60&' in u for u in urls),1)
        self.assertEqual(sum(u.endswith('/ticker') for u in urls),1)
        self.assertEqual(sum(u.endswith('/detail/country') for u in urls),1)
        for k in ORDER[7:]:
            q=s['rows'][k]['quote']
            self.assertEqual([q[n] for n in ('contract','tick','step','min_qty','max_qty','max_lev','fee')],
                             [.1,.001,1,1,100000,10,.0004])
            self.assertEqual(s['rows'][k]['macro'],s['rows'][ORDER[0]]['macro'])

    @patch.dict(os.environ,{FLAG:'1'})
    def test_pressure(self):
        s={'measurements':{k:[row_for(i) for i in range(-30,0)] for k in ORDER}}
        peak=pair=0
        for i in range(36):
            for k in ORDER:
                d,f,feed,cut=dense_inputs(i,k,s['measurements'][k])
                attach(s,k,d,f,feed,cut)
                peak=max(peak,size({KEY:s[KEY]}))
                pair=max(pair,size(s[KEY][k]))
                self.assertLessEqual(peak,MAX_TOTAL_BYTES)
                self.assertLessEqual(pair,MAX_SYMBOL_BYTES)
            s=json.loads(json.dumps(s))
        self.assertEqual(set(s[KEY]),set(ORDER))
        print('PR65 bytes peak/pair/end',peak,pair,size({KEY:s[KEY]}),[len(x.get('five',{})) for x in s[KEY].values()])
        self.assertTrue(all('oi' in x for x in s[KEY].values()))
        for x in s[KEY].values():
            self.assertEqual(len(x["five"]),31)
            self.assertEqual(x["latest"]["five"]["full_native_z_count"],5)

    @patch.dict(os.environ,{FLAG:'1'})
    @patch("zenalgo_passive_data.MAX_TOTAL_BYTES",256*1024)
    def test_oversized_import_preserves_other_pairs(self):
        for cut in (1798782000,None):
            s={KEY:{k:{'dummy':'x'*26000} for k in ORDER},'closed':[{'id':1}]}
            attach(s,ORDER[0],{}, {},None,cut)
            self.assertLessEqual(size({KEY:s[KEY]}),MAX_TOTAL_BYTES)
            self.assertEqual(set(s[KEY]),set(ORDER))
            self.assertEqual(s['closed'],[{'id':1}])
            self.assertTrue(any('dummy' in v for v in s[KEY].values()))
            self.assertTrue(any(v.get('latest',{}).get('reason')=='DIAGNOSTIC_TOTAL_BYTE_CAP' for v in s[KEY].values()))
