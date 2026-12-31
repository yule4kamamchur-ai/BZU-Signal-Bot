import unittest
from copy import deepcopy
from research.mike_core10.risk_audit import audit,slot_replay,margin_receipt,observed_exit_models,funding_known_asof


def position(symbol='X',opened=60,side=1):
    return dict(symbol=symbol,opened=opened,side=side,entry=100,sl=99,tp=103,
                initial_sl=99,qty=2,risk=2,leverage=5,margin=40,entry_fee=0,exit_fee=0,
                funding=0,funding_events=[],checked=125,health='UNKNOWN',reviewed_at=125,mae=-1,mfe=0)


def closed(p,at=120,first=240):
    return dict(p,closed=at,first_closed_commit_at=first,exit=99.,net=-2.,mae=-2.,mfe=0.,
                reason='STOP',excursion_basis='OBSERVED_INCLUDING_EXIT')


def snapshot(t,committed,positions,closed_list):
    risk=sum(p['risk'] for p in positions);margin=sum(p['margin'] for p in positions)
    return dict(sha=str(t),updated=t,commit_at=committed,count=len(closed_list),
                lastClosed=closed_list,positions=positions,stats=dict(balance=100,equity=100,free=100-margin,risk=risk,margin=margin),
                health=dict(http429=0),rows=[],execution_recent=[])


class Core10RiskAudit(unittest.TestCase):
    def test_bar_open_release_is_not_an_executable_slot(self):
        # Closing X at an M1 label 120 does not prove release before Y=150.
        a=closed(position(),at=120,first=240)
        b=position('Y',150)
        self.assertEqual(len(slot_replay([a,b],1,use_commit=False)['kept']),2)
        self.assertEqual(slot_replay([a,b],1)['rejected'],[('Y',150,1)])
        c=position('Y',240)
        self.assertEqual(slot_replay([a,c],1)['rejected'],[('Y',240,1)])
        self.assertEqual(len(slot_replay([a,position('Y',241)],1)['kept']),2)
        self.assertEqual(len(slot_replay([a,b],2)['kept']),2)

    def test_first_known_close_and_terminal_gross_reconcile(self):
        p=position();post=closed(p)
        a=snapshot(120,130,[p],[]);b=snapshot(230,240,[],[post])
        got=audit([a,b]);w=got['closure_witnesses'][0]
        self.assertEqual(w['first_closed_commit_at'],240)
        self.assertTrue(w['label_precedes_open_review'])
        self.assertTrue(w['net_reconciles']);self.assertTrue(w['excursion_includes_terminal'])
        self.assertEqual(got['account']['violations'],[])
        self.assertEqual(got['health_models']['INVALIDATED']['unknown'],1)
        self.assertIsNone(got['health_models']['INVALIDATED']['delta_net'])

    def test_does_not_use_pre_signal_quote_or_same_commit(self):
        p=position();p.update(health='AT_RISK',reviewed_at=125)
        q=dict(asof=124.,received=124.5,bid=99.5,ask=99.6,tick=.01,fee=0.)
        row=dict(quote=q,data_quality=dict(quality='OK'))
        hist=[(dict(commit_at=130),p,row)]
        future=closed(p,first=240)
        got=observed_exit_models([future],{('X',60,1):hist})['AT_RISK']
        self.assertEqual(got['triggered'],1);self.assertEqual(got['executed_proxy'],0)
        self.assertEqual(got['unknown'],1)
        later=dict(quote=dict(q,asof=140.,received=141.),data_quality=dict(quality='OK'))
        hist.append((dict(commit_at=145),p,later))
        got=observed_exit_models([future],{('X',60,1):hist})['AT_RISK']
        self.assertEqual(got['executed_proxy'],1);self.assertGreater(got['delta_net'],0.)

    def test_later_funding_cannot_contaminate_exit_proxy(self):
        p=position();p.update(health='AT_RISK',reviewed_at=125)
        q=dict(asof=140.,received=141.,bid=99.5,ask=99.6,tick=.01,fee=0.)
        row=dict(quote=q,data_quality=dict(quality='OK'))
        base=(dict(commit_at=130),p,dict(quote=dict(q,asof=124.,received=124.5),data_quality=dict(quality='OK')))
        future=closed(p,first=240)
        contaminated=dict(p,funding=.1,funding_events=[dict(at=141.,cost=.1)],checked=142)
        self.assertFalse(funding_known_asof(contaminated,140))
        actual=dict(p,funding=.1,funding_events=[dict(at=139.,cost=.1)],checked=142)
        self.assertTrue(funding_known_asof(actual,140))
        self.assertFalse(funding_known_asof(dict(actual,funding_events=[]),140))
        self.assertFalse(funding_known_asof(dict(actual,checked=3600),140))
        got=observed_exit_models([future],{('X',60,1):[base,(dict(commit_at=145),contaminated,row)]})['AT_RISK']
        self.assertEqual(got['executed_proxy'],0);self.assertIsNone(got['delta_net'])
        got=observed_exit_models([future],{('X',60,1):[base,(dict(commit_at=145),actual,row)]})['AT_RISK']
        self.assertEqual(got['executed_proxy'],1)

    def test_margin_witness_not_label_only(self):
        r=dict(reason='SIZE',size_receipt=dict(cause='FREE_MARGIN',free=18.,loss_per_contract=.01,contracts=120,minimum=200,required=30.,shortfall=12.))
        self.assertTrue(margin_receipt(r))
        for field,value in [('contracts',200),('minimum',199),('shortfall',11),('loss_per_contract',float('nan'))]:
            bad=deepcopy(r);bad['size_receipt'][field]=value
            self.assertFalse(margin_receipt(bad))

    def test_reject_nonmonotonic_or_decreasing_ledger(self):
        a=snapshot(120,130,[position()],[])
        with self.assertRaises(ValueError): audit([a,a])
        with self.assertRaises(ValueError): audit([snapshot(120,130,[],[closed(position())]),snapshot(180,190,[],[])])
        old=closed(position());changed=dict(old,net=-1)
        with self.assertRaises(ValueError): audit([snapshot(120,130,[],[old]),snapshot(180,190,[],[changed])])


if __name__=='__main__':unittest.main()
