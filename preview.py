"""Build a portable, static dashboard snapshot from a successful scan."""
import json
from pathlib import Path
import sys


def preview(path):
    data = json.loads(path.read_text())
    assert data["schema"]=="zenalgo-paper-1"
    payload = json.dumps(data,allow_nan=False).replace("<",r"\u003c")
    html = Path("index.html").read_text()
    css = Path("live_terminal.css").read_text()
    js = Path("multi_scanner.js").read_text().split("function quote(value)")[0]
    js += """
$('refresh').hidden=true;
$("tools").hidden=true; $("feed").textContent="Знімок";
$("layers").hidden=true;
$('rows').onclick=e=>{
  const row=e.target.closest('tr[data-coin]');
  if(row){selected=row.dataset.coin;render(state);}
};
"""
    html = html.replace('<link rel="stylesheet" href="live_terminal.css?v=tv14">',"<style>"+css+"</style>")
    html = html.replace('<script defer src="multi_scanner.js?v=tv14"></script>',"")
    html = html.replace('MEXC · PAPER','MEXC · PAPER · ЗНІМОК')
    return html.replace("</body>","<script>"+js+"render("+payload+");</script></body>")


if __name__=="__main__":
    Path("ZenAlgo.html").write_text(preview(Path(sys.argv[1])))
