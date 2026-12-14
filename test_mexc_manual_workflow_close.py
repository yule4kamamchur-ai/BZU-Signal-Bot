"""End-to-end tests for workflow manual close, history, dashboard journal, and Telegram."""
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import mexc_dashboard_events_v1717 as events
import mexc_manual_v17165 as manual
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
from mexc_storage_v17181 import load_memory


class WorkflowManualCloseTests(unittest.TestCase):
    def test_collect_workflow_and_cancel_pending(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            mem_path = d / "mem.json"
            req_path = d / "req.json"
            book = {
                "_v167_slots": ["v168_apt_usdt", "v168_sol_usdt"],
                "v168_apt_usdt_active": {
                    "symbol": "APT_USDT",
                    "phase": "OPEN",
                    "opened_ts": 1000,
                    "trade_id": "t-apt",
                },
                "v168_sol_usdt_active": {
                    "symbol": "SOL_USDT",
                    "phase": "PENDING_LIMIT",
                    "opened_ts": None,
                    "placed_ts": 900,
                    "trade_id": "t-sol",
                },
            }
            mem_path.write_text(json.dumps({"parallel_v164": {"books": {p.PROFILE: book}}}), encoding="utf-8")

            reqs_all = manual.collect_workflow(mem_path, req_path, symbol="ALL", cancel_pending=True, actor="yule4ka", run_id=42, now_ms=2000)
            self.assertEqual(len(reqs_all), 2)
            self.assertEqual({r["kind"] for r in reqs_all}, {"CLOSE_OPEN", "CANCEL_PENDING"})
            self.assertEqual(len({r["issue"] for r in reqs_all}), 2)

            reqs_apt = manual.collect_workflow(mem_path, req_path, symbol="APT_USDT", cancel_pending=False, actor="yule4ka", run_id=43, now_ms=2000)
            self.assertEqual(len(reqs_apt), 1)
            self.assertEqual(reqs_apt[0]["symbol"], "APT_USDT")
            self.assertEqual(reqs_apt[0]["actor"], "yule4ka")

    def test_cancel_pending_limit_via_update(self):
        from test_mexc_profit_v168 import candidate, fixture, state_fixture
        from test_mexc_manual_v17165 import T
        base, *_ = fixture()
        now = T + 30_000
        sym = base["symbol"]
        k = p.slot(sym)
        c = candidate()
        c.update(symbol=sym, order_type="LIMIT", signal_id=c.get("signal_id") or "sig-limit-1", v167_route=p.ROUTES[0], alpha_exit_policy="V168_STRUCTURAL")
        z = p.size(c, {})
        pending = {
            **c,
            "phase": "PENDING_LIMIT",
            "opened_ts": None,
            "placed_ts": T,
            "processed_until_ts": T,
            "stop_effective_ts": T,
            "expires_ts": T + 8 * 60_000,
            "quality": "OBSERVED_M1",
            "trade_id": c["signal_id"],
            "sizing": z,
            "initial_stop": c["stop"],
            "alpha_profile": p.PROFILE,
            "model_schema": p.SCHEMAS[0],
            "side_ua": "LONG ↑",
            "setup": "SUPERTREND_M15_M1_PULLBACK",
            "setup_ua": "test",
            "score": 80,
        }
        book = {"_v167_slots": [k], k + "_active": pending, "last_run_ts": T}
        req = {
            "issue": 901,
            "symbol": sym,
            "opened_ts": None,
            "placed_ts": T,
            "trade_id": c["signal_id"],
            "requested_ts": now - 5000,
            "actor": "yule4ka",
            "kind": "CANCEL_PENDING",
        }
        base = {**base, "symbol": sym, "analysis_fresh": False, "quote_valid": True, "quote_ts": now, "bid": 100.5, "ask": 100.6, "price": 100.55}
        with patch.dict(os.environ, {"BZU_V1715_POSITION_INTELLIGENCE": "false", "BZU_V171_ASSET_DNA": "false"}):
            summary = p.update(sc, book, state_fixture(base, now), {}, allow_new=False, manual_requests=[req])
        self.assertIsNone(book[k + "_active"])
        self.assertEqual(summary["open_count"], 0)
        self.assertEqual(summary["manual_results"][0]["status"], "CANCELLED_PENDING")
        self.assertEqual(book[k + "_unfilled"][-1]["reason"], "LIMIT_MANUAL_CANCEL")
        self.assertEqual(book[k + "_unfilled"][-1]["manual_actor"], "yule4ka")

    def test_end_to_end_real_memory_snapshot_manual_close(self):
        repo_mem = Path(__file__).resolve().parent / "multi_scanner_memory.json"
        if not repo_mem.is_file():
            self.skipTest("multi_scanner_memory.json not present")

        mem = load_memory(repo_mem)
        book = mem["parallel_v164"]["books"][p.PROFILE]
        open_positions = [a for a in p.positions(book) if a.get("phase") == "OPEN"]
        if not open_positions:
            self.skipTest("No open positions in snapshot")

        target = open_positions[0]
        last_ts = int(book["last_run_ts"])
        now_ms = last_ts + 120_000
        # Keep prices comfortably between SL and TP so chronological advance does not stop out first.
        mid = float(target["entry"])

        def make_klines(base_price, step_sec, count, end_ms):
            end_sec = (end_ms // (step_sec * 1000)) * step_sec
            times = [end_sec - (count - i) * step_sec for i in range(count)]
            return {
                "success": True,
                "data": {
                    "time": times,
                    "open": [base_price] * count,
                    "high": [base_price * 1.0005] * count,
                    "low": [base_price * 0.9995] * count,
                    "close": [base_price] * count,
                    "vol": [1000.0] * count,
                },
            }

        sym_prices = {s["symbol"]: (mid if s["symbol"] == target["symbol"] else 10.0) for s in sc.ALL_INSTRUMENTS}
        sym_prices["BTC_USDT"] = 60000.0

        def fake_fetcher(url, timeout=7.0):
            if "/api/v1/contract/detail" in url:
                return {
                    "success": True,
                    "data": [
                        {"symbol": s["symbol"], "priceUnit": 0.0001 if s["symbol"] == "APT_USDT" else 0.001, "contractSize": 1.0, "volUnit": 1, "minVol": 1, "maxLeverage": 50}
                        for s in sc.ALL_INSTRUMENTS
                    ],
                }
            if "/api/v1/contract/ticker" in url:
                return {
                    "success": True,
                    "data": [
                        {
                            "symbol": sym,
                            "lastPrice": px,
                            "bid1": px * 0.9998,
                            "ask1": px * 1.0002,
                            "riseFallRate": 0.01,
                            "volume24": 100000.0,
                            "fundingRate": 0.0001,
                            "holdVol": 50000.0,
                            "timestamp": now_ms - 500,
                        }
                        for sym, px in sym_prices.items()
                    ],
                }
            if "/api/v1/contract/funding_rate/history" in url:
                return {"success": True, "data": {"totalCount": 0, "resultList": []}}
            if "/api/v1/contract/depth/" in url:
                return {"success": True, "data": {"bids": [[mid * 0.9998, 100]], "asks": [[mid * 1.0002, 100]], "timestamp": now_ms - 500}}
            if "/api/v1/contract/deals/" in url:
                return {"success": True, "data": [{"p": mid, "v": 10, "T": 1, "t": now_ms - 500}]}
            if "/api/v1/contract/kline/" in url:
                parts = url.split("/api/v1/contract/kline/")[1].split("?")
                sym = parts[0]
                interval = "Min15"
                for kv in parts[1].split("&"):
                    if kv.startswith("interval="):
                        interval = kv.split("=", 1)[1]
                step = sc.TF_SECONDS.get(interval, 60)
                return make_klines(sym_prices.get(sym, 10.0), step, 120, now_ms)
            raise RuntimeError(f"Unexpected URL in fake_fetcher: {url}")

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            mem_copy = d / "multi_scanner_memory.json"
            state_out = d / "multi_scanner_state.json"
            events_out = d / "multi_scanner_events.json"
            req_file = d / "manual_requests.json"
            shutil.copy2(repo_mem, mem_copy)
            repo_state = repo_mem.parent / "multi_scanner_state.json"
            if repo_state.is_file():
                shutil.copy2(repo_state, state_out)

            reqs = manual.collect_workflow(
                mem_copy, req_file, symbol="ALL", cancel_pending=True, actor="yule4ka", run_id=777, now_ms=now_ms - 4000
            )
            self.assertEqual(len(reqs), len(open_positions))

            sent_tg = []
            with patch.dict(os.environ, {"TELEGRAM_TOKEN": "t", "TELEGRAM_CHAT_ID": "c", "BZU_V168_PAPER": "true"}), \
                 patch.object(sc, "send_telegram_message", side_effect=lambda txt, *_: sent_tg.append(txt) or True), \
                 patch.object(time, "time", return_value=now_ms / 1000.0):
                state = sc.run_cycle(state_out, mem_copy, notify=True, fetcher=fake_fetcher, manual_requests=reqs, allow_new=False)

            events.write_index(state_out, events_out)
            ev = json.loads(events_out.read_text(encoding="utf-8"))

            self.assertEqual(state["main_status"], "OK")
            self.assertEqual(state["main_summary"]["open_count"], 0)
            self.assertEqual(state["manual_control"]["mode"], "WORKFLOW_DISPATCH")
            self.assertEqual(state["manual_control"]["results"][0]["status"], "EXECUTED")

            latest_closed = state["closed_history"][0]
            self.assertEqual(latest_closed["symbol"], target["symbol"])
            self.assertEqual(latest_closed["close_origin"], "MANUAL")
            self.assertEqual(latest_closed["reason"], "MANUAL_CLOSE")
            self.assertEqual(latest_closed["reason_ua"], "Закрито вручну людиною")
            self.assertEqual(latest_closed["manual_actor"], "yule4ka")
            self.assertGreaterEqual(state["close_origin_stats"]["MANUAL"]["trades"], 1)

            self.assertEqual(ev["active"], [])
            self.assertEqual(ev["closed"][-1]["close_origin"], "MANUAL")
            self.assertEqual(ev["closed"][-1]["reason"], "MANUAL_CLOSE")

            notices = state["notification_center"]["events"]
            self.assertTrue(any(n["title"] == "Закрито вручну людиною" and "yule4ka" in n["detail"] for n in notices))

            self.assertTrue(any("Закрито вручну людиною" in m and "Людина (вручну) · yule4ka" in m for m in sent_tg))


if __name__ == "__main__":
    unittest.main()
