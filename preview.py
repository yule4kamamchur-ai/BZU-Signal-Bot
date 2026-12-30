"""Build a portable, static dashboard snapshot from a successful scan."""
import json
import re
from pathlib import Path
import sys


def preview(path):
    data = json.loads(path.read_text())
    assert data["schema"]=="zenalgo-paper-1"
    from zenalgo_adapter import export
    payload = json.dumps(export(data)[0],allow_nan=False).replace("<",r"\u003c")
    html = Path("index.html").read_text()
    css = Path("live_terminal.css").read_text()
    js = Path("multi_scanner.js").read_text().replace("fetch(","offline(")
    html, styles = re.subn(r'<link rel="stylesheet" href="live_terminal[.]css(?:[?]v=[a-zA-Z0-9_.-]+)?">',lambda _: "<style>"+css+"</style>",html)
    html, scripts = re.subn(r'<script defer src="multi_scanner[.]js(?:[?]v=[a-zA-Z0-9_.-]+)?"></script>',"",html)
    if styles != 1 or scripts != 1:
        raise ValueError("Missing or duplicate terminal assets in snapshot")
    html = html.replace("MEXC <b>·</b> PAPER","MEXC <b>·</b> PAPER · ЗНІМОК")
    return html.replace("</body>","<script>window.BZU_STATIC="+payload+";"+js+"</script></body>")


if __name__=="__main__":
    Path("ZenAlgo.html").write_text(preview(Path(sys.argv[1])))
