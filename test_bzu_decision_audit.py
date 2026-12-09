import unittest

from bzu_decision_audit import Audit, PROFILE

def state(ts, pos=None, closed=None, session='s'):
    return {"main_profile":PROFILE,"updated_ts":ts,"last_attempt_ts":ts,"health":{"expected_interval_sec":120},
            "btc_macro":{"state":"NEUTRAL", "private_api_key":"not_exported"},
            "closed_history":closed or [], "instruments":[] if pos is None else [pos],
            "parallel_v164":{"accounts":{PROFILE:{"mode":"PAPER_SEPARATE_ACCOUNT","financial_session":{"id":session},
              "v168":{"SOL_USDT":{"disposition":"WATCH","rejections":["STATE_RISK"],"entry_routes":{"A":"WAIT"}}}}}}}

def pos(phase="OPEN", **override):
    return dict({"symbol":"SOL_USDT","status":"IN_TRADE","main_profile":PROFILE,"signal_id":"test-1","phase":phase,
                 "side":-1,"entry":99.0,"stop":101.0,"tp":95.0,"opened_ts":None if phase=="PENDING_LIMIT" else 220_000,
                 "quote_ts":230_000,"quote_valid":True,"bid":98.0,"ask":99.0,
                 "v167_expected":{"v175_btc_impulse":{"score":0.12,"passed":True,"internal_secret":"not_exported"}}}, **override)

def event_index(s, closed=None):
    return {"schema":1,"main_profile":PROFILE,"updated_ts":s["updated_ts"],"last_attempt_ts":s["last_attempt_ts"],
            "revision":s["updated_ts"],"closed":closed or []}

def kind(rows, x):
    return [r for r in rows if r["kind"]==x]

class TestAudit(unittest.TestCase):
    def test_timeline_observed_changes_and_dedupe(self):
        a=Audit()
        self.assertTrue(a.consume(state(100_000))[0]["baseline"])
        r=kind(a.consume(state(180_000,pos("PENDING_LIMIT"))),"RESERVATION_OBSERVED")[0]
        self.assertIsNone(r["event_ts"])
        self.assertEqual(r["position"]["score"]["btc"], {"score":.12,"passed":True})
        self.assertNotIn("private_api_key",str(r))
        self.assertIsNone(r["market_asof_scan_not_at_entry"]["quote"].get("spread_bps"))
        r=kind(a.consume(state(240_000,pos())), "FILL_OBSERVED")[0]
        self.assertEqual(r["event_ts"],220_000)
        self.assertEqual(r["market_asof_scan_not_at_entry"]["quote"]["age_ms"],10_000)
        self.assertEqual(r["context_scope"],"OBSERVATION_SCAN_NOT_ENTRY")
        b=a.consume(state(260_000,pos(tp=94.,stop=98.,stop_effective_ts=250_000)))
        self.assertEqual(kind(b,"SL_CHANGE_OBSERVED")[0]["event_ts"],250_000)
        self.assertIsNone(kind(b,"TP_CHANGE_OBSERVED")[0]["event_ts"])
        closed=[{"symbol":"SOL_USDT","trade_id":"test-1","closed_ts":263_000,"net_usd":2.0,
                 "v1714_exit_evidence":{"quote_ts":263_000,"source":"QUOTE","quote":98.0}}]
        x=state(270_000,closed=closed)
        e=kind(a.consume(x,event_index(x,closed)), "CLOSE_OBSERVED")
        self.assertEqual(len(e),1)
        self.assertEqual(e[0]["source"],"STATE_CLOSED_HISTORY")
        self.assertEqual(e[0]["position"]["execution"]["quote_ts"],263_000)
        self.assertNotIn("market_asof_scan_not_at_entry",e[0])
        self.assertEqual(kind(a.consume(state(300_000,closed=closed)),"CLOSE_OBSERVED"),[])

    def test_missing_pending_is_not_labeled_expired(self):
        a=Audit()
        a.consume(state(180_000,pos("PENDING_LIMIT")))
        rows=a.consume(state(450_000))
        self.assertTrue(rows[0]["source_gap"])
        self.assertEqual(kind(rows,"CLOSE_OBSERVED"),[])
        self.assertEqual(kind(rows,"TRACKING_ENDED_UNCONFIRMED")[0]["previous_phase"],"PENDING_LIMIT")

    def test_index_wrong_revision_and_session_reset(self):
        a=Audit()
        a.consume(state(180_000,pos()))
        x=state(240_000)
        stale=event_index(x,[{"symbol":"SOL_USDT","trade_id":"test-1","closed_ts":200_000}])
        stale["revision"]-=1
        out=a.consume(x,stale)
        self.assertFalse(out[0]["event_index_matched"])
        self.assertFalse(kind(out,"CLOSE_OBSERVED"))
        out=a.consume(state(300_000,pos(),session="new"))
        self.assertTrue(out[0]["baseline"])
        self.assertFalse(kind(out,"FILL_OBSERVED"))
        self.assertTrue(kind(out,"POSITION_SNAPSHOT"))

    def test_event_fallback_without_fabrication(self):
        a=Audit()
        a.consume(state(180_000,pos()))
        x=state(240_000)
        closed=[{"symbol":"SOL_USDT","trade_id":"test-1","closed_ts":215_000,"net_usd":-1.0}]
        out=a.consume(x,event_index(x,closed))
        self.assertTrue(out[0]["event_index_matched"])
        self.assertFalse(kind(out,"TRACKING_ENDED_UNCONFIRMED"))
        r=kind(out,"CLOSE_OBSERVED")[0]
        self.assertEqual(r["source"],"SAME_REVISION_EVENT_INDEX")
        self.assertEqual(r["position"]["execution"],{})

    def test_review_timestamp_and_advisory_target_separate(self):
        a=Audit(); rec=pos(v1715_decision={"asof_ts":230_000,"evidence_bar_end_ts":220_000,"reason":"MOMENTUM_WEAK"},
                         v1713_runner_state={"next_target":{"kind":"ORDER_BLOCK","low":91.0,"high":92.0}})
        first=a.consume(state(240_000,rec))
        r=kind(first,"POSITION_REVIEW")[0]
        self.assertEqual(r["event_ts"],230_000)
        self.assertEqual(r["position"]["runner_advisory_target"]["low"],91.0)
        self.assertEqual(r["position"]["tp"],95.0)
        later=a.consume(state(300_000,rec))
        self.assertEqual(kind(later,"POSITION_REVIEW"),[])
        self.assertEqual(kind(later,"TP_CHANGE_OBSERVED"),[])

    def test_rejects_out_of_order_and_nonpaper(self):
        a=Audit(); x=state(220_000); a.consume(x)
        with self.assertRaises(ValueError): a.consume(x)
        y=state(230_000); y["parallel_v164"]["accounts"][PROFILE]["mode"]="LIVE"
        with self.assertRaises(ValueError): a.consume(y)

    def test_ignore_legacy_position(self):
        a=Audit()
        out=a.consume(state(230_000,pos(main_profile="LEGACY")))
        self.assertFalse(kind(out,"POSITION_SNAPSHOT"))

if __name__=="__main__":
    unittest.main()
