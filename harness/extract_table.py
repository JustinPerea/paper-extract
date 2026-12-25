#!/usr/bin/env python3
"""Multi-paper structured schema extraction over verified paper-extract bundles.

Extracts user-defined columns across one or more verified `out/` paper bundles using
tool-calling LLMs (via OpenRouter), then deterministically verifies every supporting
quote verbatim against the paper's bundle files and emits JSON, CSV, and an
interactive self-contained HTML evidence matrix.
"""
import argparse
import concurrent.futures
import csv
import dataclasses
import datetime
import html as html_lib
import json
import os
import pathlib
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

HARNESS = pathlib.Path(__file__).resolve().parent
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))
import numtrace  # noqa: E402
from safetext import PUNCTUATION  # noqa: E402

REPO = HARNESS.parent
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "anthropic/claude-haiku-5.5"


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "_", str(name).strip().lower()).strip("_")
    return s or "col"


def load_schema(schema_path: str | None = None, cols: list[str] | None = None, title: str | None = None) -> dict:
    """Load extraction schema from JSON file and/or inline --cols 'name:description' specs."""
    columns = []
    schema_title = title or "Paper Extraction Matrix"
    if schema_path:
        raw = json.loads(pathlib.Path(schema_path).read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            if raw.get("title") and not title:
                schema_title = str(raw["title"])
            raw_cols = raw.get("columns") or []
        elif isinstance(raw, list):
            raw_cols = raw
        else:
            raise ValueError("Schema JSON must be a list of columns or an object with a 'columns' list")
        for c in raw_cols:
            if isinstance(c, str):
                cid = _slugify(c)
                columns.append({"id": cid, "label": c, "description": c, "type": "text"})
            elif isinstance(c, dict):
                label = str(c.get("label") or c.get("name") or c.get("id") or "").strip()
                cid = _slugify(str(c.get("id") or label))
                desc = str(c.get("description") or label).strip()
                ctype = str(c.get("type") or "text").strip()
                columns.append({"id": cid, "label": label or cid, "description": desc, "type": ctype})
    for spec in cols or []:
        if ":" in spec:
            head, desc = spec.split(":", 1)
            label = head.strip()
            desc = desc.strip() or label
        else:
            label = spec.strip()
            desc = label
        cid = _slugify(label)
        columns.append({"id": cid, "label": label, "description": desc, "type": "text"})

    if not columns:
        raise ValueError("No extraction columns specified (provide --schema and/or --cols)")

    # Deduplicate column IDs deterministically
    seen: dict[str, int] = {}
    for col in columns:
        base = col["id"]
        if base in seen:
            seen[base] += 1
            col["id"] = f"{base}_{seen[base]}"
        else:
            seen[base] = 1
    return {"title": schema_title, "columns": columns}


def _safe_path(root: pathlib.Path, rel: str) -> pathlib.Path:
    base = root.resolve()
    p = (base / str(rel).lstrip("/")).resolve()
    if not p.is_relative_to(base):
        raise ValueError(f"Path outside bundle root: {rel}")
    return p


def _list_bundle_files(out_dir: pathlib.Path, bundle: str = "slim") -> list[str]:
    """List readable text/structured files inside a paper's out/ directory."""
    allowed_ext = {".md", ".txt", ".json", ".csv"}
    files = []
    # measured chart values come last, so that their many rows do not fill a search before the text is reached
    for p in sorted(out_dir.rglob("*"), key=lambda p: (p.relative_to(out_dir).parts[0] == "charts", p)):
        if not p.is_file() or p.suffix.lower() not in allowed_ext:
            continue
        rel = str(p.relative_to(out_dir))
        if rel.startswith("charts/") and rel.endswith(".json"):      # the same values as the CSV
            continue
        if rel == "validation_report.md":
            continue
        if bundle == "slim" and rel == "paper.md":
            continue
        files.append(rel)
    return files


def _read_bundle_file(out_dir: pathlib.Path, rel: str, offset: int = 1, limit: int = 250, bundle: str = "slim") -> str:
    if bundle == "slim" and rel.lstrip("/") == "paper.md":
        return "ERROR: paper.md is excluded in slim mode; read paper.slim.md, index.json, parts/*.md, tables/*.csv, figures/*.json, or charts/*.csv."
    p = _safe_path(out_dir, rel)
    if not p.is_file():
        return f"ERROR: file not found: {rel}"
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    start = max(1, int(offset or 1))
    lim = max(1, min(600, int(limit or 250)))
    chunk = lines[start - 1 : start - 1 + lim]
    header = f"[{rel} lines {start}-{start + len(chunk) - 1} of {len(lines)}]\n"
    body = "\n".join(f"L{start + i}: {ln}" for i, ln in enumerate(chunk))
    return header + body


def _grep_bundle_files(
    out_dir: pathlib.Path,
    pattern: str,
    rel_path: str = ".",
    max_matches: int = 40,
    bundle: str = "slim",
) -> str:
    if not pattern:
        return "ERROR: empty pattern"
    try:
        rx = re.compile(pattern, re.I)
    except re.error:
        rx = re.compile(re.escape(pattern), re.I)
    max_m = max(1, min(100, int(max_matches or 40)))
    base = _safe_path(out_dir, rel_path or ".")
    allowed = set(_list_bundle_files(out_dir, bundle=bundle))
    targets = []
    if base.is_file():
        rel = str(base.relative_to(out_dir.resolve()))
        if rel in allowed:
            targets.append((rel, base))
    elif base.is_dir():
        for rel in sorted(allowed):
            p = (out_dir / rel).resolve()
            if p.is_relative_to(base):
                targets.append((rel, p))
    hits = []
    for rel, p in targets:
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except Exception:
            continue
        for i, ln in enumerate(lines, 1):
            if rx.search(ln):
                hits.append(f"{rel}:L{i}: {ln[:220]}")
                if len(hits) >= max_m:
                    break
        if len(hits) >= max_m:
            break
    if not hits:
        return f"No matches for {pattern!r} in {rel_path!r}"
    return "\n".join(hits)


# ---------------- Deterministic verbatim-quote verification ----------------

_CHAR_TRANSLATE = str.maketrans({
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "-",
    "\u2212": "-",
    "\u00a0": " ",
})


def _normalize_with_map(text: str) -> tuple[str, list[int]]:
    """Normalize typography/whitespace/markdown emphasis and track each char's original index."""
    t = text.translate(_CHAR_TRANSLATE)
    out_chars: list[str] = []
    idx_map: list[int] = []
    prev_space = True
    i = 0
    n = len(t)
    while i < n:
        ch = t[i]
        # Skip markdown bold/italic delimiters (** or __) and inline backticks
        if ch in ("*", "`") or ch == "\\" and i + 1 < n and t[i + 1] in PUNCTUATION:          # also a backslash that only protects the next character: \<EOS> is <EOS>
            i += 1
            continue
        if ch.isspace():
            if not prev_space:
                out_chars.append(" ")
                idx_map.append(i)
                prev_space = True
            i += 1
            continue
        out_chars.append(ch.lower())
        idx_map.append(i)
        prev_space = False
        i += 1
    if out_chars and out_chars[-1] == " ":
        out_chars.pop()
        idx_map.pop()
    return "".join(out_chars), idx_map


def _line_of_offset(text: str, pos: int) -> int:
    return text.count("\n", 0, max(0, pos)) + 1


def _find_section_heading(lines: list[str], line_num: int) -> str:
    for i in range(min(len(lines), line_num) - 1, -1, -1):
        s = lines[i].strip()
        if s.startswith("#"):
            return s.lstrip("#").strip()
    return ""


def _slice_context(lines: list[str], line_start: int, line_end: int, pad: int = 3) -> list[dict]:
    lo = max(1, line_start - pad)
    hi = min(len(lines), line_end + pad)
    return [
        {"line": ln, "text": lines[ln - 1], "highlight": line_start <= ln <= line_end}
        for ln in range(lo, hi + 1)
    ]


_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "are", "was", "were", "have", "has",
    "not", "but", "into", "over", "under", "about", "using", "used", "based", "only", "more",
    "less", "than", "each", "both", "all", "its", "our", "their", "paper", "model", "method",
}

_AGENT_SECTION_RE = re.compile(
    r"^(?:about this file|overview\s*\(written during extraction|extraction notes?)\b",
    re.I,
)


_NEGATION_RE = re.compile(r"\b(?:not|never|without|cannot|neither|nor|no|none|fail(?:s|ed)?)\b|n't\b", re.I)
_OPPOSITES = [
    (r"increas\w*|rises?|rose|gains?", r"decreas\w*|reduc\w*|drop(?:s|ped)?|declin\w*"),
    (r"higher|highest", r"lower|lowest"), (r"more", r"less|fewer"), (r"faster|fastest", r"slower|slowest"),
    (r"better|best", r"worse|worst"), (r"larger|largest|greater|bigger", r"smaller|smallest"),
    (r"above", r"below"), (r"positive\w*", r"negative\w*"), (r"effective\w*", r"ineffective\w*"),
    (r"significant\w*", r"insignificant\w*"), (r"outperform\w*", r"underperform\w*"),
]
_REDUCTION_RE = re.compile(r"\b(?:reduc|decreas|lower|drop|declin|loss|less|fewer|faster|shorter|below|worse|down)\w*", re.I)
_YES_NO = {"yes", "no", "true", "false", "n/a", "na"}


def _agent_line_set(out_dir: pathlib.Path) -> set[str]:
    """Lines the agent files contributed to the bundle (assemblers publish those files line for line)."""
    adir = pathlib.Path(out_dir).resolve().parent / "agent"
    lines: set[str] = set()
    if adir.is_dir():
        for p in adir.rglob("*.md"):
            lines.update(s for ln in p.read_text(encoding="utf-8", errors="replace").splitlines() if (s := ln.strip()))
    return lines


def _classify_source_kind(
    rel: str, lines: list[str], line_start: int, section: str, line_end: int | None = None,
    out_dir: pathlib.Path | None = None,
) -> str:
    """Tag where a matched quote sits: printed paper text/tables, a chart measurement, or text an agent wrote."""
    if rel.startswith("charts/"):
        return "chart_measurement"
    if rel.startswith("figures/"):
        agent_copy = out_dir is not None and (pathlib.Path(out_dir).resolve().parent / "agent/data" / pathlib.Path(rel).name).exists()
        return "agent_note" if agent_copy else "chart_measurement"
    if out_dir is not None:
        # a table's separator row or a code fence is the same line in every file
        hit = [s for ln in lines[line_start - 1:line_end or line_start] if re.search(r"\w", s := ln.strip()) and not s.startswith("```")]
        agent_lines = _agent_line_set(out_dir)
        if hit and any(s in agent_lines for s in hit):
            return "agent_note"
    if rel.startswith("tables/") or rel.endswith(".csv"):
        return "paper_verbatim"
    if _AGENT_SECTION_RE.match((section or "").strip()):
        return "agent_note"
    lo = max(0, line_start - 15)
    window = "\n".join(lines[lo:line_start]).lower()
    if "explanation added during extraction" in window or "written during extraction" in window:
        return "agent_note"
    return "paper_verbatim"


def _negated(text: str, word: str) -> bool:
    """Is `word` within three words after a negation in the same clause of `text`?"""
    for m in re.finditer(rf"\b{re.escape(word)}", text):
        clause = re.split(r"[;,:!?]|\.(?!\d)", text[:m.start()])[-1]
        before = " ".join(re.findall(r"[\w']+", clause)[-3:])
        if _NEGATION_RE.search(before) and not re.search(r"\bnot only\b", before):
            return True
    return False


def _polarity_conflict(val_norm: str, quote_norm: str) -> str:
    """The value says the opposite of its quote: a dropped or added "not", or the opposite direction word."""
    toks = [t for t in re.findall(r"[a-z]{4,}", val_norm) if t not in _STOPWORDS]
    for t in toks:
        in_quote = re.search(rf"\b{re.escape(t)}", quote_norm)
        if in_quote and _negated(quote_norm, t) and not _NEGATION_RE.search(val_norm):
            return f"the quote negates {t!r} but the value does not"
        if in_quote and _negated(val_norm, t) and not _NEGATION_RE.search(quote_norm):
            return f"the value negates {t!r} but the quote does not"
    for pos, neg in _OPPOSITES:
        for a, b in ((pos, neg), (neg, pos)):
            if (re.search(rf"\b(?:{a})\b", val_norm) and re.search(rf"\b(?:{b})\b", quote_norm)
                    and not re.search(rf"\b(?:{a})\b", quote_norm) and not re.search(rf"\b(?:{b})\b", val_norm)
                    and not _NEGATION_RE.search(val_norm) and not _NEGATION_RE.search(quote_norm)):
                return f"the value says {re.search(rf'(?:{a})', val_norm).group()!r} but the quote says {re.search(rf'(?:{b})', quote_norm).group()!r}"
    return ""


def _supports(value: str, vn: numtrace.Num, source: str, s: numtrace.Num, cue: str) -> bool:
    """Does number `s` of `source` support number `vn` of `value`? A name and its number may be joined by a space, a
    hyphen or nothing: WMT 2014, WMT-2014 and WMT2014 are the same."""
    if numtrace.value_match(vn, s, cue):
        return True
    if not (vn.prefix or s.prefix):
        return False
    name = lambda text, n: (m := re.search(r"([^\W\d_][\w.]*)[-_ ]?$", numtrace.normalize(text)[:n.start])) and m.group(1).lower()
    return bool(name(value, vn)) and name(value, vn) == name(source, s) and numtrace.value_match(
        dataclasses.replace(vn, prefix=""), dataclasses.replace(s, prefix=""), cue)


def _check_value_grounded(value: str, quote: str, context: list[dict]) -> tuple[bool, str]:
    """Check that `quote` itself supports the extracted `value`: every number whole and with its sign, no reversed
    meaning, and most of the words of a text value. Nearby lines only name units and help identify a text value."""
    val = (value or "").strip()
    if not val or val.upper() == "NOT FOUND":
        return True, ""
    val_norm, _ = _normalize_with_map(val)
    quote_norm, _ = _normalize_with_map(quote)
    ctx_raw = "\n".join(c.get("text", "") for c in (context or []))
    cue = quote + "\n" + ctx_raw

    val_nums = numtrace.parse(val)
    if val_nums:
        q_nums = numtrace.parse(quote, words=True)
        direction = bool(_REDUCTION_RE.search(val) or _REDUCTION_RE.search(quote))
        missing, signs = [], []
        for vn in val_nums:
            hits = [s for s in q_nums if _supports(val, vn, quote, s, cue)]
            if not hits:
                missing.append(vn)
            elif not direction and all(s.negative != vn.negative for s in hits):
                signs.append(vn.text)
        if missing:
            near = numtrace.parse(ctx_raw, words=True)
            nearby = [n.text for n in missing if any(_supports(val, n, ctx_raw, s, cue) for s in near)]
            reason = f"numeric value(s) {[n.text for n in missing]} not in the matched quote"
            if nearby:
                reason += f"; {nearby} appear(s) on a nearby line, so quote the line that states it"
            return False, reason
        if signs:
            return False, f"numeric value(s) {signs} have the opposite sign in the matched quote"
    conflict = _polarity_conflict(val_norm, quote_norm)
    if conflict:
        return False, conflict
    if not val_nums and val_norm.strip(" .") not in _YES_NO:
        toks = list(dict.fromkeys(t for t in re.findall(r"[a-z0-9]{3,}", val_norm) if t not in _STOPWORDS))
        if toks:
            ev_norm, _ = _normalize_with_map(cue)
            missing_toks = [t for t in toks if not re.search(rf"\b{re.escape(t[:5] if len(t) > 6 else t)}", ev_norm)]
            if len(missing_toks) * 2 > len(toks):
                return False, f"value words {missing_toks[:5]} not found in matched quote/context"
    return True, ""


def verify_quote(
    out_dir: pathlib.Path,
    quote: str,
    source_file: str | None = None,
    value: str = "",
) -> dict:
    """Deterministically verify that `quote` occurs verbatim (or whitespace-normalized) in `out_dir`
    and that `value` is grounded in the matched quote/context."""
    q = (quote or "").strip()
    val = (value or "").strip()
    if val.upper() == "NOT FOUND" and not q:
        return {
            "status": "not_found",
            "verified": None,
            "source_kind": None,
            "matched_file": None,
            "line_start": None,
            "line_end": None,
            "section": "",
            "context": [],
        }
    if len(re.sub(r"\s+", "", q)) < 6:
        return {
            "status": "missing_quote",
            "verified": False,
            "source_kind": None,
            "matched_file": None,
            "line_start": None,
            "line_end": None,
            "section": "",
            "context": [],
        }

    # Build ordered candidate files: declared source_file first, then paper.slim.md, parts/, tables/, paper.md, rest
    all_files = _list_bundle_files(out_dir, bundle="full")
    ordered: list[str] = []
    if source_file:
        clean_src = str(source_file).strip().lstrip("/")
        if clean_src.startswith("out/"):
            clean_src = clean_src[4:]
        if clean_src in all_files:
            ordered.append(clean_src)
    priority = [f for f in ("paper.slim.md", "paper.md") if f in all_files]
    rest = [f for f in all_files if f not in priority and f not in ordered]
    for f in priority + rest:
        if f not in ordered:
            ordered.append(f)

    def _finalize(status: str, rel: str, lines: list[str], l_start: int, l_end: int) -> dict:
        sec = _find_section_heading(lines, l_start)
        ctx = _slice_context(lines, l_start, l_end)
        skind = _classify_source_kind(rel, lines, l_start, sec, l_end, out_dir)
        ok_val, reason = _check_value_grounded(val, q, ctx)
        if not ok_val:
            return {
                "status": "value_mismatch",
                "verified": False,
                "source_kind": skind,
                "mismatch_reason": reason,
                "matched_file": rel,
                "line_start": l_start,
                "line_end": l_end,
                "section": sec,
                "context": ctx,
            }
        return {
            "status": status,
            "verified": True,
            "source_kind": skind,
            "matched_file": rel,
            "line_start": l_start,
            "line_end": l_end,
            "section": sec,
            "context": ctx,
        }

    # Pass 1: exact literal substring match (preferring paper_verbatim over agent_note)
    fallback_hit = None
    for rel in ordered:
        raw = (out_dir / rel).read_text(encoding="utf-8", errors="replace")
        pos = raw.find(q)
        while pos != -1:
            lines = raw.splitlines()
            l_start = _line_of_offset(raw, pos)
            l_end = _line_of_offset(raw, pos + len(q) - 1)
            hit = _finalize("exact", rel, lines, l_start, l_end)
            if hit["source_kind"] == "paper_verbatim":
                return hit
            if fallback_hit is None:
                fallback_hit = hit
            pos = raw.find(q, pos + 1)
    if fallback_hit is not None:
        return fallback_hit

    # Pass 2: whitespace, typography, and markdown-emphasis normalized match
    norm_q, _ = _normalize_with_map(q)
    if len(norm_q) >= 6:
        for rel in ordered:
            if rel.startswith("charts/") and rel != ordered[0]:
                continue          # megabytes of rows: a quote from one names its file, and an exact copy was looked for above
            raw = (out_dir / rel).read_text(encoding="utf-8", errors="replace")
            norm_raw, idx_map = _normalize_with_map(raw)
            pos = norm_raw.find(norm_q)
            while pos != -1:
                orig_start = idx_map[pos]
                orig_end = idx_map[pos + len(norm_q) - 1]
                lines = raw.splitlines()
                l_start = _line_of_offset(raw, orig_start)
                l_end = _line_of_offset(raw, orig_end)
                hit = _finalize("normalized", rel, lines, l_start, l_end)
                if hit["source_kind"] == "paper_verbatim":
                    return hit
                if fallback_hit is None:
                    fallback_hit = hit
                pos = norm_raw.find(norm_q, pos + 1)
        if fallback_hit is not None:
            return fallback_hit

    return {
        "status": "unverified",
        "verified": False,
        "source_kind": None,
        "matched_file": None,
        "line_start": None,
        "line_end": None,
        "section": "",
        "context": [],
    }


# ---------------- OpenRouter API + per-paper tool-calling loop ----------------

def _or_call(payload: dict, api_key: str, retries: int = 6, before_retry=None) -> dict:
    """The answer to one request. A try that gets no answer, or an error of the server, may still be charged: before_retry(charged) is called before each further try, so that
    the money for it is set aside again, and an error it raises ends the call. What was lost is counted in lost_calls, of the answer or of the error, unless before_retry counts it."""
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    last_err, lost = None, 0
    for attempt in range(retries):
        req = urllib.request.Request(OPENROUTER_URL, data=body, headers=headers, method="POST")
        charged, wait = False, 2.0 * (attempt + 1)
        try:
            with urllib.request.urlopen(req, timeout=240) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")[:500]
            last_err = RuntimeError(f"HTTP {e.code}: {err_body}")
            charged = e.code >= 500 or e.code == 408
            if e.code == 402 and "in_flight" in err_body:
                wait = min(float(e.headers.get("Retry-After") or 30), 90.0)
            elif e.code in (429, 500, 502, 503, 504):
                wait = min(float(e.headers.get("Retry-After") or wait), 60.0)
            else:
                last_err.lost_calls = lost + charged
                raise last_err
        except Exception as e:
            last_err, charged = e, True          # sent, but no answer came
        else:
            err_obj = data.get("error") if isinstance(data, dict) else None
            if not err_obj or data.get("choices"):
                if lost and isinstance(data, dict):
                    data["lost_calls"] = lost
                return data
            code = int(err_obj.get("code") or 0) if isinstance(err_obj, dict) and str(err_obj.get("code") or "").isdigit() else 0
            last_err = RuntimeError(f"OpenRouter JSON error {code}: {str(err_obj)[:300]}")
            charged, wait = code not in (400, 401, 402, 403, 404, 429), min(wait, 30.0)
            if code not in (429, 500, 502, 503, 504) and "timeout" not in str(err_obj).lower():
                last_err.lost_calls = lost + charged
                raise last_err
        if attempt + 1 == retries:
            lost += charged
            break
        if before_retry:
            before_retry(charged)
        else:
            lost += charged
        time.sleep(wait)
    last_err.lost_calls = lost
    raise last_err


# ---------------- the budget ----------------

class OverBudget(RuntimeError):
    """The next model call could cost more than what is left of the limit."""


class Budget:
    """Money for all workers together. Before a call the most it can cost is set aside, and only when that fits under the limit; afterwards the real cost
    takes its place. A worker whose call does not fit waits while others hold money, because their calls mostly cost less than was set aside."""

    def __init__(self, limit: float | None, prices: list[dict] | None = None):
        self.limit, self.prices = limit, prices or []
        self.spent = self.held = 0.0
        self.running = 0                    # calls that hold money
        self.hit = False
        self._free = threading.Condition()

    def most(self, payload: dict) -> float:
        """The most a call can cost: every byte of the request read as a token, every token of the longest allowed answer, at the highest price."""
        tokens_in, tokens_out = len(json.dumps(payload).encode("utf-8")) + 2000, int(payload.get("max_tokens") or 0)
        return max((tokens_in * p["in"] + tokens_out * p["out"] + p.get("call", 0.0) for p in self.prices if tokens_in >= p.get("from", 0)), default=0.0)

    def take(self, most: float) -> None:
        if self.limit is None:
            return
        with self._free:
            while self.spent + self.held + most > self.limit or self.spent >= self.limit:
                if not self.running or self.spent >= self.limit:
                    self.hit = True
                    raise OverBudget(f"the limit of ${self.limit:.2f} leaves ${max(0.0, self.limit - self.spent):.4f}, and the next call can cost up to ${most:.4f}")
                self._free.wait()
            self.held += most
            self.running += 1

    def settle(self, most: float, cost: float) -> None:
        with self._free:
            if self.limit is not None:
                self.running -= 1
                self.held = self.held - most if self.running else 0.0       # no rounding error may keep a call waiting
            self.spent += cost
            self._free.notify_all()


def model_prices(model: str) -> list[dict]:
    """OpenRouter's prices for a model, per token: [{in, out, call, from}], the highest of all providers. This is a free request without a key."""
    req = urllib.request.Request(f"https://openrouter.ai/api/v1/models/{urllib.parse.quote(model.split(':')[0], safe='/')}/endpoints")
    with urllib.request.urlopen(req, timeout=30) as resp:
        endpoints = json.loads(resp.read().decode("utf-8"))["data"]["endpoints"]
    out = []
    for price in [x for e in endpoints for x in [e["pricing"], *(e["pricing"].get("overrides") or [])]]:
        high = lambda *keys: max(float(price.get(k) or 0) for k in keys)
        out.append({"in": high("prompt", "input_cache_write", "input_cache_write_1h"), "out": high("completion", "internal_reasoning"), "call": high("request"),
                    "from": int(price.get("min_prompt_tokens") or 0)})
    if not any(p["in"] and p["out"] for p in out):
        raise ValueError(f"OpenRouter lists no price for {model}")
    return out


def _extraction_tools(columns: list[dict]) -> list[dict]:
    col_ids = [c["id"] for c in columns]
    return [
        {
            "type": "function",
            "function": {
                "name": "list_files",
                "description": "List all readable files inside this paper's verified extraction bundle.",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_file",
                "description": "Read numbered lines from a file inside the paper bundle (e.g. paper.slim.md, index.json, parts/table01.md, tables/table01.csv).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative path inside the bundle."},
                        "offset": {"type": "integer", "description": "1-based starting line number (default 1)."},
                        "limit": {"type": "integer", "description": "Max lines to read (default 250, max 600)."},
                    },
                    "required": ["path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "grep_files",
                "description": "Search for a case-insensitive regex or substring across files in the paper bundle.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "pattern": {"type": "string", "description": "Case-insensitive regex or substring."},
                        "path": {"type": "string", "description": "Optional relative file or subfolder (default '.')."},
                        "max_matches": {"type": "integer", "description": "Max matching lines (default 40)."},
                    },
                    "required": ["pattern"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "submit_extraction",
                "description": "Submit extracted values and EXACT VERBATIM supporting quotes for every requested column.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "cells": {
                            "type": "array",
                            "description": "One entry per schema column.",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "column_id": {"type": "string", "enum": col_ids},
                                    "value": {
                                        "type": "string",
                                        "description": "Concise, direct extracted answer, or 'NOT FOUND' if genuinely absent.",
                                    },
                                    "quote": {
                                        "type": "string",
                                        "description": "Exact verbatim substring copied directly from a bundle file supporting `value` (empty string ONLY when value is 'NOT FOUND').",
                                    },
                                    "source_file": {
                                        "type": "string",
                                        "description": "Relative bundle file path where `quote` appears verbatim (e.g. paper.slim.md, parts/table01.md, tables/table01.csv).",
                                    },
                                    "where": {
                                        "type": "string",
                                        "description": "Human-readable location (e.g. 'Abstract', 'Table 1', 'Section 3.2', 'Figure 2').",
                                    },
                                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                                },
                                "required": ["column_id", "value", "quote", "source_file", "where", "confidence"],
                            },
                        },
                    },
                    "required": ["cells"],
                },
            },
        },
    ]


def _paper_metadata(paper_dir: pathlib.Path) -> dict:
    P = paper_dir.resolve()
    O = P / "out"
    title = P.name
    # Prefer canonical agent-verified `# Title` from agent/header.md when present
    hdr = P / "agent/header.md"
    if hdr.exists():
        try:
            for ln in hdr.read_text(encoding="utf-8", errors="replace").splitlines()[:10]:
                s = ln.strip()
                if s.startswith("# "):
                    cand = s[2:].strip()
                    if cand:
                        title = cand
                        break
        except Exception:
            pass
    if title == P.name and (O / "index.json").exists():
        try:
            idx = json.loads((O / "index.json").read_text(encoding="utf-8"))
            if idx.get("paper"):
                title = str(idx["paper"])
        except Exception:
            pass
    if title == P.name and (P / "raw/metadata.json").exists():
        try:
            meta = json.loads((P / "raw/metadata.json").read_text(encoding="utf-8"))
            if meta.get("title"):
                title = str(meta["title"])
        except Exception:
            pass
    verdict = "MISSING"
    accounted = None
    rpt = O / "validation_report.md"
    if rpt.exists():
        txt = rpt.read_text(encoding="utf-8", errors="replace")
        mv = re.search(r"\*\*Verdict:\s*(\w+)\*\*", txt)
        ma = re.search(r"Accounted for:\s*\*\*([\d.]+)%\*\*", txt)
        if mv:
            verdict = mv.group(1)
        if ma:
            accounted = float(ma.group(1))
    return {
        "paper_id": P.name,
        "paper_dir": str(P),
        "title": title,
        "bundle_verdict": verdict,
        "accounted": accounted,
    }


def extract_paper(
    paper_dir: pathlib.Path,
    schema: dict,
    model: str = DEFAULT_MODEL,
    bundle: str = "slim",
    api_key: str = "",
    max_turns: int = 14,
    reasoning_effort: str = "none",
    or_call_fn=None,
    budget: Budget | None = None,
) -> dict:
    """Extract all schema columns for a single verified paper bundle and deterministically verify quotes."""
    P = pathlib.Path(paper_dir).resolve()
    O = P / "out"
    if not O.is_dir():
        raise FileNotFoundError(f"Paper bundle missing out/ directory: {P}")
    if bundle == "slim" and not (O / "paper.slim.md").exists():
        raise FileNotFoundError(f"Missing out/paper.slim.md in {P}")
    if bundle == "full" and not (O / "paper.md").exists():
        raise FileNotFoundError(f"Missing out/paper.md in {P}")

    meta = _paper_metadata(P)
    columns = schema["columns"]
    all_files = _list_bundle_files(O, bundle=bundle)
    call_fn = or_call_fn or _or_call

    entry = (
        "Start by reading `paper.slim.md` (the verified concise bundle) and `index.json`. "
        "Whenever you need exact table rows, figure numbers, or section details, inspect `parts/*.md`, `tables/*.csv`, `figures/*.json`, or `equations.json`. "
        "`charts/*.csv` holds values measured in the figures; use them only for what the paper does not state."
        if bundle == "slim"
        else "Start by reading `index.json` or `paper.md`, and inspect `parts/*.md`, `tables/*.csv`, or `figures/*.json` as needed. "
        "`charts/*.csv` holds values measured in the figures; use them only for what the paper does not state."
    )
    cols_block = "\n".join(
        f"- `{c['id']}` ({c['label']}, type={c.get('type', 'text')}): {c['description']}"
        for c in columns
    )
    sys_msg = (
        "You are a precision scientific data extraction assistant working strictly inside a verified research-paper bundle. "
        "Extract every requested schema column using ONLY the files in this bundle. Never guess or rely on outside knowledge: "
        "if a field is genuinely absent from the paper, set `value` to \"NOT FOUND\" and `quote` to \"\". "
        "CRITICAL: For every non-'NOT FOUND' field, `quote` MUST be an exact, verbatim substring copied directly from a single "
        "file you read (typically 1 sentence or 1 table row, 20-240 characters, no ellipses `...` and no paraphrasing), and "
        "`source_file` must name that exact bundle file. Quotes are verified deterministically against the file text."
    )
    user_msg = (
        f"Paper: {meta['title']} ({meta['paper_id']})\n"
        f"{entry}\n\n"
        f"Bundle files ({len(all_files)}): {', '.join(all_files[:35])}"
        + (f" ... (+{len(all_files) - 35} more)" if len(all_files) > 35 else "")
        + "\n\nSchema columns to extract:\n"
        + cols_block
        + "\n\nInspect the relevant files, then call `submit_extraction` with one entry per column."
    )

    messages: list[dict] = [
        {"role": "system", "content": sys_msg},
        {"role": "user", "content": user_msg},
    ]
    tools = _extraction_tools(columns)
    submit_only = [t for t in tools if t["function"]["name"] == "submit_extraction"]

    t0 = time.monotonic()
    total_in = 0
    total_out = 0
    total_cached = 0
    total_cost = 0.0
    bytes_read = 0
    files_read: list[str] = []
    turns = 0
    verify_retries = 0
    accepted_cells: dict[str, dict] | None = None

    def _verify_submission(raw_cells: list[dict]) -> tuple[dict[str, dict], list[str]]:
        by_id: dict[str, dict] = {}
        for item in raw_cells or []:
            if not isinstance(item, dict):
                continue
            cid = str(item.get("column_id") or "").strip()
            if cid:
                by_id[cid] = item
        verified_map: dict[str, dict] = {}
        failed_ids: list[str] = []
        for col in columns:
            cid = col["id"]
            if cid not in by_id:
                failed_ids.append(cid)
                verified_map[cid] = {
                    "column_id": cid, "value": "", "quote": "", "source_file": "", "where": "", "confidence": "low",
                    "verification": {
                        "status": "no_answer", "verified": False, "source_kind": None,
                        "mismatch_reason": "the model submitted no entry for this column",
                        "matched_file": None, "line_start": None, "line_end": None, "section": "", "context": [],
                    },
                }
                continue
            item = by_id[cid]
            val = str(item.get("value") or "NOT FOUND").strip()
            quote = str(item.get("quote") or "").strip()
            src_file = str(item.get("source_file") or "").strip()
            where = str(item.get("where") or "").strip()
            conf = str(item.get("confidence") or "medium").strip()
            v = verify_quote(O, quote, source_file=src_file, value=val)
            if v["verified"] is False:
                failed_ids.append(cid)
            verified_map[cid] = {
                "column_id": cid,
                "value": val,
                "quote": quote,
                "source_file": v["matched_file"] or src_file,
                "where": where or v["section"],
                "confidence": conf,
                "verification": v,
            }
        return verified_map, failed_ids

    for turn in range(1, max_turns + 1):
        turns = turn
        is_final = (turn == max_turns)
        payload: dict = {
            "model": model,
            "messages": messages,
            "tools": submit_only if is_final else tools,
            "tool_choice": {"type": "function", "function": {"name": "submit_extraction"}} if is_final else "auto",
            "usage": {"include": True},
        }
        if reasoning_effort and reasoning_effort != "none":
            payload["reasoning"] = {"effort": reasoning_effort}
        # a longest answer, so that a call has a highest price
        payload["max_tokens"] = max(8000, 4000 + 400 * len(columns)) + {"low": 8000, "medium": 16000, "high": 32000}.get(reasoning_effort, 0)

        most = budget.most(payload) if budget else 0.0
        try:
            if budget:
                budget.take(most)
        except OverBudget as e:
            e.cost = total_cost
            if accepted_cells is None:
                raise
            break               # the answers of the last submission are paid for, and their quotes are checked
        cost, held = most, bool(budget)

        def again(charged: bool) -> None:
            """Before another try: the one that got no answer is counted as spent, and its highest cost is set aside anew."""
            nonlocal total_cost, held
            if not charged:
                return
            total_cost += most
            if budget:
                budget.settle(most, most)
                held = False
                budget.take(most)
                held = True

        try:
            resp = call_fn(payload, api_key, before_retry=again) if call_fn is _or_call else call_fn(payload, api_key)
            usage = resp.get("usage") or {}
            cost = (float(usage["cost"]) if usage.get("cost") is not None else most) + most * int(resp.get("lost_calls") or 0)
        except Exception as e:
            cost = most * int(getattr(e, "lost_calls", 0))
            e.cost = total_cost + cost
            if not isinstance(e, OverBudget) or accepted_cells is None:
                raise
            break               # as above: what the last submission gave is paid for
        finally:
            if held:
                budget.settle(most, cost)
        total_in += int(usage.get("prompt_tokens") or 0)
        total_out += int(usage.get("completion_tokens") or 0)
        pdet = usage.get("prompt_tokens_details") or {}
        total_cached += int(pdet.get("cached_tokens") or 0)
        total_cost += cost

        choices = resp.get("choices") or []
        if not choices:
            err = RuntimeError(f"empty answer from OpenRouter: {str(resp)[:240]}")
            err.cost = total_cost
            raise err
        msg = choices[0].get("message") or {}
        messages.append(msg)
        tool_calls = msg.get("tool_calls") or []

        if not tool_calls:
            messages.append({
                "role": "user",
                "content": "Please call the `submit_extraction` tool with one entry for every column ID.",
            })
            continue

        done = False
        for tc in tool_calls:
            fn = tc["function"]["name"]
            try:
                fargs = json.loads(tc["function"].get("arguments") or "{}")
            except Exception as e:
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"ERROR parsing arguments: {e}"})
                continue

            if fn == "list_files":
                out_txt = "\n".join(all_files)
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": out_txt})
            elif fn == "read_file":
                rel = str(fargs.get("path") or "")
                out_txt = _read_bundle_file(
                    O, rel, offset=fargs.get("offset", 1), limit=fargs.get("limit", 250), bundle=bundle
                )
                bytes_read += len(out_txt.encode("utf-8"))
                if rel and rel not in files_read:
                    files_read.append(rel)
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": out_txt})
            elif fn == "grep_files":
                out_txt = _grep_bundle_files(
                    O,
                    str(fargs.get("pattern") or ""),
                    rel_path=str(fargs.get("path") or "."),
                    max_matches=fargs.get("max_matches", 40),
                    bundle=bundle,
                )
                bytes_read += len(out_txt.encode("utf-8"))
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": out_txt})
            elif fn == "submit_extraction":
                vmap, failed_ids = _verify_submission(fargs.get("cells") or [])
                accepted_cells = vmap
                if failed_ids and verify_retries < 1 and turn < max_turns:
                    verify_retries += 1
                    reasons = "; ".join(
                        f"{cid}: {why}" for cid in failed_ids if (why := vmap[cid]["verification"].get("mismatch_reason")))
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": (
                            f"QUOTE VERIFICATION FAILED for column(s): {', '.join(failed_ids)}. "
                            "Their `quote` did not match verbatim in the bundle, or does not support the `value`"
                            + (f" ({reasons})" if reasons else "") + ". Re-read the exact line(s) "
                            "and call `submit_extraction` again with an unmodified verbatim substring from the file "
                            "(no ellipses or paraphrasing), or set value='NOT FOUND' and quote='' if absent."
                        ),
                    })
                else:
                    messages.append({"role": "tool", "tool_call_id": tc["id"], "content": "Extraction accepted."})
                    done = True
            else:
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"ERROR: unknown tool {fn}"})
        if done:
            break

    if accepted_cells is None:
        accepted_cells, _ = _verify_submission([])

    return {
        **meta,
        "cells": accepted_cells,
        "telemetry": {
            "model": model,
            "bundle": bundle,
            "turns": turns,
            "verify_retries": verify_retries,
            "prompt_tokens": total_in,
            "completion_tokens": total_out,
            "cached_tokens": total_cached,
            "cost_usd": round(total_cost, 6),
            "bytes_read": bytes_read,
            "files_read": files_read,
            "wall_s": round(time.monotonic() - t0, 2),
        },
    }


def extract_matrix(
    paper_dirs: list[pathlib.Path],
    schema: dict,
    model: str = DEFAULT_MODEL,
    bundle: str = "slim",
    api_key: str = "",
    workers: int = 4,
    max_turns: int = 14,
    budget_usd: float | None = 2.0,
    reasoning_effort: str = "none",
    or_call_fn=None,
    quiet: bool = False,
    prices: list[dict] | None = None,
    earlier: list[dict] = (),
    keep=None,
) -> dict:
    """Run structured extraction across multiple verified paper bundles and aggregate verification metrics.

    A paper that stops, at the limit or with an error, does not stop the others and costs no finished row: it is listed in `unfinished` with the reason and
    what it has cost. `earlier` are rows of an earlier run, which are kept and not asked for again. `keep` is called with the matrix after every paper."""
    t0 = time.monotonic()
    rows_by_idx: dict[int, dict] = {}
    unfinished: dict[int, dict] = {}
    done_before = {r["paper_dir"]: r for r in earlier}
    budget = Budget(budget_usd, prices)
    lock = threading.Lock()

    def _run_one(idx: int, pdir: pathlib.Path) -> None:
        try:
            row = extract_paper(
                pdir,
                schema=schema,
                model=model,
                bundle=bundle,
                api_key=api_key,
                max_turns=max_turns,
                reasoning_effort=reasoning_effort,
                or_call_fn=or_call_fn,
                budget=budget,
            )
        except Exception as e:
            why = f"stopped: {e}" if isinstance(e, OverBudget) else f"error: {type(e).__name__}: {e}"
            with lock:
                unfinished[idx] = {"paper_id": pdir.name, "paper_dir": str(pdir), "reason": why[:600], "over_budget": isinstance(e, OverBudget),
                                   "cost_usd": round(float(getattr(e, "cost", 0.0)), 6)}
            if not quiet:
                print(f"  [{idx + 1}/{len(paper_dirs)}] {pdir.name}: NOT FINISHED, {why[:300]}", flush=True)
            return
        with lock:
            rows_by_idx[idx] = row
            if keep:
                keep(_matrix())
        if not quiet:
            st_counts = {}
            for c in row["cells"].values():
                s = c["verification"]["status"]
                st_counts[s] = st_counts.get(s, 0) + 1
            print(
                f"  [{idx + 1}/{len(paper_dirs)}] {row['paper_id']}: "
                f"{st_counts} | {row['telemetry']['prompt_tokens']} in tok | "
                f"${row['telemetry']['cost_usd']:.4f} | {row['telemetry']['wall_s']}s",
                flush=True,
            )

    def _matrix() -> dict:
        out = _aggregate(paper_dirs, rows_by_idx, unfinished, schema, model, bundle, t0)
        out["summary"].update({"budget_exceeded": budget.hit, "spent_usd": round(budget.spent, 6), "rows_from_earlier_run": len(kept)})
        return out

    kept = [i for i, p in enumerate(paper_dirs) if str(p) in done_before]
    for i in kept:
        rows_by_idx[i] = done_before[str(paper_dirs[i])]
    todo = [(i, p) for i, p in enumerate(paper_dirs) if i not in kept]
    if todo:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(int(workers or 1), len(todo)))) as pool:
            for fut in concurrent.futures.as_completed([pool.submit(_run_one, i, p) for i, p in todo]):
                fut.result()
    return _matrix()


def _aggregate(paper_dirs, rows_by_idx, unfinished, schema, model, bundle, t0) -> dict:
    rows = [rows_by_idx[i] for i in range(len(paper_dirs)) if i in rows_by_idx]

    counts = {"exact": 0, "normalized": 0, "not_found": 0, "unverified": 0, "missing_quote": 0, "value_mismatch": 0,
              "no_answer": 0}
    total_in = 0
    total_out = 0
    total_cost = 0.0
    for r in rows:
        tel = r["telemetry"]
        total_in += tel["prompt_tokens"]
        total_out += tel["completion_tokens"]
        total_cost += tel["cost_usd"]
        for c in r["cells"].values():
            st = c["verification"]["status"]
            counts[st] = counts.get(st, 0) + 1

    cells_total = sum(counts.values())
    verified_quotes = counts["exact"] + counts["normalized"]
    non_empty_cells = cells_total - counts["not_found"]
    unverified_total = counts["unverified"] + counts["missing_quote"] + counts["value_mismatch"] + counts["no_answer"]

    return {
        "schema": schema,
        "model": model,
        "bundle": bundle,
        "created_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "summary": {
            "papers_count": len(rows),
            "columns_count": len(schema["columns"]),
            "cells_total": cells_total,
            "verified_exact": counts["exact"],
            "verified_normalized": counts["normalized"],
            "verified_quotes": verified_quotes,
            "not_found": counts["not_found"],
            "unverified": unverified_total,
            "no_answer": counts["no_answer"],
            "quote_verification_rate": round(100.0 * verified_quotes / non_empty_cells, 1) if non_empty_cells else None,
            "total_prompt_tokens": total_in,
            "total_completion_tokens": total_out,
            "total_cost_usd": round(total_cost, 6),
            "wall_s": round(time.monotonic() - t0, 2),
            "unfinished_count": len(unfinished),
        },
        "rows": rows,
        "unfinished": [unfinished[i] for i in sorted(unfinished)],
    }


# ---------------- Writers: CSV + self-contained interactive HTML ----------------

def write_csv(matrix: dict, path: pathlib.Path) -> None:
    cols = matrix["schema"]["columns"]
    header = ["paper_id", "paper_title", "bundle_verdict"]
    for c in cols:
        cid = c["id"]
        header += [cid, f"{cid}__where", f"{cid}__quote", f"{cid}__status"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        for r in matrix["rows"]:
            row_out = [r["paper_id"], r["title"], r["bundle_verdict"]]
            for c in cols:
                cell = r["cells"].get(c["id"], {})
                v = cell.get("verification") or {}
                row_out += [
                    cell.get("value", ""),
                    cell.get("where", ""),
                    cell.get("quote", ""),
                    v.get("status", "unverified"),
                ]
            w.writerow(row_out)
        for u in matrix.get("unfinished") or []:        # a paper without an answer has a line too, so that nobody reads its absence as "not found"
            w.writerow([u["paper_id"], "", "NOT EXTRACTED", *[x for _ in cols for x in ("", "", "", "not_extracted")]])


def render_html(matrix: dict) -> str:
    """Render a self-contained interactive HTML evidence matrix with clickable verbatim quote inspection."""
    title = html_lib.escape(matrix["schema"]["title"])
    s = matrix["summary"]
    safe_json = json.dumps(matrix, ensure_ascii=False).replace("</", "<\\/")

    # Build static CSV text for client-side download
    cols = matrix["schema"]["columns"]
    csv_lines = []
    hdr = ["paper_id", "paper_title", "bundle_verdict"]
    for c in cols:
        cid = c["id"]
        hdr += [cid, f"{cid}__where", f"{cid}__quote", f"{cid}__status"]

    def _csv_escape(val: str) -> str:
        sv = str(val if val is not None else "")
        if any(ch in sv for ch in (",", '"', "\n", "\r")):
            return '"' + sv.replace('"', '""') + '"'
        return sv

    csv_lines.append(",".join(_csv_escape(x) for x in hdr))
    for r in matrix["rows"]:
        row_out = [r["paper_id"], r["title"], r["bundle_verdict"]]
        for c in cols:
            cell = r["cells"].get(c["id"], {})
            v = cell.get("verification") or {}
            row_out += [cell.get("value", ""), cell.get("where", ""), cell.get("quote", ""), v.get("status", "unverified")]
        csv_lines.append(",".join(_csv_escape(x) for x in row_out))
    safe_csv_json = json.dumps("\n".join(csv_lines), ensure_ascii=False).replace("</", "<\\/")

    cost_str = f"${s['total_cost_usd']:.4f}" if s["total_cost_usd"] else "$0.0000"
    non_empty = s["cells_total"] - s["not_found"]
    rate = "no quotes to verify" if s["quote_verification_rate"] is None else f"{s['quote_verification_rate']}%"
    verified_label = f"{s['verified_quotes']}/{non_empty} quotes verified ({rate})"

    gone = matrix.get("unfinished") or []
    missing_html = "" if not gone else (
        f'<div class="meta-line"><span class="meta-warn">{len(gone)} paper{"s" * (len(gone) != 1)} not extracted: '
        + "; ".join(f"{html_lib.escape(u['paper_id'])} ({html_lib.escape(u['reason'][:160])})" for u in gone) + "</span></div>")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  :root {{
    --bg: #fafafa;
    --surface: #ffffff;
    --surface-subtle: #f4f4f5;
    --ink: #141416;
    --ink-secondary: #52525b;
    --ink-muted: #71717a;
    --border: #e4e4e7;
    --border-strong: #d4d4d8;
    --accent: #1d4ed8;
    --accent-soft: #eff6ff;
    --warn-bg: #fef3c7;
    --warn-ink: #92400e;
    --err-bg: #fee2e2;
    --err-ink: #991b1b;
    --hl-bg: #fef08a;
    --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  }}
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0;
    padding: 0;
    background: var(--bg);
    color: var(--ink);
    font-family: var(--sans);
    font-size: 14px;
    line-height: 1.5;
    -webkit-font-smoothing: antialiased;
  }}
  header {{
    background: var(--surface);
    border-bottom: 1px solid var(--border);
    padding: 20px 28px 16px;
  }}
  .head-row {{
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px 24px;
  }}
  h1 {{
    margin: 0;
    font-size: 20px;
    font-weight: 600;
    letter-spacing: -0.015em;
    color: var(--ink);
  }}
  .meta-line {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px 18px;
    margin-top: 6px;
    color: var(--ink-secondary);
    font-size: 13px;
  }}
  .meta-line strong {{
    color: var(--ink);
    font-weight: 600;
  }}
  .meta-warn {{
    color: var(--err-ink);
    font-weight: 600;
  }}
  .toolbar {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 12px 28px;
    background: var(--bg);
    border-bottom: 1px solid var(--border);
  }}
  .toolbar-left, .toolbar-right {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }}
  input[type="search"] {{
    width: 280px;
    max-width: 100%;
    padding: 6px 10px;
    border: 1px solid var(--border-strong);
    border-radius: 6px;
    background: var(--surface);
    color: var(--ink);
    font: inherit;
    font-size: 13px;
  }}
  input[type="search"]:focus {{
    outline: 2px solid var(--accent);
    outline-offset: 1px;
    border-color: var(--accent);
  }}
  button {{
    padding: 6px 11px;
    border: 1px solid var(--border-strong);
    border-radius: 6px;
    background: var(--surface);
    color: var(--ink);
    font: inherit;
    font-size: 13px;
    font-weight: 500;
    cursor: pointer;
  }}
  button:hover {{
    background: var(--surface-subtle);
  }}
  button.active {{
    background: var(--ink);
    color: #fff;
    border-color: var(--ink);
  }}
  .workspace {{
    display: grid;
    grid-template-columns: minmax(0, 1fr) 380px;
    min-height: calc(100vh - 140px);
  }}
  .workspace.drawer-closed {{
    grid-template-columns: minmax(0, 1fr);
  }}
  .table-pane {{
    overflow-x: auto;
    padding: 18px 20px 40px;
  }}
  table {{
    width: 100%;
    border-collapse: separate;
    border-spacing: 0;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    overflow: hidden;
  }}
  thead th {{
    text-align: left;
    vertical-align: bottom;
    padding: 11px 12px;
    background: var(--surface-subtle);
    border-bottom: 1px solid var(--border);
    border-right: 1px solid var(--border);
    font-size: 12px;
    font-weight: 600;
    color: var(--ink);
    min-width: 165px;
  }}
  thead th:last-child, tbody td:last-child {{
    border-right: none;
  }}
  thead th.paper-col {{
    min-width: 175px;
    max-width: 215px;
    position: sticky;
    left: 0;
    z-index: 2;
  }}
  .col-desc {{
    display: block;
    margin-top: 3px;
    font-weight: 400;
    color: var(--ink-muted);
    font-size: 11.5px;
    line-height: 1.35;
  }}
  tbody td {{
    vertical-align: top;
    padding: 12px 14px;
    border-bottom: 1px solid var(--border);
    border-right: 1px solid var(--border);
    background: var(--surface);
  }}
  tbody tr:last-child td {{
    border-bottom: none;
  }}
  tbody td.paper-cell {{
    position: sticky;
    left: 0;
    z-index: 1;
    background: var(--surface);
  }}
  .paper-title {{
    font-weight: 600;
    color: var(--ink);
    line-height: 1.35;
  }}
  .paper-id {{
    margin-top: 4px;
    font-family: var(--mono);
    font-size: 11.5px;
    color: var(--ink-muted);
  }}
  tbody td.data-cell {{
    cursor: pointer;
    transition: background-color 120ms ease;
  }}
  tbody td.data-cell:hover {{
    background: var(--accent-soft);
  }}
  tbody td.data-cell.selected {{
    background: var(--accent-soft);
    box-shadow: inset 0 0 0 1.5px var(--accent);
  }}
  .cell-val {{
    color: var(--ink);
    line-height: 1.45;
    word-break: break-word;
  }}
  .cell-val.is-not-found {{
    color: var(--ink-muted);
    font-style: italic;
  }}
  .cell-foot {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    margin-top: 7px;
    font-size: 11.5px;
    color: var(--ink-muted);
  }}
  .cell-loc {{
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    max-width: 190px;
  }}
  .tag {{
    display: inline-block;
    padding: 1px 6px;
    border-radius: 4px;
    font-size: 11px;
    font-weight: 500;
  }}
  .tag-norm {{
    background: var(--warn-bg);
    color: var(--warn-ink);
  }}
  .tag-err {{
    background: var(--err-bg);
    color: var(--err-ink);
  }}
  .tag-nf {{
    background: var(--surface-subtle);
    color: var(--ink-muted);
  }}
  aside.drawer {{
    background: var(--surface);
    border-left: 1px solid var(--border);
    padding: 20px 22px 32px;
    position: sticky;
    top: 0;
    max-height: 100vh;
    overflow-y: auto;
  }}
  .workspace.drawer-closed aside.drawer {{
    display: none;
  }}
  .drawer-head {{
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
    padding-bottom: 14px;
    border-bottom: 1px solid var(--border);
  }}
  .drawer-title {{
    margin: 0;
    font-size: 15px;
    font-weight: 600;
    line-height: 1.35;
  }}
  .drawer-sub {{
    margin-top: 4px;
    font-size: 12.5px;
    color: var(--ink-secondary);
  }}
  .drawer-section {{
    margin-top: 18px;
  }}
  .drawer-label {{
    font-size: 12px;
    font-weight: 600;
    color: var(--ink-secondary);
    margin-bottom: 6px;
  }}
  .drawer-value {{
    padding: 10px 12px;
    background: var(--surface-subtle);
    border-radius: 6px;
    font-size: 14px;
    color: var(--ink);
  }}
  .drawer-quote {{
    padding: 10px 12px;
    background: var(--surface-subtle);
    border: 1px solid var(--border);
    border-radius: 6px;
    font-size: 13px;
    color: var(--ink);
    white-space: pre-wrap;
    word-break: break-word;
  }}
  .context-box {{
    border: 1px solid var(--border);
    border-radius: 6px;
    background: #fcfcfd;
    overflow-x: auto;
    font-family: var(--mono);
    font-size: 11.5px;
    line-height: 1.55;
  }}
  .ctx-line {{
    display: flex;
    gap: 10px;
    padding: 2px 10px;
    white-space: pre-wrap;
    word-break: break-word;
  }}
  .ctx-line.hl {{
    background: #fefce8;
  }}
  .ctx-line mark {{
    background: var(--hl-bg);
    color: var(--ink);
    padding: 0 2px;
    border-radius: 2px;
  }}
  .ctx-ln {{
    color: var(--ink-muted);
    min-width: 34px;
    text-align: right;
    user-select: none;
    flex-shrink: 0;
  }}
  .ctx-text {{
    color: var(--ink);
  }}
  .empty-hint {{
    color: var(--ink-muted);
    font-size: 13px;
    margin-top: 24px;
  }}
  @media (max-width: 980px) {{
    .workspace {{
      grid-template-columns: minmax(0, 1fr);
    }}
    aside.drawer {{
      position: static;
      max-height: none;
      border-left: none;
      border-top: 1px solid var(--border);
    }}
  }}
</style>
</head>
<body>
<header>
  <div class="head-row">
    <h1>{title}</h1>
  </div>
  <div class="meta-line">
    <span><strong>{s['papers_count']}</strong> papers</span>
    <span><strong>{s['columns_count']}</strong> columns</span>
    <span><strong>{verified_label}</strong></span>
    {f'<span class="meta-warn">{s["unverified"]} unverified</span>' if s['unverified'] else ''}
    <span>Model: {html_lib.escape(matrix['model'])} ({html_lib.escape(matrix['bundle'])})</span>
    <span>Cost: {cost_str}</span>
  </div>
  {missing_html}
</header>

<div class="toolbar">
  <div class="toolbar-left">
    <input type="search" id="filterInput" placeholder="Filter papers, values, or quotes..." aria-label="Filter matrix">
    <button id="btnAll" class="active" type="button">All rows</button>
    <button id="btnReview" type="button">Needs review ({s['unverified'] + s['not_found']})</button>
  </div>
  <div class="toolbar-right">
    <button id="btnCsv" type="button">Download CSV</button>
    <button id="btnJson" type="button">Download JSON</button>
  </div>
</div>

<div class="workspace" id="workspace">
  <div class="table-pane">
    <table id="matrixTable">
      <thead id="matrixHead"></thead>
      <tbody id="matrixBody"></tbody>
    </table>
  </div>
  <aside class="drawer" id="drawer" aria-label="Source evidence">
    <div class="drawer-head">
      <div>
        <h2 class="drawer-title" id="drawerTitle">Source evidence</h2>
        <div class="drawer-sub" id="drawerSub">Select any cell to inspect its verbatim quote and surrounding source lines.</div>
      </div>
      <button id="btnCloseDrawer" type="button" aria-label="Close evidence pane">Close</button>
    </div>
    <div id="drawerBody">
      <p class="empty-hint">Click any cell in the table to view the supporting quote and exact lines from the verified bundle.</p>
    </div>
  </aside>
</div>

<script>
const MATRIX = {safe_json};
const CSV_TEXT = {safe_csv_json};

const cols = MATRIX.schema.columns;
const rows = MATRIX.rows;
let filterQuery = "";
let onlyReview = false;
let selected = null;

function esc(s) {{
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}}

function statusTag(st) {{
  if (st === "normalized") return '<span class="tag tag-norm">Normalized quote</span>';
  if (st === "value_mismatch") return '<span class="tag tag-err">Quote does not support value</span>';
  if (st === "no_answer") return '<span class="tag tag-err">No answer</span>';
  if (st === "unverified" || st === "missing_quote") return '<span class="tag tag-err">Unverified</span>';
  if (st === "not_found") return '<span class="tag tag-nf">Not found</span>';
  return "";
}}

function statusSentence(st) {{
  if (st === "exact") return "Exact verbatim quote matched in bundle";
  if (st === "normalized") return "Matched in bundle after whitespace/punctuation normalization";
  if (st === "not_found") return "Reported absent from paper";
  if (st === "missing_quote") return "Missing supporting quote";
  if (st === "value_mismatch") return "The quote is in the bundle but does not support this value";
  if (st === "no_answer") return "The model submitted no entry for this column";
  return "Quote not found verbatim in bundle";
}}

function rowMatches(r) {{
  if (onlyReview) {{
    const hasFlag = cols.some(c => {{
      const st = ((r.cells[c.id] || {{}}).verification || {{}}).status || "unverified";
      return st !== "exact" && st !== "normalized";
    }});
    if (!hasFlag) return false;
  }}
  if (!filterQuery) return true;
  const q = filterQuery.toLowerCase();
  if ((r.title || "").toLowerCase().includes(q) || (r.paper_id || "").toLowerCase().includes(q)) return true;
  return cols.some(c => {{
    const cell = r.cells[c.id] || {{}};
    return (cell.value || "").toLowerCase().includes(q)
      || (cell.quote || "").toLowerCase().includes(q)
      || (cell.where || "").toLowerCase().includes(q);
  }});
}}

function renderTable() {{
  const head = document.getElementById("matrixHead");
  head.innerHTML = "<tr>"
    + '<th class="paper-col">Paper</th>'
    + cols.map(c => `<th>${{esc(c.label)}}<span class="col-desc">${{esc(c.description)}}</span></th>`).join("")
    + "</tr>";

  const body = document.getElementById("matrixBody");
  const visible = rows.map((r, idx) => ({{ r, idx }})).filter(({{ r }}) => rowMatches(r));
  if (!visible.length) {{
    body.innerHTML = `<tr><td colspan="${{cols.length + 1}}" style="padding:24px;color:var(--ink-muted)">No matching papers.</td></tr>`;
    return;
  }}
  body.innerHTML = visible.map(({{ r, idx }}) => {{
    const verdictNote = r.bundle_verdict && r.bundle_verdict !== "PASS"
      ? ` <span class="tag ${{r.bundle_verdict === "SCAN" ? "tag-norm" : "tag-err"}}">${{esc(r.bundle_verdict)}}</span>`
      : "";
    const cellsHtml = cols.map((c, cidx) => {{
      const cell = r.cells[c.id] || {{ value: "", where: "", verification: {{ status: "unverified" }} }};
      const v = cell.verification || {{}};
      const st = v.status || "unverified";
      const isSel = selected && selected.r === idx && selected.c === cidx;
      const lineRef = v.line_start ? `L${{v.line_start}}` : "";
      const locParts = [cell.where || v.section || "", lineRef].filter(Boolean);
      const isNf = st === "not_found" || String(cell.value || "").toUpperCase() === "NOT FOUND";
      return `<td class="data-cell${{isSel ? " selected" : ""}}" data-r="${{idx}}" data-c="${{cidx}}" tabindex="0">`
        + `<div class="cell-val${{isNf ? " is-not-found" : ""}}">${{esc(cell.value || (st === "no_answer" ? "NO ANSWER" : "NOT FOUND"))}}</div>`
        + `<div class="cell-foot">`
        + (locParts.length ? `<span class="cell-loc">${{esc(locParts.join(" · "))}}</span>` : "")
        + statusTag(st)
        + `</div></td>`;
    }}).join("");
    return `<tr><td class="paper-cell"><div class="paper-title">${{esc(r.title)}}</div>`
      + `<div class="paper-id">${{esc(r.paper_id)}}${{verdictNote}}</div></td>${{cellsHtml}}</tr>`;
  }}).join("");
}}

function selectCell(rIdx, cIdx) {{
  selected = {{ r: rIdx, c: cIdx }};
  document.getElementById("workspace").classList.remove("drawer-closed");
  renderTable();
  const r = rows[rIdx];
  const col = cols[cIdx];
  const cell = r.cells[col.id] || {{}};
  const v = cell.verification || {{}};
  const st = v.status || "unverified";

  document.getElementById("drawerTitle").textContent = col.label;
  document.getElementById("drawerSub").textContent = `${{r.title}} (${{r.paper_id}})`;

  let ctxHtml = '<div style="color:var(--ink-muted);font-size:12.5px">No matching line context found in bundle.</div>';
  if (v.context && v.context.length) {{
    const fileHeader = `${{v.matched_file || cell.source_file || ""}}`
      + (v.line_start ? ` : L${{v.line_start}}${{v.line_end && v.line_end !== v.line_start ? "-L" + v.line_end : ""}}` : "")
      + (v.section ? ` · ${{v.section}}` : "");
    const renderCtxLine = (ln) => {{
      const raw = String(ln.text || "");
      let inner = esc(raw);
      if (ln.highlight && cell.quote) {{
        const q = String(cell.quote);
        const pos = raw.indexOf(q);
        if (pos !== -1) {{
          inner = esc(raw.slice(0, pos)) + "<mark>" + esc(raw.slice(pos, pos + q.length)) + "</mark>" + esc(raw.slice(pos + q.length));
        }}
      }}
      return `<div class="ctx-line${{ln.highlight ? " hl" : ""}}"><span class="ctx-ln">${{ln.line}}</span><span class="ctx-text">${{inner}}</span></div>`;
    }};
    ctxHtml = `<div class="drawer-label" style="font-family:var(--mono);font-size:11.5px;font-weight:500">${{esc(fileHeader)}}</div>`
      + '<div class="context-box">'
      + v.context.map(renderCtxLine).join("")
      + "</div>";
  }}

  document.getElementById("drawerBody").innerHTML = `
    <div class="drawer-section">
      <div class="drawer-label">Extracted value</div>
      <div class="drawer-value">${{esc(cell.value || "NOT FOUND")}}</div>
    </div>
    <div class="drawer-section">
      <div class="drawer-label">Verification</div>
      <div style="display:flex;align-items:center;gap:8px;font-size:13px">
        ${{statusTag(st)}}
        <span>${{esc(statusSentence(st))}}</span>
      </div>
    </div>
    <div class="drawer-section">
      <div class="drawer-label">Supporting quote${{cell.where ? " (" + esc(cell.where) + ")" : ""}}</div>
      <div class="drawer-quote">${{cell.quote ? esc(cell.quote) : '<span style="color:var(--ink-muted)">No quote provided.</span>'}}</div>
    </div>
    <div class="drawer-section">
      <div class="drawer-label">Bundle context</div>
      ${{ctxHtml}}
    </div>
  `;
}}

document.getElementById("matrixBody").addEventListener("click", (e) => {{
  const td = e.target.closest("td.data-cell");
  if (!td) return;
  selectCell(Number(td.dataset.r), Number(td.dataset.c));
}});

document.getElementById("matrixBody").addEventListener("keydown", (e) => {{
  const td = e.target.closest("td.data-cell");
  if (!td) return;
  const r = Number(td.dataset.r);
  const c = Number(td.dataset.c);
  if (e.key === "Enter" || e.key === " ") {{
    e.preventDefault();
    selectCell(r, c);
  }} else if (e.key === "ArrowRight" && c + 1 < cols.length) {{
    e.preventDefault();
    selectCell(r, c + 1);
  }} else if (e.key === "ArrowLeft" && c > 0) {{
    e.preventDefault();
    selectCell(r, c - 1);
  }} else if (e.key === "ArrowDown" && r + 1 < rows.length) {{
    e.preventDefault();
    selectCell(r + 1, c);
  }} else if (e.key === "ArrowUp" && r > 0) {{
    e.preventDefault();
    selectCell(r - 1, c);
  }}
}});

document.getElementById("filterInput").addEventListener("input", (e) => {{
  filterQuery = e.target.value.trim();
  renderTable();
}});

document.getElementById("btnAll").addEventListener("click", () => {{
  onlyReview = false;
  document.getElementById("btnAll").classList.add("active");
  document.getElementById("btnReview").classList.remove("active");
  renderTable();
}});

document.getElementById("btnReview").addEventListener("click", () => {{
  onlyReview = true;
  document.getElementById("btnReview").classList.add("active");
  document.getElementById("btnAll").classList.remove("active");
  renderTable();
}});

document.getElementById("btnCloseDrawer").addEventListener("click", () => {{
  document.getElementById("workspace").classList.add("drawer-closed");
  selected = null;
  renderTable();
}});

document.addEventListener("keydown", (e) => {{
  if (e.key === "Escape") {{
    document.getElementById("workspace").classList.add("drawer-closed");
    selected = null;
    renderTable();
  }}
}});

function downloadBlob(content, mime, filename) {{
  const blob = new Blob([content], {{ type: mime }});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}}

document.getElementById("btnCsv").addEventListener("click", () => {{
  downloadBlob(CSV_TEXT, "text/csv;charset=utf-8", "extraction-matrix.csv");
}});

document.getElementById("btnJson").addEventListener("click", () => {{
  downloadBlob(JSON.stringify(MATRIX, null, 2), "application/json;charset=utf-8", "extraction-matrix.json");
}});

renderTable();
if (rows.length && cols.length) {{
  selectCell(0, 0);
}}
</script>
</body>
</html>
"""


def write_outputs(
    matrix: dict,
    out_dir: pathlib.Path | None = None,
    json_out: pathlib.Path | None = None,
    csv_out: pathlib.Path | None = None,
    html_out: pathlib.Path | None = None,
) -> dict[str, str]:
    written: dict[str, str] = {}
    if out_dir is not None:
        od = pathlib.Path(out_dir).expanduser().resolve()
        od.mkdir(parents=True, exist_ok=True)
        json_out = json_out or (od / "matrix.json")
        csv_out = csv_out or (od / "matrix.csv")
        html_out = html_out or (od / "matrix.html")
    if json_out is not None:
        jp = pathlib.Path(json_out).expanduser().resolve()
        jp.parent.mkdir(parents=True, exist_ok=True)
        jp.write_text(json.dumps(matrix, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written["json"] = str(jp)
    if csv_out is not None:
        cp = pathlib.Path(csv_out).expanduser().resolve()
        write_csv(matrix, cp)
        written["csv"] = str(cp)
    if html_out is not None:
        hp = pathlib.Path(html_out).expanduser().resolve()
        hp.parent.mkdir(parents=True, exist_ok=True)
        hp.write_text(render_html(matrix), encoding="utf-8")
        written["html"] = str(hp)
    return written


def add_extract_args(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("papers", nargs="+", help="One or more extracted paper directories (each containing out/)")
    ap.add_argument("--schema", help="Path to JSON schema file (list of columns or {title, columns})")
    ap.add_argument("--cols", action="append", default=[],
                    help="Inline column spec 'Label:Description' (repeatable)")
    ap.add_argument("--title", help="Optional title for the extraction matrix")
    ap.add_argument("--out-dir", help="Write matrix.json, matrix.csv, and matrix.html to this directory (without any output option: extract_<time> in the current folder)")
    ap.add_argument("--json-out", help="Explicit output path for matrix JSON")
    ap.add_argument("--csv-out", help="Explicit output path for matrix CSV")
    ap.add_argument("--html-out", help="Explicit output path for interactive HTML evidence matrix")
    ap.add_argument("--model", default=DEFAULT_MODEL, help=f"OpenRouter model ID (default: {DEFAULT_MODEL})")
    ap.add_argument("--bundle", choices=("slim", "full"), default="slim",
                    help="Bundle mode exposed to extractor (default: slim)")
    ap.add_argument("--workers", type=int, default=4, help="Parallel paper workers (default: 4)")
    ap.add_argument("--max-turns", type=int, default=14, help="Max tool turns per paper (default: 14)")
    ap.add_argument("--budget-usd", type=float, default=2.0, help="Most money to spend in this run, in US dollars, over all papers and workers (default: 2.0). Before each "
                         "call, and before each new try of a call that failed, the most it can cost is set aside, so the counted cost never goes over. A try that got no answer or an "
                         "error of the server is counted at its highest cost, because it may be charged. One rest cannot be excluded: prices can change during a run")
    ap.add_argument("--price", metavar="IN,OUT", help="The model's highest prices in dollars per million tokens, for a model whose price OpenRouter does not list")
    ap.add_argument("--resume", action="store_true",
                    help="Keep the rows that matrix.json in --out-dir already has, and ask only for the papers that are missing there")
    ap.add_argument("--reasoning", choices=("none", "low", "medium", "high"), default="none",
                    help="Optional OpenRouter reasoning effort (default: none)")
    ap.add_argument("--api-key-env", default="OPENROUTER_API_KEY",
                    help="Environment variable holding OpenRouter API key (default: OPENROUTER_API_KEY)")
    ap.add_argument("--strict", action="store_true",
                    help="Exit non-zero if any non-NOT_FOUND cell fails verbatim quote verification")
    ap.add_argument("--json", action="store_true", help="Print machine-readable summary JSON to stdout")


def run_cli(args: argparse.Namespace) -> int:
    schema = load_schema(schema_path=args.schema, cols=args.cols, title=args.title)
    paper_dirs = [pathlib.Path(p).expanduser().resolve() for p in args.papers]
    for pd in paper_dirs:
        if not (pd / "out").is_dir():
            raise SystemExit(f"extract: {pd} has no out/ directory (run `paper-extract run` first)")

    api_key = os.environ.get(args.api_key_env, "").strip()
    if not api_key:
        raise SystemExit(
            f"extract: environment variable {args.api_key_env} is not set "
            "(set it to an API key of your own; `extract` calls a paid model)."
        )

    if not args.json:
        print(
            f"== extract ({len(paper_dirs)} paper(s) x {len(schema['columns'])} col(s) | "
            f"model={args.model} | bundle={args.bundle})",
            flush=True,
        )

    out_dir = pathlib.Path(args.out_dir) if args.out_dir else None
    if not (out_dir or args.json_out or args.csv_out or args.html_out or args.json):
        out_dir = pathlib.Path(f"extract_{datetime.datetime.now():%Y%m%d-%H%M%S}")       # paid answers are never only printed
    earlier = _earlier_rows(out_dir, schema, args) if args.resume else []
    prices = None
    if args.budget_usd is not None and len(earlier) < len(paper_dirs):
        prices = _prices(args)
    save = lambda m: write_outputs(
        m,
        out_dir=out_dir,
        json_out=pathlib.Path(args.json_out) if args.json_out else None,
        csv_out=pathlib.Path(args.csv_out) if args.csv_out else None,
        html_out=pathlib.Path(args.html_out) if args.html_out else None,
    )

    matrix = extract_matrix(
        paper_dirs=paper_dirs,
        schema=schema,
        model=args.model,
        bundle=args.bundle,
        api_key=api_key,
        workers=args.workers,
        max_turns=args.max_turns,
        budget_usd=args.budget_usd,
        reasoning_effort=args.reasoning,
        quiet=args.json,
        prices=prices,
        earlier=earlier,
        keep=save,
    )

    written = save(matrix)
    if written:
        matrix["outputs"] = written

    s = matrix["summary"]
    if args.json:
        print(json.dumps({"summary": s, "outputs": written, "rows": matrix["rows"], "unfinished": matrix["unfinished"]}, indent=2, ensure_ascii=False))
    else:
        rate = "no quotes to verify" if s["quote_verification_rate"] is None else f"{s['quote_verification_rate']}% quote verification"
        print(
            f"\nSummary: {s['papers_count']} paper(s), {s['cells_total']} cell(s) | "
            f"verified={s['verified_quotes']} (exact={s['verified_exact']}, norm={s['verified_normalized']}), "
            f"not_found={s['not_found']}, unverified={s['unverified']} "
            f"({rate}) | "
            f"cost=${s['total_cost_usd']:.4f} | wall={s['wall_s']}s"
        )
        for kind, path_s in written.items():
            print(f"  wrote {kind}: {path_s}")

    gone = matrix["unfinished"]
    if gone:
        say = lambda t: print(t, file=sys.stderr)
        say(f"\nNOT COMPLETE: {len(gone)} of {len(paper_dirs)} papers have no row: {', '.join(u['paper_id'] for u in gone)}")
        for u in gone:
            say(f"  - {u['paper_id']}: {u['reason']}" + (f" (it had cost ${u['cost_usd']:.4f})" if u["cost_usd"] else ""))
        say(f"The {len(matrix['rows'])} finished rows are written; ${s['spent_usd']:.4f} was spent in this run." if written else
            f"The {len(matrix['rows'])} finished rows are above; ${s['spent_usd']:.4f} was spent in this run.")
        say("To go on, run the same command again with " + (f"--resume --out-dir {out_dir}" if out_dir else "only the missing papers")
            + (" and a higher --budget-usd" if any(u["over_budget"] for u in gone) else "") + (": only the missing papers are asked for again." if out_dir else "."))
        return 1
    if args.strict and s["unverified"] > 0:
        return 1
    return 0


def _prices(args: argparse.Namespace) -> list[dict]:
    if args.price:
        try:
            a, b = (float(x) / 1e6 for x in args.price.split(","))
            return [{"in": a, "out": b}]
        except ValueError:
            raise SystemExit("extract: --price takes two numbers, for example --price 1.25,5") from None
    try:
        return model_prices(args.model)
    except Exception as e:
        raise SystemExit(f"extract: the price of {args.model} is not known ({type(e).__name__}: {e}), so --budget-usd cannot be kept. Nothing was spent. "
                         "Give the prices yourself, for example --price 1.25,5 for $1.25 and $5 per million tokens.") from None


def _earlier_rows(out_dir: pathlib.Path | None, schema: dict, args: argparse.Namespace) -> list[dict]:
    """The rows of matrix.json in the output folder, when they answer the same questions."""
    path = pathlib.Path(out_dir).expanduser() / "matrix.json" if out_dir else None
    if path is None or not path.exists():
        raise SystemExit("extract: --resume needs --out-dir with the matrix.json of the earlier run")
    old = json.loads(path.read_text(encoding="utf-8"))
    if [(c["id"], c["description"]) for c in old["schema"]["columns"]] != [(c["id"], c["description"]) for c in schema["columns"]]:
        raise SystemExit(f"extract: {path} answers other columns than the ones given now; use another --out-dir")
    if (old["model"], old["bundle"]) != (args.model, args.bundle):
        raise SystemExit(f"extract: {path} was made with {old['model']} and the {old['bundle']} bundle; give the same ones, or use another --out-dir")
    return old["rows"]


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="paper-extract extract",
        description="Multi-paper schema extraction over verified paper-extract bundles with verbatim quote verification",
    )
    add_extract_args(ap)
    args = ap.parse_args(argv)
    raise SystemExit(run_cli(args))


if __name__ == "__main__":
    main()
