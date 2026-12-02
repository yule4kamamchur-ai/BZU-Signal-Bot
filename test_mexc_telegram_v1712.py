"""Event-driven Telegram notifications tests: OPEN, STOP CHANGED, CLOSED only."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import mexc_multi_scanner as ms


def _sample_item(symbol="XPT_USDT", status="IN_TRADE", phase="OPEN", stop=1300.0, price=1305.0):
    return {
        "symbol": symbol,
        "label": "PLATINUM (XPT)",
        "short": "XPT",
        "cluster_ua": "МЕТАЛ",
        "side": 1,
        "side_ua": "LONG ↑",
        "setup": "MEMORY_RETEST",
        "setup_ua": "Ретест рівня пам'яті",
        "order_type": "MARKET",
        "status": status,
        "status_ua": "В УГОДІ" if phase == "OPEN" else "ЛІМІТКА ОЧІКУЄ",
        "phase": phase,
        "entry": 1304.89,
        "price": price,
        "stop": stop,
        "tp": 1327.72,
        "rr": 3.5,
        "tick": 0.01,
        "signal_id": "XPT_USDT:1:BREAKOUT_RETEST:M5:1796179500000:MEMORY_RETEST",
        "opened_ts": 1796180080000,
        "v171_runner": True,
        "v171_locked": False,
        "be_armed": False,
        "mexc_url": "https://www.mexc.com/futures/XPT_USDT",
        "sizing": {
            "deposit_usdt": 100.0,
            "portfolio_reserved_risk_usd": 3.33,
            "position_usdt": 495.0,
            "effective_leverage": 4.95,
            "v168_net_tp_usd": 7.65,
            "sl_pct": 0.37,
            "tp_pct": 1.75,
        },
    }


def _state(instruments, closed_history=None, now_ms=1796180100000):
    return {
        "main_profile": "V168_PROFIT_5_7",
        "main_status": "OK",
        "updated_ts": now_ms,
        "last_attempt_ts": now_ms,
        "btc_macro": {"label_ua": "Ведмежий ↓", "price": 59856.7},
        "instruments": instruments,
        "closed_history": closed_history or [],
    }


class TelegramEventTests(unittest.TestCase):
    def test_open_stop_change_and_close_only_no_pending_or_repeats(self):
        with tempfile.TemporaryDirectory() as td:
            mem_path = Path(td) / "mem.json"
            mem_path.write_text("{}", encoding="utf-8")
            sent_msgs = []

            def fake_send(text, token, chat_id):
                sent_msgs.append(text)
                return True

            with patch.dict("os.environ", {"TELEGRAM_TOKEN": "t", "TELEGRAM_CHAT_ID": "c"}), \
                 patch.object(ms, "send_telegram_message", side_effect=fake_send):

                # 1. WATCH & PENDING_LIMIT must NOT notify
                ms.maybe_notify(_state([_sample_item(status="WATCH", phase=None)]), mem_path)
                ms.maybe_notify(_state([_sample_item(status="IN_TRADE", phase="PENDING_LIMIT")]), mem_path)
                self.assertEqual(len(sent_msgs), 0)

                # 2. OPEN notifies once with current price, SL, TP
                ms.maybe_notify(_state([_sample_item(status="IN_TRADE", phase="OPEN", stop=1300.0, price=1305.2)]), mem_path)
                self.assertEqual(len(sent_msgs), 1)
                self.assertIn("ВІДКРИВАЄМО LONG", sent_msgs[0])
                self.assertIn("Ціна зараз", sent_msgs[0])
                self.assertIn("1305.20", sent_msgs[0])
                self.assertIn("1300.00", sent_msgs[0])

                # 3. Repeated scans (even >24h later) with unchanged SL must NOT notify
                ms.maybe_notify(_state([_sample_item(stop=1300.0)], now_ms=1796180100000 + 900_000), mem_path)
                ms.maybe_notify(_state([_sample_item(stop=1300.0)], now_ms=1796180100000 + 100_000_000), mem_path)
                self.assertEqual(len(sent_msgs), 1)

                # 4. Stop-loss changed -> notifies once with old and new SL
                item_sl = _sample_item(stop=1309.98, price=1314.50)
                item_sl["v171_locked"] = True
                ms.maybe_notify(_state([item_sl], now_ms=1796180100000 + 100_120_000), mem_path)
                self.assertEqual(len(sent_msgs), 2)
                self.assertIn("СТОП-ЛОСС ЗМІНЕНО", sent_msgs[1])
                self.assertIn("1300.00", sent_msgs[1])
                self.assertIn("1309.98", sent_msgs[1])

                # Same new SL on next cycle -> no repeat
                ms.maybe_notify(_state([item_sl], now_ms=1796180100000 + 100_240_000), mem_path)
                self.assertEqual(len(sent_msgs), 2)

                # 5. Trade closed -> notifies once with result
                closed = {
                    "symbol": "XPT_USDT",
                    "label": "PLATINUM (XPT)",
                    "side": 1,
                    "entry": 1304.89,
                    "exit": 1318.50,
                    "net_usd": 4.92,
                    "net_r": 1.48,
                    "reason": "PROFIT_LOCK_STOP",
                    "reason_ua": "Profit-Lock / Runner",
                    "signal_id": "XPT_USDT:1:BREAKOUT_RETEST:M5:1796179500000:MEMORY_RETEST",
                    "opened_ts": 1796180080000,
                    "closed_ts": 1796180100000 + 100_360_000,
                }
                ms.maybe_notify(_state([_sample_item(status="WATCH", phase=None)], [closed], now_ms=1796180100000 + 100_360_000), mem_path)
                self.assertEqual(len(sent_msgs), 3)
                self.assertIn("УГОДУ ЗАКРИТО", sent_msgs[2])
                self.assertIn("+4.92 USDT", sent_msgs[2])

                # Next cycle with same closed_history -> no repeat
                ms.maybe_notify(_state([_sample_item(status="WATCH", phase=None)], [closed], now_ms=1796180100000 + 100_480_000), mem_path)
                self.assertEqual(len(sent_msgs), 3)

    def test_upgrade_does_not_resubmit_already_open_or_old_closed(self):
        with tempfile.TemporaryDirectory() as td:
            mem_path = Path(td) / "mem.json"
            item = _sample_item(stop=1309.98)
            mem_path.write_text(json.dumps({
                "sent": {f"V168_PROFIT_5_7:{item['signal_id']}:OPEN": 1796180080}
            }), encoding="utf-8")
            sent_msgs = []
            old_closed = {
                "symbol": "LINK_USDT",
                "side": -1,
                "entry": 9.113,
                "exit": 8.891,
                "net_usd": 11.18,
                "net_r": 3.80,
                "reason": "TAKE_PROFIT",
                "signal_id": "OLD_LINK",
                "opened_ts": 1796152800000,
                "closed_ts": 1796160000000,
            }
            with patch.dict("os.environ", {"TELEGRAM_TOKEN": "t", "TELEGRAM_CHAT_ID": "c"}), \
                 patch.object(ms, "send_telegram_message", side_effect=lambda *_: sent_msgs.append("x") or True):
                ms.maybe_notify(_state([item], [old_closed], now_ms=1796200000000), mem_path)
                self.assertEqual(len(sent_msgs), 0)
                # Subsequent SL move on that trade DOES notify
                item2 = _sample_item(stop=1312.50)
                ms.maybe_notify(_state([item2], [old_closed], now_ms=1796200120000), mem_path)
                self.assertEqual(len(sent_msgs), 1)
