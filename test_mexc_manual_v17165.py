"""Manual PAPER control: no network, exchange keys, or actual orders."""
import copy, datetime, json, os, unittest, tempfile
from pathlib import Path
from unittest.mock import patch
import mexc_manual_v17165 as m
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
from test_mexc_hybrid_v15 import active, item, packed, T
from test_mexc_profit_v168 import candidate, hist, fixture, state_fixture

class ManualClose(unittest.TestCase):
    def req(self, a, issue=12, when=T+15000):
        return dict(issue=issue, symbol=a['symbol'], trade_id=a['trade_id'], opened_ts=a['opened_ts'], requested_ts=when, actor='owner')
    def pos(self, side=1, **kw):
        a=active(side, phase='OPEN', symbol='LINK_USDT', trade_id='trade:1', signal_id='trade:1', label='LINK', cluster_ua='CRYPTO', side_ua='LONG' if side==1 else 'SHORT', setup='MEMORY_RETEST', setup_ua='test', family='BREAKOUT_RETEST', order_type='MARKET', fee_rate=.0002,slippage_rate=.0001,sizing={'risk_usd':3.0},model_schema='TEST')
        a.update(kw);return a
    def quote(self,side=1,valid=True):
        q=item([],100+side*.5,T+30000,valid);q.update(symbol='LINK_USDT',bid=q['price']-.01,ask=q['price']+.01);return q
    def test_owner_only_and_exact_format(self):
        a=self.pos();when=datetime.datetime.fromtimestamp((T+15000)/1000,datetime.timezone.utc).isoformat()
        i=dict(number=12,user={'login':'owner','id':19},author_association='OWNER',state='open',title=f'Atlas PAPER CLOSE LINK_USDT {T}',body='trade_id=trade:1',created_at=when)
        self.assertEqual(m.parse_issue(i,'owner','19'),self.req(a))
        for change in ({'user':{'login':'owner','id':20}},{'author_association':'COLLABORATOR'},{'state':'closed'},{'body':'trade_id=trade:1\nprice=1'},{'title':i['title']+' extra'},{'pull_request':{}}):
            self.assertIsNone(m.parse_issue({**i,**change},'owner','19'))
    def test_long_short_executable_price_and_pnl(self):
        for side in (1,-1):
            a=self.pos(side);q=self.quote(side);req=self.req(a);b={'_v167_slots':['v168_link_usdt'],'v168_link_usdt_active':a};
            sc._advance_single_slot('v168_link_usdt','CRYPTO',{'instruments':[q]},b,now_ms=T+30000,advance_only=True,manual_request=req)
            self.assertIsNone(b['v168_link_usdt_active']);h=b['v168_link_usdt_history'][0]
            self.assertEqual(h['reason'],'MANUAL_CLOSE');self.assertEqual(h['close_origin'],'MANUAL');self.assertEqual(h['manual_request_id'],12)
            self.assertEqual(h['exit'],q['bid' if side==1 else 'ask']);self.assertEqual(h['closed_ts'],T+30000)
            self.assertAlmostEqual(h['net_usd'],round(round(side*(h['exit']-100)-sc.cost_r(a,h['exit']),4)*3,2))
    def test_stop_already_touched_is_bot_close(self):
        a=self.pos();q=self.quote();q['candles_1m']=[packed(T,100,100.1,98.9,99.4)];q['quote_ts']=T+65000
        b={'_v167_slots':['v168_link_usdt'],'v168_link_usdt_active':a};sc._advance_single_slot('v168_link_usdt','CRYPTO',{'instruments':[q]},b,now_ms=T+65000,advance_only=True,manual_request=self.req(a))
        h=b['v168_link_usdt_history'][0];self.assertEqual(h['reason'],'STOP');self.assertEqual(h['close_origin'],'BOT');self.assertNotIn('manual_request_id',h)
    def test_invalid_quote_and_identity_do_not_close(self):
        a=self.pos();q=self.quote();req=self.req(a)
        for bad in ({'quote_valid':False},{'quote_ts':T+10000},{'quote_ts':T+31000},{'ask':float('inf')},{'bid':101},{'bid':0}):
            self.assertIsNone(m.manual_result(copy.deepcopy(a),{**q,**bad},T+30000,req))
        for change in ({'trade_id':'replacement'},{'opened_ts':T+1},{'phase':'PENDING_LIMIT'},{'processed_until_ts':T+31000}):
            self.assertIsNone(m.manual_result({**a,**change},q,T+30000,req))
        self.assertIsNone(m.manual_result(a,q,T+m.TTL+16000,req))
    def test_duplicate_and_old_request_never_close_replacement(self):
        a=self.pos();req=self.req(a);b={};h={**a,'reason':'MANUAL_CLOSE','manual_request_id':12,'net_usd':1.2}
        chosen,res=m.prepare_requests(b,[req,self.req(a,13)],T+30000,[a],[]);self.assertEqual(chosen['LINK_USDT']['issue'],12)
        done=m.finalize_requests(b,[req,self.req(a,13)],res,[h],T+30000);self.assertEqual([r['status'] for r in done],['EXECUTED','ALREADY_CLOSED'])
        chosen,res=m.prepare_requests(b,[req],T+40000,[{**a,'trade_id':'new','opened_ts':T+35000}],[]);self.assertEqual(chosen,{});self.assertEqual(res['12']['status'],'EXECUTED')
        self.assertEqual(m.prepare_requests({},[req],T+40000,[{**a,'trade_id':'new'}],[])[1]['12']['status'],'STALE_POSITION')
    def test_pending_then_fresh_quote_and_expiry(self):
        a=self.pos();req=self.req(a);b={};selected,results=m.prepare_requests(b,[req],T+30000,[a],[])
        self.assertEqual(m.finalize_requests(b,[req],results,[],T+30000)[0]['status'],'PENDING_QUOTE');self.assertEqual(b['v17165_manual_results'],{})
        self.assertEqual(m.prepare_requests(b,[req],T+16000+m.TTL,[a],[])[1]['12']['status'],'EXPIRED')
    def test_archive_stats_and_learning_separate(self):
        a={'net_usd':3.,'close_origin':'MANUAL'};b={'net_usd':-2.,'close_origin':'BOT'};book={};m.archive_manual(book,[a,b])
        self.assertEqual(m.origin_stats(book,[{'net_usd':1.,'reason':'MANUAL_CLOSE'}],3,2,2.),{'MANUAL':{'trades':2,'wins':2,'net_usd':4.},'BOT':{'trades':1,'wins':0,'net_usd':-2.}})
        c=candidate();h=hist(c,0,close_origin='MANUAL',reason='MANUAL_CLOSE')
        self.assertEqual(p.estimate(c,[h],[],[],[],T)['n'],0)
    def test_primary_integration_real_lifecycle(self):
        base,*_=fixture();now=T+30000;symbol=base['symbol'];a=self.pos();a.update(symbol=symbol,opened_ts=T,processed_until_ts=T,model_schema=p.SCHEMAS[0],sizing=p.size(candidate(),{}),initial_stop=99,alpha_exit_policy='V168_STRUCTURAL',v167_route=p.ROUTES[0]);k=p.slot(symbol)
        req=self.req(a);book={'_v167_slots':[k],k+'_active':a,'last_run_ts':T};base={**base,**self.quote(), 'symbol':symbol,'analysis_fresh':False,'quote_ts':now}
        with patch.dict(os.environ,{'BZU_V1715_POSITION_INTELLIGENCE':'false','BZU_V171_ASSET_DNA':'false'}):
            summary=p.update(sc,book,state_fixture(base,now),{},allow_new=False,manual_requests=[req])
        self.assertEqual(summary['open_count'],0);self.assertEqual(summary['manual_results'][0]['status'],'EXECUTED');self.assertEqual(summary['close_origin_stats']['MANUAL']['trades'],1);self.assertIsNone(book[k+'_active'])
    def test_issue_ack_only_after_persist_call_and_verified_receipt(self):
        a=self.pos();when=datetime.datetime.fromtimestamp((T+15000)/1000,datetime.timezone.utc).isoformat();issue=dict(number=12,user={'login':'owner','id':19},author_association='OWNER',state='open',title=f'Atlas PAPER CLOSE LINK_USDT {T}',body='trade_id=trade:1',created_at=when)
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'GITHUB_REPOSITORY_OWNER':'owner','GITHUB_REPOSITORY_OWNER_ID':'19'}):
            s=Path(d)/'state';r=Path(d)/'requests';r.write_text(json.dumps([self.req(a)]));s.write_text(json.dumps({'main_status':'OK','manual_control':{'results':[{'issue':12,'status':'PENDING_QUOTE','symbol':'LINK_USDT'}]}}))
            with patch.object(m,'api',return_value=issue) as api:m.acknowledge(s,r);api.assert_not_called()
            s.write_text(json.dumps({'main_status':'OK','manual_control':{'results':[{'issue':12,'status':'EXECUTED','symbol':'LINK_USDT','net_usd':1.2}]}}))
            with patch.object(m,'api',return_value=issue) as api:m.acknowledge(s,r);self.assertEqual(api.call_count,3)
if __name__=='__main__':unittest.main()
