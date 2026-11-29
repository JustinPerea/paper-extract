#!/usr/bin/env python3
"""Stage 1: download everything arXiv offers for a paper into <out>/raw.

Saves: metadata.json (arXiv API, plus the licence from arXiv's OAI-PMH record), paper.pdf,
source.tar.gz + src/ (if TeX source exists, else the marker no_tex_source), html_available flag. Existing files are kept (idempotent);
a metadata.json written before the licence was recorded gains it.
usage: fetch.py <arxiv_id> <paper_dir>
"""
import gzip, io, json, os, pathlib, sys, tarfile, urllib.request, xml.etree.ElementTree as ET

UA = {"User-Agent": "paper-extract-harness/0.1 (research use)"}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read(), r.headers.get("Content-Type", "")


def main(aid, out):
    raw = pathlib.Path(out) / "raw"; raw.mkdir(parents=True, exist_ok=True)
    meta_path = raw / "metadata.json"
    if not meta_path.exists():
        xml, _ = get(f"https://export.arxiv.org/api/query?id_list={aid}")
        ns = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
        e = ET.fromstring(xml).find("a:entry", ns)
        meta = {
            "id": aid,
            "title": " ".join(e.findtext("a:title", "", ns).split()),
            "authors": [a.findtext("a:name", "", ns) for a in e.findall("a:author", ns)],
            "published": e.findtext("a:published", "", ns), "updated": e.findtext("a:updated", "", ns),
            "abstract": " ".join(e.findtext("a:summary", "", ns).split()),
            "categories": [c.get("term") for c in e.findall("a:category", ns)],
            "comment": e.findtext("x:comment", "", ns), "doi": f"10.48550/arXiv.{aid}",
            "links": {"abs": f"https://arxiv.org/abs/{aid}", "pdf": f"https://arxiv.org/pdf/{aid}",
                      "html": f"https://arxiv.org/html/{aid}", "source": f"https://arxiv.org/src/{aid}"},
        }
        try:
            get(meta["links"]["html"]); meta["html_available"] = True
        except Exception:
            meta["html_available"] = False
        meta_path.write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    meta = json.loads(meta_path.read_text())
    if "license" not in meta:  # the Atom API has no licence field; OAI-PMH does
        try:
            rec, _ = get(f"https://oaipmh.arxiv.org/oai?verb=GetRecord&identifier=oai:arXiv.org:{aid}&metadataPrefix=arXiv")
            lic = ET.fromstring(rec).find(".//{http://arxiv.org/OAI/arXiv/}license")
            meta["license"] = lic.text.strip() if lic is not None and lic.text else None
        except Exception as ex:
            print(f"licence lookup failed ({ex}); header will omit it")
        else:
            meta_path.write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    if not (raw / "paper.pdf").exists():
        (raw / "paper.pdf").write_bytes(get(f"https://arxiv.org/pdf/{aid}")[0])
    # PAPER_ROUTE=pdf skips the source (to test the PDF route on a paper that has TeX); a PDF-only submission is
    # remembered in raw/no_tex_source so later runs do not ask arXiv again
    if not (raw / "src").exists() and os.environ.get("PAPER_ROUTE") != "pdf" and not (raw / "no_tex_source").exists():
        data, ctype = get(f"https://arxiv.org/src/{aid}")
        if data[:4] == b"%PDF":
            (raw / "no_tex_source").write_text("arXiv /src returned the PDF: no TeX source was submitted\n")
            print("no TeX source on arXiv (PDF-only submission); using the PDF route")
        else:
            (raw / "source.tar.gz").write_bytes(data)
            (raw / "src").mkdir()
            try:
                tarfile.open(fileobj=io.BytesIO(data)).extractall(raw / "src", filter="data")
            except tarfile.ReadError:
                (raw / "src/main.tex").write_bytes(gzip.decompress(data))
    print(json.dumps(json.loads(meta_path.read_text()), indent=1)[:600])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
