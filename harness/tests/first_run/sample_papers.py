#!/usr/bin/env python3
"""Choose arXiv papers for a first-run measurement: by a seed, before any of them is converted, never by hand.

The list has places for five fields, old and new papers, with LaTeX source and without. For each place the script draws a random month of the era,
opens arXiv's list of that month at a random point and takes the first paper, in random order, that belongs to the field and has (or lacks) LaTeX
source. Among the first three that fit it takes one with an open licence, if there is one; older papers have no licence, so there it is the first.
Papers that an earlier list holds are never drawn again. Only ids and facts about the papers are written.

usage: sample_papers.py --seed N --out list.json [--exclude earlier.json ...] [--tex-per-field 4] [--pdf-per-field 2]
It reads the listing and abstract pages, which arXiv's robots.txt allows, at the pace it asks for: one page every 15 seconds, about 30 minutes."""
import argparse
import json
import pathlib
import random
import re
import sys
import time
import urllib.error
import urllib.request

UA = {"User-Agent": "paper-extract-tests/1.0"}
FIELDS = {"computer science": ["cs"], "mathematics": ["math"], "biology": ["q-bio"], "economics": ["econ"],
          "physics": ["astro-ph", "cond-mat", "hep-th", "hep-ph", "hep-ex", "gr-qc", "quant-ph", "nucl-th", "physics"]}
ERAS = {"old": (1995, 2009), "middle": (2010, 2018), "new": (2019, 2026)}
FIRST_YEAR = {"biology": 2004, "economics": 2018}      # the first full year of these archives
LAST = (2026, 11)
_last = [0.0]


def page(path):
    for attempt in range(4):
        time.sleep(max(0, _last[0] + 15 - time.time()))
        _last[0] = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request("https://arxiv.org" + path, headers=UA), timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return ""
            print(f"arXiv answered {e.code} for {path}; asking again later", file=sys.stderr, flush=True)
            time.sleep(60 * (attempt + 1))
        except OSError as e:
            print(f"{e} for {path}; asking again later", file=sys.stderr, flush=True)
            time.sleep(60 * (attempt + 1))
    sys.exit(f"arXiv did not answer: {path}")


def month_of_papers(rng, field, era):
    """[(id, category, year, has an HTML version)] of up to 100 papers of a random month, in random order."""
    a, b = ERAS[era]
    year, month = rng.randint(max(a, FIRST_YEAR.get(field, a)), b), rng.randint(1, 12)
    if (year, month) > LAST:
        return []
    archive = rng.choice(FIELDS[field])
    listing = page(f"/list/{archive}/{year}-{month:02d}?skip=0&show=100")
    total = int((re.search(r"Total of (\d+) entries", listing) or [0, 0])[1])
    if total > 100:
        listing = page(f"/list/{archive}/{year}-{month:02d}?skip={100 * rng.randrange((total + 99) // 100)}&show=100")
    out = []
    for entry in listing.split("<dt>")[1:]:
        i = re.search(r'href ="/abs/([^"]+)"', entry)
        primary = re.search(r'class="primary-subject">[^<]*\(([\w.-]+)\)', entry)
        if i and primary and primary[1].split(".")[0] == archive:       # not one that is only cross-listed there
            out.append((i[1], primary[1], year, 'title="View HTML"' in entry))
    rng.shuffle(out)
    return out


def facts(pid):
    """(id with its version, has LaTeX source, licence) from the abstract page."""
    t = page(f"/abs/{pid}")
    v = re.findall(r"\[v(\d+)\]", t)
    lic = re.search(r'class="abs-license"><a href="([^"]+)"', t)
    return (f"{pid}v{v[-1]}" if v else pid), "TeX Source" in t, lic[1] if lic else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--out", type=pathlib.Path, required=True)
    ap.add_argument("--exclude", type=pathlib.Path, nargs="*", default=[])
    ap.add_argument("--tex-per-field", type=int, default=4)
    ap.add_argument("--pdf-per-field", type=int, default=2)
    a = ap.parse_args()
    seen = {re.sub(r"v\d+$", "", p["id"]) for f in a.exclude for p in json.loads(f.read_text())["papers"]}
    rng, papers = random.Random(a.seed), []
    for n, field in enumerate(FIELDS):
        eras = [e for e in ERAS if FIRST_YEAR.get(field, 0) <= ERAS[e][1]]
        # each era in turn, starting with the newest; the papers without source start one era later from field to field
        wanted = [(True, eras[-1 - k % len(eras)]) for k in range(a.tex_per_field)] + [(False, eras[-1 - (n + k) % len(eras)]) for k in range(a.pdf_per_field)]
        for has_tex, era in wanted:
            fits, months = [], 0
            while not fits and months < 40:
                months += 1
                for pid, category, year, html in month_of_papers(rng, field, era):
                    if pid in seen or html != has_tex:       # arXiv makes the HTML version from the LaTeX; the abstract page confirms it
                        continue
                    seen.add(pid)
                    vid, tex, licence = facts(pid)
                    if tex == has_tex:
                        fits.append({"id": vid, "field": field, "era": era, "category": category, "year": year, "latex_source": has_tex, "licence": licence})
                    if len(fits) == 3 or fits and (era == "old" or "creativecommons" in (fits[-1]["licence"] or "")):
                        break
            if not fits:
                sys.exit(f"no {era} {field} paper with latex_source={has_tex} in {months} months")
            pick = next((p for p in fits if "creativecommons" in (p["licence"] or "")), fits[0])
            papers.append(pick)
            print(f"{len(papers):3} {pick['id']:22} {field:17} {era:7} {pick['year']} {'LaTeX' if has_tex else 'PDF  '} {pick['licence'] or 'no licence given'}", flush=True)
    a.out.write_text(json.dumps({"seed": a.seed, "drawn": time.strftime("%Y-%m-%d"), "papers": papers}, indent=1) + "\n")


if __name__ == "__main__":
    main()
