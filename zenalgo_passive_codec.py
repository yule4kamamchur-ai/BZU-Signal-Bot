"""Storage only. Never change, merge, scale or manufacture print receipts."""
import base64
import json
import zlib

KEY = '_minutes_zlib_v1'
MAX_EXPANDED = 128 * 1024


def wire(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False,
                      sort_keys=True, separators=(',', ':')).encode()


def encode(minutes, limit):
    """Fit entire receipts, preserving conflict markers for old readers."""
    raw = wire(minutes)
    if len(raw) <= limit:
        return minutes
    markers = {k:v for k,v in minutes.items() if v.get('status') == 'CONFLICT'}
    ordered = sorted((k for k in minutes if k not in markers), key=int, reverse=True)

    def pack(keys):
        if not keys:
            return dict(markers)
        data = wire({k:minutes[k] for k in keys})
        if len(data) > MAX_EXPANDED:
            return None
        out = dict(markers)
        out[KEY] = base64.b64encode(zlib.compress(data, 6)).decode('ascii')
        return out if len(wire(out)) <= limit else None

    # Usually a single compression. On overflow use the same newest-first
    # whole-minute priority as plain JSON. Never drop a conflict for space.
    full = pack(ordered)
    if full is not None:
        return full
    accepted = []
    result = dict(markers)
    for k in ordered:
        candidate = pack(accepted + [k])
        if candidate is not None:
            accepted.append(k)
            result = candidate
    for k in ordered:
        if k not in accepted:
            candidate = dict(result)
            candidate[k] = {'status':'CAP'}
            if len(wire(candidate)) <= limit:
                result = candidate
    return result


def decode(stored, limit, count):
    """Read both formats even on flag rollback. Cap expansion before JSON."""
    if not isinstance(stored, dict) or KEY not in stored:
        return stored
    text = stored[KEY]
    if not isinstance(text, str) or len(text) > limit or len(wire(stored)) > limit:
        raise ValueError('invalid packed size')
    markers = {k:v for k,v in stored.items() if k != KEY}
    if any(v not in ({'status':'CAP'}, {'status':'CONFLICT'}) for v in markers.values()):
        raise ValueError('ambiguous mixed representation')
    try:
        stream = zlib.decompressobj()
        data = stream.decompress(base64.b64decode(text, validate=True), MAX_EXPANDED + 1)
        if (len(data) > MAX_EXPANDED or not stream.eof or stream.unconsumed_tail
                or stream.unused_data):
            raise ValueError('invalid compressed stream')
        body = json.loads(data)
        if (not isinstance(body, dict) or not body or len(body)+len(markers) > count
                or markers.keys() & body.keys() or wire(body) != data):
            raise ValueError('invalid packed minute set')
        for k,v in body.items():
            if (not isinstance(v,dict) or str(v.get('minute')) != k or
                    type(v.get('minute')) is not int or not isinstance(v.get('prints'),list)
                    or not 1 <= len(v['prints']) <= 1000):
                raise ValueError('invalid packed receipt')
        return {**markers, **body}
    except (zlib.error, RecursionError) as exc:
        raise ValueError('unreadable compressed minutes') from exc
