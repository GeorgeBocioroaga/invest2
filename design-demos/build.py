"""Builds design-demos/dir-N.html from dir-N.src.html by inlining data.json (single-file drafts)."""
import json
import pathlib

here = pathlib.Path(__file__).parent
data = json.loads((here / "data.json").read_text(encoding="utf-8"))
payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
for src in sorted(here.glob("dir-*.src.html")):
    out = here / src.name.replace(".src.html", ".html")
    out.write_text(src.read_text(encoding="utf-8").replace("__DATA__", payload), encoding="utf-8")
    print("built", out.name)
