"""Build a portable, static dashboard snapshot from a successful scan."""
import json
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
    html = html.replace('<link rel="stylesheet" href="live_terminal.css?v=moon28">',"<style>"+css+"</style>")
    html = html.replace('<script defer src="multi_scanner.js?v=moon28"></script>',"")
    html = html.replace("MEXC <b>·</b> PAPER","MEXC <b>·</b> PAPER · ЗНІМОК")
    return html.replace("</body>","<script>window.BZU_STATIC="+payload+";"+js+"</script></body>")


if __name__=="__main__":
    Path("ZenAlgo.html").write_text(preview(Path(sys.argv[1])))
