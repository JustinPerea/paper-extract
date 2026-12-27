# Shared by PDF assembly and validation. No engine is run here.
import json
import re
from collections import Counter

import pymupdf
from eqlayout import CMEX_CODES, layout as eq_layout
from glyphs import UNKNOWN
from meaning import glyph_check, _letters as meaning_letters
from safetext import esc, fence
from texmath import tex_to_text


def clean_text(t, font=""):
    """A span's text without control codes or private-use glyphs (fonts with no usable character map)."""
    if re.match(r"CMEX|LMMathExtension", font, re.I):
        t = "".join(CMEX_CODES.get(c, c) for c in t)
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f\ue000-\uf8ff]", "", t)


def tidy_latex(tex):
    """Engines emit token-spaced LaTeX (P _ { \\max }, I _ { b a r r i }); whitespace only, meaning unchanged."""
    # text groups print their spaces (\text{ if v has no error }): set aside, joined only when fully letter-spaced
    kept = []
    def keep(m):
        body = m.group(2).strip()
        if re.fullmatch(r"\S(?: \S)+", body):
            body = body.replace(" ", "")
        kept.append(m.group(1).rstrip() + "{" + body + "}")
        return f" \x00{len(kept) - 1}\x00 "
    tex = re.sub(r"(\\(?:text|textrm|textit|textbf|mbox)\s*)\{([^{}]*)\}", keep, tex)
    tex = re.sub(r"\{((?: ?[A-Za-z]){3,}) ?\}", lambda m: "{" + m.group(1).replace(" ", "") + "}", tex)
    tex = re.sub(r"\s*([_^])\s*", r"\1", tex)
    tex = re.sub(r"([_^{])\s+", r"\1", tex)
    tex = re.sub(r"\s+\}", "}", tex)
    # math-italic words come letter-spaced (I n v e s t m e n t); in math mode the spacing is not printed
    tex = re.sub(r"(?<![\\A-Za-z])[A-Za-z](?:[ ]+[A-Za-z](?![A-Za-z]))+",
                 lambda m: m.group(0).replace(" ", ""), tex)
    # upright names and spaced digits print without the spaces too: \mathrm{L 2 n o r m} → L2norm, 1 0^4 → 10^4
    tex = re.sub(r"(\\(?:mathrm|operatorname|mathit|mathbf)\s*)\{([A-Za-z0-9 ]+)\}",
                 lambda m: m.group(1).rstrip() + "{" + m.group(2).replace(" ", "") + "}", tex)
    tex = re.sub(r"(?<![\\A-Za-z\d])\d(?: +\d)+(?!\d)", lambda m: m.group(0).replace(" ", ""), tex)
    tex = re.sub(r"(?<![\w.])(\d+) ?\. ?(\d+)(?![\w.])", r"\1.\2", tex)       # 0 . 5 → 0.5
    # letters and digits spaced apart print as one run (L 2 norm → L2norm); a command name keeps its space (\sum k)
    toks = re.findall(r"\\[A-Za-z]+|\\.|\s+|[A-Za-z0-9]+|.", tex)
    out = []
    for k, t in enumerate(toks):
        if t.isspace() and 0 < k < len(toks) - 1 and re.fullmatch(r"[A-Za-z0-9]+", toks[k - 1]) \
                and re.fullmatch(r"[A-Za-z0-9]+", toks[k + 1]) and not (k >= 2 and toks[k - 2] == "\\"):
            continue
        out.append(t)
    tex = " ".join("".join(out).split())
    tex = re.sub(r"\s*\x00(\d+)\x00\s*", lambda m: " " + kept[int(m.group(1))] + " ", tex).strip()
    return re.sub(r"\s+([_^])", r"\1", tex)


# Characters an engine confuses that the PDF's glyphs settle: (printed, proposed, pattern in the LaTeX, replacement).
# A correction is applied only when the check's difference is exactly those characters, one for one.
CONFUSABLE = [("⋆", "*", r"(?<![\\A-Za-z])\*", lambda tex: r"\\star "),
              ("I", "l", r"(?<![\\A-Za-z])l(?![A-Za-z])", lambda tex: "I"),
              (">", "→", r"\\(?:rightarrow|to)(?![A-Za-z])\s*", lambda tex: "> "),
              # a calligraphic V read as nu: written as the display's other V's are
              ("V", "ν", r"\\nu(?![A-Za-z])\s*", lambda tex: r"\\mathcal{V} " if re.search(r"\\mathcal\s*\{\s*V\s*\}", tex) else "V ")]


def repair_proposal(tex, glyphs, checked, tags, unmapped):
    """Narrow corrections of an engine's LaTeX that the printed glyphs settle: confusable characters (* for ⋆, l for
    I), a printed underscore read as a subscript minus (PCC_{-} spot for PCC_spot), and words cut short or missing a
    letter where the printed run of letters supplies exactly the missing ones (I_{barri} → I_{barrier}, Muti →
    Multi). Returns (repaired LaTeX, [changes]) when the repaired proposal passes the full glyph check, else None."""
    changes = []
    ok, miss, extra = glyph_check(tex_to_text(tex), checked, tags, unmapped)
    miss = Counter({k: v for k, v in miss.items() if not k.startswith("word")})
    extra = Counter(extra)
    # the engine copied the printed tag (also one printed outside the display's box) and invented something after it
    # (ResNet: "(1) \quad c/e")
    for t in tags or re.findall(r"\\q?quad\s*\(\s*(\d+[a-z]?)\s*\)", tex):
        m = re.search(rf"(?:\\q?quad\s*)?(?:\\tag\{{{re.escape(t)}\}}|\(\s*{re.escape(t)}\s*\))", tex)
        if m and tex[m.end():].strip():
            rest = Counter(c for c in tex_to_text(tex[m.end():]) if c.isalnum() or c in extra)   # "\\" renders as ";"
            if rest and not (rest - extra):
                changes.append(f"text after the copied tag ({t}) dropped (characters {', '.join(sorted(rest.elements()))})")
                tex, extra = tex[:m.start()].rstrip(), extra - rest
    for printed, proposed, pat, rep in CONFUSABLE:
        n = len(re.findall(pat, tex))
        if n and miss[printed] >= n and extra[proposed] == n:
            tex = re.sub(pat, rep(tex), tex)
            miss[printed] -= n; extra[proposed] -= n
            changes.append(f"{proposed} → {printed} (×{n})" if n > 1 else f"{proposed} → {printed}")
    # a printed name with an underscore (pcc_ct, cos_spot) read as a subscript, its first part sometimes spelled
    # with letters swapped: \ pc {c}_{-} ct, \cos_{S} spot, \text{spare}_{-} ct
    for a, b in sorted(set(re.findall(r"(?<![A-Za-z])([A-Za-z]{2,})_([A-Za-z]{2,})(?![A-Za-z])", glyphs))):
        pat = re.compile(r"(?:\\(?:text|mathrm|operatorname)\s*\{\s*|\\\s+|\\(?=[A-Za-z]))?((?:[A-Za-z]\s*[{}]?\s*)+?)\}?\s*_\s*"
                         r"\{\s*[^{}]{0,2}\}\s*" + re.escape(b) + r"(?![A-Za-z])")
        for m in reversed(list(pat.finditer(tex))):
            got = re.sub(r"[^A-Za-z]", "", m.group(1))
            if sorted(got) == sorted(a):
                tex = tex[:m.start()] + rf"\mathrm{{{a}\_{b}}}" + tex[m.end():]
                changes.append(f"{got}, subscript, {b} → printed name {a}_{b}")
    n = len(re.findall(r"_\{[^{}]*?,\s*\}", tex))
    if n and miss["·"] >= n:          # an empty slot after a comma in a subscript where the print has a centred dot
        tex = re.sub(r"(_\{[^{}]*?,)\s*\}", r"\1 \\cdot}", tex)
        miss["·"] -= n
        changes.append(f"empty subscript slot → printed · (×{n})" if n > 1 else "empty subscript slot → printed ·")
    n = len(re.findall(r"_\{-\}\s*", tex))
    if n and extra["-"] >= n and glyphs.count("_") >= n:
        tex = re.sub(r"_\{-\}\s*", r"\\_", tex)
        extra["-"] -= n
        changes.append(f"subscript minus → printed underscore (×{n})" if n > 1 else "subscript minus → printed underscore")
    runs = re.findall(r"[^\W\d_]+", re.sub(r"\s+", "", meaning_letters(glyphs)))
    for w in sorted(set(re.findall(r"(?<![\\A-Za-z])[A-Za-z]{3,}(?![A-Za-z])", tex)), key=len, reverse=True):
        if not +miss:
            break
        best = None
        for run in runs:
            for a in range(len(run)):      # w as a subsequence of the run starting at a, gaps filled by missing letters
                if run[a] != w[0]:
                    continue
                k, b = 0, a
                while b < len(run) and k < len(w):
                    k += run[b] == w[k]
                    b += 1
                if k < len(w):
                    continue
                inserted = Counter(run[a:b]) - Counter(w)
                while b < len(run) and miss[run[b]] - inserted[run[b]] > 0:       # letters cut off at the end
                    inserted[run[b]] += 1
                    b += 1
                cand = run[a:b]
                if cand != w and not (inserted - miss) and (best is None or len(cand) < len(best)):
                    best = cand
        uses = len(re.findall(rf"(?<![\\A-Za-z]){w}(?![A-Za-z])", tex))
        if best:
            need = Counter({c: n * uses for c, n in (Counter(best) - Counter(w)).items()})
            if not (need - miss):
                tex = re.sub(rf"(?<![\\A-Za-z]){w}(?![A-Za-z])", best, tex)
                miss -= need
                changes.append(f"{w} → {best}" + (f" (×{uses})" if uses > 1 else ""))
    if not changes:
        return None
    ok, _, _ = glyph_check(tex_to_text(tex), checked, tags, unmapped)
    return (tex, changes) if ok else None


def record(page, r, eid, tags, proposals, engine):
    # Use the same page, display box and original proposal to reproduce the complete repair history.
    pno = page.number
    # glyphs as the page's own text lines print them, the reading validate.py matches against (layout span order can
    # split a subscript from its base: "𝐼 𝜎 median" where the page text has "𝐼median")
    box = r + (-1, -1, 1, 1)
    lines = [l for blk in page.get_text("dict")["blocks"] for l in blk.get("lines", [])
             if pymupdf.Rect(l["bbox"]).intersect(box).get_area() > 0.5 * pymupdf.Rect(l["bbox"]).get_area()]
    for l in lines:
        for s in l["spans"]:
            s["text"] = clean_text(s["text"], s["font"])
    glyphs = " ".join(" ".join("".join(s["text"] for s in l["spans"]) for l in lines).split())
    # glyphs the text layer maps to no character (⍰, see glyphs.py) are left out of the check and counted; a
    # proposal that fails on such a display cannot be told apart from a wrong one, so it is reported as unverifiable
    unmapped = glyphs.count(UNKNOWN)
    broken = unmapped > 0
    checked = " ".join(glyphs.replace(UNKNOWN, " ").split())
    for t in tags:
        glyphs = re.sub(rf"\s*\({re.escape(t)}\)\s*", " ", glyphs).strip()
        checked = re.sub(rf"\s*\({re.escape(t)}\)\s*", " ", checked).strip()
    if not tags:
        m = re.search(r"\((\d+[a-z]?)\)\s*$", glyphs)
        if m:
            tags, glyphs = [m.group(1)], glyphs[:m.start()].strip()
            checked = re.sub(r"\(\d+[a-z]?\)\s*$", "", checked).strip()
    prop, check = None, None
    if proposals is not None:
        cands = [f for f in proposals if f["page"] == pno + 1]
        def overlap(f):
            q = pymupdf.Rect(f["bbox"]) & r
            return 0 if q.is_empty else q.get_area() / max((pymupdf.Rect(f["bbox"]) | r).get_area(), 1e-6)
        best = max(cands, key=overlap, default=None)
        if best and overlap(best) > 0.3:
            prop = tidy_latex(best["latex"])
            for t in tags:    # the engine may copy the printed tag; the block adds it once
                prop = re.sub(rf"(?:\s*&)*\s*(?:\\q?quad\s*)?(?:\\tag\{{{re.escape(t)}\}}|\(\s*{re.escape(t)}\s*\))\s*$", "", prop)
            ok, miss, extra = glyph_check(tex_to_text(prop), checked, tags, unmapped)
            fixed = None if ok else repair_proposal(prop, glyphs, checked, tags, unmapped)
            if fixed:
                engine_raw, (prop, repairs) = prop, fixed
                ok, miss, extra = glyph_check(tex_to_text(prop), checked, tags, unmapped)
            # "partial": passes only with the display's unknown glyphs left out of the check
            check = {"ok": ok, "status": ("partial" if unmapped else "match") if ok else "unverifiable" if broken else "mismatch",
                     "missing": miss, "extra": extra, "unmapped_glyphs": unmapped,
                     "repairs": fixed[1] if fixed else [], "engine_latex": engine_raw if fixed else None}
    num = tags[0] if tags else None
    return {"id": eid, "number": num, "numbers": tags, "page": str(pno + 1),
            "bbox": [round(v, 1) for v in r], "glyphs": glyphs, "latex": None,
            "glyphs_checked": checked, "glyphs_unmapped": unmapped,
            "latex_proposal": prop, "latex_proposal_engine": engine if prop else None,
            "proposal_check": check, "crop": f"equations/{eid}.png"}


def block(eid, tags, rendering, note):
    head = (f"**Eq. ({tags[0]}).**" if len(tags) == 1 else f"**Eq. ({tags[0]}) to ({tags[-1]}).**" if tags
            else f"**Unnumbered equation ({eid}).**")
    tagtxt = f" ({tags[0]})" if len(tags) == 1 else "\n@@TAGS@@" if tags else ""
    if len(tags) > 1:           # one number to each line when there are as many lines, else each on a line of its own after the formulas
        rows = rendering.split("\n")
        rendering = "\n".join(f"{r} ({t})" for r, t in zip(rows, tags)) if len(rows) == len(tags) else "\n".join([*rows, *(f" ({t})" for t in tags)])
    return f"{head}\n\n{fence(rendering + tagtxt)}\n\n{note}"


def proposal_block(e):
    prop, check = e["latex_proposal"], e["proposal_check"]
    engine, unmapped = e["latex_proposal_engine"], e["glyphs_unmapped"]
    rendering = " ".join(tex_to_text(prop).split())
    n_extra = sum(check["extra"].values())
    partial = (f" except {unmapped} glyph{'s' if unmapped > 1 else ''} the PDF text layer maps to no character "
               f"(shown as {UNKNOWN}), which {'were' if unmapped > 1 else 'was'} left out of the check"
               + (f" ({n_extra} unchecked character{'s' if n_extra > 1 else ''} of the rendering stand for them)"
                  if n_extra else "")) if unmapped else ""
    fix = (f" after {len(check['repairs'])} correction{'s' if len(check['repairs']) > 1 else ''} taken from the printed "
           f"glyphs ({esc('; '.join(check['repairs']))}; the engine's original LaTeX is in `equations.json`)") if check["repairs"] else ""
    note = (f"*Automatic rendering{' (partly checked)' if unmapped else ''}: LaTeX proposed by {engine}{fix}; its letters, digits and operators match the glyphs "
            f"the PDF prints for this display{partial}{'' if unmapped else ', and its words are printed in the same letter order'}. "
            f"Crop: `{e['crop']}`.*")
    return block(e["id"], e["numbers"], rendering, note)


def display_text(page, box, glyphs, checked, tags, unmapped):
    """The display rebuilt from glyph positions (eqlayout.py) if it still holds exactly the printed glyphs, else the
    glyphs in text-layer order. Returns (text, how it was made)."""
    lay = eq_layout(page, box)
    for t in tags:
        lay = re.sub(rf"[ \t]*\(\s*{re.escape(t)}\s*\)[ \t]*$", "", lay, flags=re.M)
    lay = lay.strip()
    if lay and glyph_check(lay, checked, tags, unmapped)[0]:
        return lay, ("the glyphs the PDF prints, placed by where it draws them: scripts (_ ^), limits, fractions "
                     "((a)/(b)), radicals (√) and stacked cases ({ row ; row }) are inferred from glyph positions and "
                     "sizes, not read from a source; its letters, digits and operators match the printed glyphs (check "
                     "the structure against the crop)")
    return glyphs, "the glyphs the PDF prints, in text-layer order; fractions, scripts and stacking are lost"


def automatic_block(page, r, e, engine):
    # Derive the rendering method from the page and proposal so validation can compare it with the saved choice.
    check = e["proposal_check"]
    if check and check["ok"]:
        return "proposal", proposal_block(e)
    tags, glyphs, unmapped = e["numbers"], e["glyphs"], e["glyphs_unmapped"]
    rendering, placed = display_text(page, r + (-1, -1, 1, 1), glyphs, e["glyphs_checked"], tags, unmapped)
    kind = "layout" if rendering != glyphs else "glyph order"
    if check and check["status"] == "unverifiable":
        note = (f"*Automatic rendering: {placed}. {unmapped} of this display's glyphs map to no character in the PDF "
                f"text layer (shown as {UNKNOWN}), so the LaTeX proposed by {engine} could not be fully checked against "
                f"it. Read the crop: `{e['crop']}`.*\n\n"
                "Unverified LaTeX proposal (not checked; compare with the crop before use):\n\n" + fence(e["latex_proposal"], "latex"))
    else:
        why = (f"the LaTeX proposed by {engine} did not match the PDF glyphs (missing "
               + esc(json.dumps(check["missing"], ensure_ascii=False)) + ", extra " + esc(json.dumps(check["extra"], ensure_ascii=False))
               + ")") if check else "there is no LaTeX proposal for this display"
        note = f"*Automatic rendering: {placed}. Not engine LaTeX: {why}. Crop: `{e['crop']}`.*"
    return kind, block(e["id"], tags, rendering, note)


def at_index(lines, obj, expected):
    # Return the one-based attribution line. Older indexes end at the closing fence.
    # Both forms must publish the complete display, blank line and exact attribution.
    first = obj["line_start"] - 1
    wanted = expected.split("\n")
    end = first + len(wanted)
    if not 0 <= first < end <= len(lines) or lines[first:end] != wanted:
        return None
    if obj["line_end"] == end or (obj["line_end"] == end - 2 and wanted[-3:-1] == ["```", ""]):
        return end
    return None
