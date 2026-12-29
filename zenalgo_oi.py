import zenalgo_config as C


def classify(price, oi, prior, flow):
    p = 100*(price/prior["price"]-1) if prior else None
    q = 100*(oi/prior["oi"]-1) if prior and prior.get("oi") and oi else None
    tag = "UNKNOWN" if q is None else "NEUTRAL"
    if q is not None and abs(q)>C.OI_FLAT and abs(p)>C.PRICE_FLAT:
        if q < 0:
            tag = "LONG_CLOSE" if p<0 else "SHORT_CLOSE"
        elif p*flow["delta"]>0:
            tag = "LONG_ENTER" if p>0 else "SHORT_ENTER"
    return dict(previous_oi=prior.get("oi") if prior else None,tag=tag, price=price, oi=oi, price_pct=p, oi_pct=q,
                up=flow["buy_vol"], down=flow["sell_vol"], delta=flow["delta"])
