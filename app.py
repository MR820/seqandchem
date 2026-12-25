"""
SeqChem — 化学与序列工具站
OpenBabel 负责分子处理，OPSIN/PubChem 负责名称解析，序列工具为纯 Python 实现
"""
import base64
import collections
import datetime
import gzip
import io
import json
import mimetypes
import os
import re
import sqlite3
import subprocess
import threading
import time
try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from functools import lru_cache

from flask import (Flask, Response, abort, jsonify, redirect, render_template,
                   request, send_from_directory)
from flask_compress import Compress

from bio import (SequenceError, dna_molecular_weight, fasta_to_fastq,
                 fastq_to_fasta, parse_fasta, parse_fastq, primer_tm,
                 protein_molecular_weight, reverse_complement, sequence_stats,
                 translate)
from formula import (FormulaError, composition, hill_notation, molecular_weight,
                     parse_formula)
from guides import GUIDE_INDEX, GUIDES
from presets import PRESETS

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OBABEL = "obabel"
TIMEOUT = 60
MAX_INPUT = 8 * 1024 * 1024  # 8MB for single-molecule endpoints
MAX_BATCH_INPUT = 64 * 1024 * 1024  # 64MB for /api/batch
MAX_FEEDBACK_BODY = 16 * 1024       # feedback messages are capped at 2,000 chars
MAX_BATCH_RECORDS = 5000           # records per batch run (any output format)
MAX_BATCH_IMAGES = 500             # records per run when the output is an image
MAX_BATCH_3D = 200                 # records per run when 3D coordinates are generated
BATCH_TIMEOUT = 840                # keep below gunicorn/nginx's 900s proxy timeout

app = Flask(__name__, static_folder=None)
Compress(app)
# 静态资源缓存 1 天；模板里带 ?v=<mtime> 版本号，改文件即失效
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 86400
app.config["MAX_CONTENT_LENGTH"] = MAX_BATCH_INPUT


def _read_cf_beacon_token():
    """Cloudflare Web Analytics token, from env or a 600 file on the server."""
    token = os.environ.get("CF_BEACON_TOKEN", "").strip()
    if token:
        return token
    try:
        with open("/opt/chemtools/cf_beacon_token", encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


CF_BEACON_TOKEN = _read_cf_beacon_token()


@app.context_processor
def _inject_analytics():
    return {"cf_beacon_token": CF_BEACON_TOKEN}


def _asset_v(name):
    try:
        return int(os.path.getmtime(os.path.join(BASE_DIR, "static", name)))
    except OSError:
        return 0


@app.context_processor
def _inject_assets():
    return {
        "v_css": _asset_v("style.css"),
        "v_js": _asset_v("app.js"),
        "v_3dmol": _asset_v("3dmol-min.js"),
    }

THREE_D_FORMATS = {
    "sdf", "sd", "mol", "mdl", "mol2", "pdb", "xyz", "cml", "cif",
    "stl", "obj", "ply", "vrml", "wrl", "gpr",
}
PREVIEW_3D_FORMATS = {"sdf", "sd", "mol", "mdl", "mol2", "pdb", "xyz", "cml"}
TWO_D_SOURCES = {"smi", "can", "inchi", "inchikey", "txt", "smi"}

EXAMPLE_SMILES = "CC(=O)Oc1ccccc1C(=O)O"

# 高负载任务（3D 生成 / 批量）的全局队列。
# 用文件锁跨 gunicorn worker/线程串行化，最多同时跑 1 个重任务；
# 其它请求排队等待，超过 HEAVY_WAIT_SECONDS 才返回 429。
DATA_DIR = os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)
HEAVY_LOCK_PATH = os.path.join(DATA_DIR, "heavy.lock")
HEAVY_WAIT_SECONDS = int(os.environ.get("HEAVY_WAIT_SECONDS", "60"))
_HEAVY_FALLBACK = threading.BoundedSemaphore(1)

# Anonymous feedback: store only the message, category and page path.
FEEDBACK_DB = os.path.join(DATA_DIR, "feedback.sqlite3")
FEEDBACK_PER_HOUR = 10
_FEEDBACK_HITS = collections.defaultdict(collections.deque)
_FEEDBACK_LOCK = threading.Lock()


def _heavy_acquire(timeout):
    """Acquire the cross-process heavy slot. Returns a handle or None on timeout."""
    if fcntl is None:
        return _HEAVY_FALLBACK if _HEAVY_FALLBACK.acquire(timeout=timeout) else None
    try:
        fd = os.open(HEAVY_LOCK_PATH, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError:
        return _HEAVY_FALLBACK if _HEAVY_FALLBACK.acquire(timeout=timeout) else None
    deadline = time.monotonic() + timeout
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            if time.monotonic() >= deadline:
                os.close(fd)
                return None
            time.sleep(0.1)
        except OSError:
            os.close(fd)
            return _HEAVY_FALLBACK if _HEAVY_FALLBACK.acquire(timeout=timeout) else None


def _heavy_release(handle):
    if handle is None:
        return
    if isinstance(handle, int):
        try:
            fcntl.flock(handle, fcntl.LOCK_UN)
        finally:
            os.close(handle)
    else:
        _HEAVY_FALLBACK.release()


def heavy_busy(message="Server is busy with other heavy jobs, please retry in a moment",
               detail=""):
    resp = jsonify({"ok": False, "error": message,
                    "detail": detail or
                    f"Large jobs run one at a time. Please retry in about "
                    f"{HEAVY_WAIT_SECONDS} seconds."})
    resp.status_code = 429
    resp.headers["Retry-After"] = str(HEAVY_WAIT_SECONDS)
    return resp


# ────────────────────────────────────────────── 公开 API：CORS + 限流
# 真实客户端 IP 在 nginx stream(SNI) 层丢失，但若以后接入 Cloudflare 或
# PROXY protocol，这里会自动按真实 IP 分桶；否则退化为全局共享配额。
RATE_PER_CLIENT = 120          # 单客户端每分钟
RATE_GLOBAL = 300              # 全站每分钟
_RATE_LOCK = threading.Lock()
_RATE_HITS = collections.defaultdict(collections.deque)
_RATE_GLOBAL_HITS = collections.deque()


def _client_key():
    # nginx overwrites X-Real-IP with the address it actually saw. Do not
    # trust CF-Connecting-IP directly here: the DNS-only API host is reachable
    # without Cloudflare, so a client could spoof that header.
    v = (request.headers.get("X-Real-IP") or "").strip()
    if v and v not in ("127.0.0.1", "::1"):
        return v
    for part in (request.headers.get("X-Forwarded-For") or "").split(","):
        part = part.strip()
        if part and part not in ("127.0.0.1", "::1"):
            return part
    return request.remote_addr or "shared"


def _rate_limited(bucket, limit, now, window):
    while bucket and bucket[0] < window:
        bucket.popleft()
    if len(bucket) >= limit:
        return max(1, int(60 - (now - bucket[0])))
    bucket.append(now)
    return 0


@app.before_request
def _api_body_limit():
    """Reject oversized API bodies before Flask parses the JSON."""
    if request.method not in {"POST", "PUT", "PATCH"} or not request.path.startswith("/api/"):
        return None
    if request.path == "/api/feedback":
        limit = MAX_FEEDBACK_BODY
    elif request.path in {"/api/batch", "/api/v1/batch"}:
        limit = MAX_BATCH_INPUT
    else:
        limit = MAX_INPUT
    length = request.content_length or 0
    if length > limit:
        return err("Request body too large", 413,
                   f"Maximum body size for this endpoint is {limit // 1024} KB.")


@app.before_request
def _api_rate_limit():
    if not request.path.startswith("/api/") or request.method == "OPTIONS":
        return None
    now = time.monotonic()
    window = now - 60
    with _RATE_LOCK:
        retry = _rate_limited(_RATE_GLOBAL_HITS, RATE_GLOBAL, now, window)
        if not retry:
            retry = _rate_limited(_RATE_HITS[_client_key()], RATE_PER_CLIENT, now, window)
        if len(_RATE_HITS) > 5000:  # 丢弃已空的桶，避免内存膨胀
            for k in [k for k, v in _RATE_HITS.items() if not v]:
                del _RATE_HITS[k]
    if retry:
        resp = jsonify({"ok": False, "error": "Rate limit exceeded",
                        "detail": f"Try again in {retry}s. Fair use: "
                                  f"{RATE_PER_CLIENT}/min per client, {RATE_GLOBAL}/min total."})
        resp.status_code = 429
        resp.headers["Retry-After"] = str(retry)
        resp.headers["X-RateLimit-Limit"] = str(RATE_PER_CLIENT)
        resp.headers["X-RateLimit-Remaining"] = "0"
        return resp
    return None


@app.after_request
def _frame_headers(resp):
    if request.path.startswith("/embed/"):
        resp.headers.setdefault("Content-Security-Policy", "frame-ancestors https: http: 'self'")
    elif not request.path.startswith("/api/"):
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return resp


@app.after_request
def _api_cors(resp):
    if request.path.startswith("/api/") or request.path == "/health":
        resp.headers.setdefault("Access-Control-Allow-Origin", "*")
        resp.headers.setdefault("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        resp.headers.setdefault("Access-Control-Allow-Headers", "Content-Type")
        resp.headers.setdefault("Access-Control-Max-Age", "86400")
        resp.headers.setdefault("X-RateLimit-Limit", str(RATE_PER_CLIENT))
        resp.headers.setdefault(
            "X-RateLimit-Policy",
            f"{RATE_PER_CLIENT}/min per client; {RATE_GLOBAL}/min service-wide (approximate)",
        )
    return resp


@app.after_request
def _html_cache(resp):
    """Let Cloudflare cache mostly-static HTML for a short window.

    The browser revalidates quickly; a CDN Cache Rule can use s-maxage for a
    longer edge TTL. API, health and error responses are not cached here.
    """
    if (request.method == "GET" and resp.status_code == 200
            and resp.mimetype == "text/html" and not request.path.startswith("/api/")):
        resp.headers.setdefault(
            "Cache-Control", "public, max-age=60, s-maxage=300, stale-while-revalidate=60"
        )
        resp.headers.setdefault("Vary", "Accept-Encoding")
    return resp


@app.after_request
def _api_noindex(resp):
    """Noindex machine-readable /api/ responses on the main site.

    The docs page is /api, which does not start with /api/, so it stays
    indexable. api.seqandchem.com already sends this header from nginx.
    """
    host = request.host.partition(":")[0].lower()
    if host != "api.seqandchem.com" and request.path.startswith("/api/"):
        resp.headers["X-Robots-Tag"] = "noindex"
    return resp


MIME_BY_FORMAT = {
    "png": "image/png",
    "svg": "image/svg+xml",
    "pdf": "application/pdf",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "tif": "image/tiff",
    "tiff": "image/tiff",
    "stl": "model/stl",
    "ply": "application/octet-stream",
    "pdf": "application/pdf",
}


# ────────────────────────────────────────────── 工具函数
@lru_cache(maxsize=1)
def supported_formats():
    """Supported formats with read/write capability"""
    try:
        out = subprocess.run(
            [OBABEL, "-L", "formats"], capture_output=True, text=True, timeout=30
        ).stdout
    except Exception:
        return {}

    formats = {}
    for line in out.splitlines():
        m = re.match(r"^\s*([A-Za-z0-9]+)\s+--\s+(.*)$", line)
        if not m:
            continue
        fid, desc = m.group(1), m.group(2).strip()
        can_read = "[Write-only]" not in desc
        can_write = "[Read-only]" not in desc
        desc = re.sub(r"\s*\[(Read-only|Write-only)\]\s*$", "", desc).strip()
        formats[fid] = {"desc": desc, "read": can_read, "write": can_write}
    return formats


def valid_format(fmt):
    if not fmt or not re.fullmatch(r"[A-Za-z0-9]+", fmt):
        return False
    return fmt in supported_formats()


def run_obabel(args, data=b"", timeout=TIMEOUT):
    """Run obabel"""
    try:
        proc = subprocess.run(
            [OBABEL] + args,
            input=data,
            capture_output=True,
            timeout=timeout,
        )
        return proc.returncode, proc.stdout, proc.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return 124, b"", "Timed out after %d seconds, please reduce input size" % timeout
    except Exception as exc:  # noqa: BLE001
        return 1, b"", "Execution failed: %s" % exc


def payload(max_bytes=MAX_INPUT):
    length = request.content_length or 0
    if length > max_bytes:
        raise ValueError(
            f"Input too large: {length / 1048576:.1f} MB "
            f"(limit {max_bytes // 1048576} MB)"
        )
    data = request.get_json(silent=True) or {}
    text = data.get("data", "")
    if not isinstance(text, str):
        text = ""
    size = len(text.encode("utf-8", "ignore"))
    if size > max_bytes:
        raise ValueError(f"Input too large: {size / 1048576:.1f} MB "
                         f"(limit {max_bytes // 1048576} MB)")
    return data, text


def err(message, code=400, detail=""):
    return jsonify({"ok": False, "error": message, "detail": detail}), code


def _smarts_is_invalid(errtext):
    """OpenBabel 3.1.1 对非法 -s 模式仍返回退出码 0，只在 stderr 写 SMARTS Error。

    合法但零命中时 stderr 只有 “0 molecules converted”，不能靠退出码区分。
    """
    return "SMARTS Error" in errtext or "in SMARTSError" in errtext


def _obabel_error(frm, errtext):
    """Turn an OpenBabel stderr dump into something a user can act on."""
    raw = errtext.strip()[:2000] or "No output"
    low = raw.lower()
    if "cannot read" in low or "error in reading file" in low or "parse error" in low:
        return err(f"Could not read the input as {frm.upper()}", 422,
                   "The data does not look like that format — check the input format "
                   f"selector matches the file. OpenBabel said: {raw[:600]}")
    return err("Conversion failed", 422, raw)


# ────────────────────────────────────────────── 路由
_STATIC_CACHE = {}


@app.get("/<path:filename>")
def serve_static(filename):
    """自实现静态文件路由：gzip 压缩 + ETag + 1 天缓存"""
    root = os.path.join(BASE_DIR, "static")
    full = os.path.abspath(os.path.join(root, filename))
    if not full.startswith(root + os.sep) or not os.path.isfile(full):
        abort(404)

    mtime = int(os.path.getmtime(full))
    cached = _STATIC_CACHE.get(full)
    if not cached or cached[0] != mtime:
        with open(full, "rb") as fh:
            raw = fh.read()
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if full.endswith(".js"):
            ctype = "application/javascript"
        elif full.endswith(".css"):
            ctype = "text/css"
        elif full.endswith(".svg"):
            ctype = "image/svg+xml"
        _STATIC_CACHE[full] = (mtime, raw, gzip.compress(raw, 6), ctype)
        cached = _STATIC_CACHE[full]

    mtime, raw, gz, ctype = cached
    etag = f'"{mtime}-{len(raw)}"'
    if request.headers.get("If-None-Match") == etag:
        return Response(status=304)

    use_gzip = "gzip" in request.headers.get("Accept-Encoding", "") and len(raw) > 500
    resp = Response(gz if use_gzip else raw, mimetype=ctype)
    if use_gzip:
        resp.headers["Content-Encoding"] = "gzip"
        resp.headers["Vary"] = "Accept-Encoding"
    versioned = "v" in request.args
    resp.headers["Cache-Control"] = (
        "public, max-age=31536000, immutable" if versioned
        else "public, max-age=86400"
    )
    resp.headers["ETag"] = etag
    return resp


PAGE_META = {
    "index": {
        "page": "home",
        "template": "index.html",
        "title": "SeqChem — Free Chemistry & Bioinformatics Tools",
        "description": "Free online chemistry and bioinformatics tools: convert SMILES, InChI, "
                       "MOL and SDF, compute properties, draw structures and process FASTA/FASTQ.",
    },
    "convert": {
        "page": "convert",
        "template": "convert.html",
        "title": "Chemical Format Converter — SMILES, InChI, MOL, SDF, PDB",
        "description": "Convert chemical file formats online: SMILES to InChI, SDF to SMILES, "
                       "MOL to PDB, SMILES to 3D SDF and 190+ more formats, free and without registration.",
    },
    "properties": {
        "page": "properties",
        "template": "properties.html",
        "title": "Molecular Property Calculator — MW, logP, TPSA, HBD, HBA",
        "description": "Calculate molecular weight, logP, TPSA, hydrogen bond donors and "
                       "acceptors, rotatable bonds, InChI and InChIKey from SMILES or a structure "
                       "file. Includes descriptor definitions and a worked example.",
    },
    "depict": {
        "page": "depict",
        "template": "depict.html",
        "title": "2D Structure Generator — Draw Molecules from SMILES (SVG)",
        "description": "Draw a 2D chemical structure from SMILES or InChI and download it as a "
                       "scalable SVG image. Free online molecule drawing tool.",
    },
    "3d": {
        "page": "3d",
        "template": "three_d.html",
        "title": "3D Molecular Structure Generator — SMILES to 3D Conformer",
        "description": "Generate an interactive 3D molecular conformer from SMILES, InChI, MOL, "
                       "SDF or PDB. OpenBabel force-field optimisation, browser viewer and SDF "
                       "download.",
    },
    "substructure": {
        "page": "substructure",
        "template": "substructure.html",
        "title": "SMARTS Substructure Search — Filter Molecules by Pattern",
        "description": "Search a list of molecules for a SMARTS substructure pattern online. "
                       "Filter compound libraries by functional group, ring or atom type.",
    },
    "similarity": {
        "page": "similarity",
        "template": "similarity.html",
        "title": "Tanimoto Similarity Calculator — Molecular Similarity Online",
        "description": "Compare two molecules with the Tanimoto coefficient using FP2, FP3, FP4 "
                       "or MACCS fingerprints. Includes score interpretation, fingerprint guide "
                       "and worked example.",
    },
}


CREDITS = {
    "index": "chemistry by OpenBabel · IUPAC names by OPSIN · sequences in Python",
    "formula": "formula parsing in Python · structures by OpenBabel",
    "iupac": "name parsing by OPSIN with PubChem fallback · depiction by OpenBabel",
    "bio": "sequence tools implemented in Python",
}
DEFAULT_CREDIT = "molecule tools powered by OpenBabel 3.1.1"


def _credit_for(key):
    if key.startswith("bio"):
        return CREDITS["bio"]
    return CREDITS.get(key, DEFAULT_CREDIT)


NAV_KEYS = {"convert", "properties", "depict", "3d", "substructure", "similarity",
            "lipinski", "batch", "formula", "bio", "iupac"}

PAGE_META.update({
    "smiles-to-inchi": {
        "page": "convert", "nav": "", "template": "smiles_to_inchi.html",
        "title": "SMILES to InChI Converter — Free Online Chemistry Tool",
        "description": "Convert a SMILES string to standard InChI and InChIKey online. "
                       "Canonical, IUPAC-standard identifier for database lookup and deduplication.",
        "h1": "SMILES to InChI Converter",
        "lead": "Turn a SMILES string into a standard InChI — the layered, canonical IUPAC "
                "identifier used for registration, deduplication and database lookup. Different "
                "valid SMILES for the same structure produce the same InChI. This page returns the "
                "full InChI string, not the 27-character InChIKey hash; use SMILES to InChIKey when "
                "you only need the key, or InChI to SMILES when you already have an InChI and need "
                "an editable structure line. For when to choose SMILES, InChI or InChIKey — and why "
                "SMILES is a poor database key — see SMILES vs InChI vs InChIKey.",
        "lead_html": "Turn a SMILES string into a standard InChI — the layered, canonical IUPAC "
                "identifier used for registration, deduplication and database lookup. Different "
                "valid SMILES for the same structure produce the same InChI. This page returns the "
                "full InChI string, not the 27-character InChIKey hash; use "
                "<a href=\"/smiles-to-inchikey\">SMILES to InChIKey</a> when you only need the key, "
                "or <a href=\"/inchi-to-smiles\">InChI to SMILES</a> when you already have an InChI "
                "and need an editable structure line. For when to choose SMILES, InChI or InChIKey "
                "— and why SMILES is a poor database key — see "
                "<a href=\"/guides/smiles-inchi-inchikey\">SMILES vs InChI vs InChIKey</a>.",
        "from_fmt": "smi", "to_fmt": "inchi",
        "placeholder": "e.g. CC(=O)Oc1ccccc1C(=O)O",
    },
    "inchi-to-smiles": {
        "page": "convert", "nav": "", "template": "inchi_to_smiles.html",
        "title": "InChI to SMILES Converter — Free Online Chemistry Tool",
        "description": "Convert InChI identifiers back to SMILES strings online with OpenBabel. "
                       "Free, instant, no registration required.",
        "h1": "InChI to SMILES Converter",
        "lead": "Recover a usable SMILES string from an InChI so you can paste it into a viewer, "
                "editor, model or script. Connectivity and defined stereochemistry come back; the "
                "exact SMILES text may differ from the string that originally produced the InChI. "
                "This page starts from InChI, not from SMILES to InChI, and it does not decode an "
                "InChIKey — keys are one-way. For how InChI differs from SMILES and from the "
                "one-way InChIKey, see SMILES vs InChI vs InChIKey.",
        "lead_html": "Recover a usable SMILES string from an InChI so you can paste it into a viewer, "
                "editor, model or script. Connectivity and defined stereochemistry come back; the "
                "exact SMILES text may differ from the string that originally produced the InChI. "
                "This page starts from InChI, not from <a href=\"/smiles-to-inchi\">SMILES to InChI</a>, "
                "and it does not decode an InChIKey — keys are one-way. For how InChI differs from "
                "SMILES and from the one-way InChIKey, see "
                "<a href=\"/guides/smiles-inchi-inchikey\">SMILES vs InChI vs InChIKey</a>.",
        "from_fmt": "inchi", "to_fmt": "smi",
        "placeholder": "e.g. InChI=1S/C9H8O4/c1-6(10)13-8-5-3-2-4-7(8)9(11)12/h2-5H,1H3,(H,11,12)",
    },
    "sdf-to-smiles": {
        "page": "convert", "nav": "", "template": "sdf_to_smiles.html",
        "title": "SDF to SMILES Converter — Free Online Chemistry Tool",
        "description": "Convert SDF and SD structure files to SMILES strings. Multi-record files "
                       "are supported — one SMILES per molecule in the same order, with "
                       "stereochemistry preserved and an optional canonical output.",
        "h1": "SDF to SMILES Converter",
        "lead": "Flatten an SDF / SD compound library into one SMILES string per molecule, in the "
                "same order as the file. Paste a multi-record file (records end with $$$$) or "
                "upload it. This page is for a library, not a single MOL file — use MOL to SMILES "
                "when the input is one molecule. Coordinates and SDF data fields are not written "
                "into the SMILES; join any property table back by record order if you still need "
                "those values.",
        "from_fmt": "sdf", "to_fmt": "smi",
        "placeholder": "Paste SDF records (separated by $$$$) or upload a .sdf file",
    },
    "mol-to-smiles": {
        "page": "convert", "nav": "", "template": "mol_to_smiles.html",
        "title": "MOL to SMILES Converter — Free Online Chemistry Tool",
        "description": "Convert MDL MOL files to SMILES strings online. Preserves connectivity, "
                       "charges and defined stereochemistry; works with ChemDraw, Marvin, "
                       "Avogadro and V2000/V3000 files.",
        "h1": "MOL to SMILES Converter",
        "lead": "Turn one MDL MOL record — the single-structure file ChemDraw, Marvin and "
                "Avogadro export — into a SMILES string you can search, paste into a script, or "
                "store in a spreadsheet. SMILES keeps connectivity, formal charges and defined "
                "stereochemistry; it does not keep the 2D or 3D coordinates from the MOL file. If "
                "the file has more than one record, use SDF to SMILES instead.",
        "from_fmt": "mol", "to_fmt": "smi",
        "placeholder": "Paste the contents of a .mol file or upload it",
    },
    "smiles-to-sdf": {
        "page": "convert", "nav": "", "template": "smiles_to_sdf.html",
        "title": "SMILES to SDF Converter — Free 3D Structure Generator",
        "description": "Convert SMILES to SDF structure files online, with optional 3D conformer "
                       "generation. Ready for docking, molecular viewers and modelling pipelines.",
        "h1": "SMILES to SDF Converter",
        "lead": "Generate an SDF structure file from SMILES. Check “3D coordinates” to get a "
                "force-field optimised conformer instead of a flat 2D layout.",
        "from_fmt": "smi", "to_fmt": "sdf",
        "placeholder": "e.g. CC(=O)Oc1ccccc1C(=O)O",
    },
    "smiles-to-png": {
        "page": "convert", "nav": "", "template": "smiles_to_png.html",
        "title": "SMILES to PNG — Draw Molecule Structure Images Online",
        "description": "Generate a 300 × 300 PNG structure image from a SMILES string. Free online "
                       "molecule depiction tool with a white background; use SVG for scalable "
                       "figures.",
        "h1": "SMILES to PNG",
        "lead": "Render a SMILES string as a 300 × 300 PNG structure image with a white "
                "background, ready to paste into a slide, a chat message or a compound thumbnail. "
                "This is a picture, not a structure file, and it is not a scalable vector: for a "
                "paper or a poster, use the SVG depiction tool; for coordinates, use SMILES to MOL.",
        "from_fmt": "smi", "to_fmt": "png",
        "placeholder": "e.g. CC(=O)Oc1ccccc1C(=O)O",
    },
    "lipinski": {
        "page": "lipinski", "template": "lipinski.html",
        "title": "Lipinski Rule of Five Calculator — Drug-likeness Checker",
        "description": "Check a molecule against Lipinski's rule of five and the Veber rules: "
                       "molecular weight, logP, hydrogen bond donors and acceptors, TPSA and "
                       "rotatable bonds. Free online calculator with worked examples.",
    },
})


# ---------------------------------------------------------------- 长尾转换页
FMT_LABEL = {
    "smi": "SMILES", "can": "SMILES", "inchi": "InChI", "inchikey": "InChIKey",
    "mol": "MOL", "sdf": "SDF", "mol2": "MOL2", "pdb": "PDB", "xyz": "XYZ",
    "cml": "CML", "png": "PNG", "svg": "SVG", "json": "JSON",
}
_PRESET_SLUGS = list(PRESETS)


def _fmt_label(fmt):
    return FMT_LABEL.get(fmt, fmt.upper())


def _preset_link(slug):
    cfg = PRESETS[slug]
    return {"slug": slug,
            "label": f'{_fmt_label(cfg["from_fmt"])} → {_fmt_label(cfg["to_fmt"])}'}


def _related_presets(slug):
    cfg = PRESETS[slug]
    same = [s for s in _PRESET_SLUGS if s != slug and
            (PRESETS[s]["from_fmt"] == cfg["from_fmt"] or PRESETS[s]["to_fmt"] == cfg["to_fmt"])]
    rest = [s for s in _PRESET_SLUGS if s != slug and s not in same]
    return [_preset_link(s) for s in (same + rest)[:6]]


for _slug, _cfg in PRESETS.items():
    PAGE_META[_slug] = {
        "page": "convert", "nav": "", "template": "preset.html",
        "title": _cfg["title"], "description": _cfg["description"],
        "h1": _cfg["h1"], "lead": _cfg["lead"],
        "lead_html": _cfg.get("lead_html", ""),
        "from_fmt": _cfg["from_fmt"], "to_fmt": _cfg["to_fmt"],
        "placeholder": _cfg["placeholder"], "prose": _cfg["prose"],
        "gen3d_default": _cfg.get("gen3d_default", False),
        "related": _related_presets(_slug),
    }
    app.add_url_rule("/" + _slug, endpoint="preset_" + _slug.replace("-", "_"),
                     view_func=(lambda k=_slug: _render(k)))

# /convert 页面上的转换器目录（内链，帮助收录）
_CURATED = [
    ("smiles-to-inchi", "SMILES → InChI"),
    ("inchi-to-smiles", "InChI → SMILES"),
    ("sdf-to-smiles", "SDF → SMILES"),
    ("mol-to-smiles", "MOL → SMILES"),
    ("smiles-to-sdf", "SMILES → SDF"),
    ("smiles-to-png", "SMILES → PNG"),
]
PAGE_META["convert"]["converters"] = (
    [{"slug": s, "label": lb} for s, lb in _CURATED]
    + [_preset_link(s) for s in PRESETS]
)

PAGE_META["embed"] = {
    "page": "embed", "nav": "", "template": "embed_docs.html",
    "title": "Embed a Chemistry Converter — Free iframe Widget",
    "description": "Drop a working SMILES / InChI / MOL / SDF converter into your own site with one "
                   "iframe line. Free, no API key, no tracking of your readers.",
}

PAGE_META["api"] = {
    "page": "api", "nav": "", "template": "api_docs.html",
    "title": "Free Chemistry API — JSON Converter, Descriptors, Depiction",
    "description": "Free JSON API: convert 190+ chemical formats, compute descriptors, draw "
                   "structures, parse IUPAC names and process FASTA/FASTQ. No API key, OpenAPI spec.",
}


def _base_url():
    return os.environ.get("BASE_URL", request.url_root).rstrip("/")


def _render(key):
    meta = dict(PAGE_META[key])
    template = meta.pop("template")
    meta.setdefault("nav", key if key in NAV_KEYS else "")
    # Use the URL actually being served: page keys and route paths differ for
    # iupac ("iupac" -> /iupac-to-structure) and bio ("bio" -> /bio/).
    path = "" if key == "index" else request.path
    page_name = "" if key == "index" else meta["title"].split("—")[0].strip()
    return render_template(template, canonical=_base_url() + path,
                           home_url=_base_url(), page_name=page_name,
                           credit=_credit_for(key), **meta)


@app.get("/")
def page_index():
    return _render("index")


@app.get("/convert")
def page_convert():
    return _render("convert")


@app.get("/properties")
def page_properties():
    return _render("properties")


@app.get("/depict")
def page_depict():
    return _render("depict")


@app.get("/3d")
def page_3d():
    return _render("3d")


@app.get("/substructure")
def page_substructure():
    return _render("substructure")


@app.get("/similarity")
def page_similarity():
    return _render("similarity")


@app.get("/smiles-to-inchi")
def page_smiles_to_inchi():
    return _render("smiles-to-inchi")


@app.get("/inchi-to-smiles")
def page_inchi_to_smiles():
    return _render("inchi-to-smiles")


@app.get("/sdf-to-smiles")
def page_sdf_to_smiles():
    return _render("sdf-to-smiles")


@app.get("/mol-to-smiles")
def page_mol_to_smiles():
    return _render("mol-to-smiles")


@app.get("/smiles-to-sdf")
def page_smiles_to_sdf():
    return _render("smiles-to-sdf")


@app.get("/smiles-to-png")
def page_smiles_to_png():
    return _render("smiles-to-png")


@app.get("/lipinski")
def page_lipinski():
    return _render("lipinski")




BIO_PAGES = {
    "bio-fasta-to-fastq": {
        "path": "/bio/fasta-to-fastq", "op": "fasta2fastq", "template": "bio_fasta_to_fastq.html",
        "title": "FASTA to FASTQ Converter — Free Online Bioinformatics Tool",
        "description": "Convert FASTA sequences to FASTQ format by adding placeholder quality scores. "
                       "Free online bioinformatics converter, multi-record files supported.",
        "h1": "FASTA to FASTQ Converter",
        "lead": "Turn FASTA into valid FASTQ by adding a uniform placeholder quality score to every "
                "base. Sequence letters are unchanged; headers become @ headers; each record becomes "
                "the standard four-line FASTQ layout. This page invents qualities for pipelines that "
                "insist on FASTQ — it is not a sequencer, and it is not the reverse converter that "
                "strips qualities from real reads. The page always writes the character I (Phred 40 "
                "on the Sanger / Illumina 1.8+ scale); there is no quality-score control on the widget.",
        "input_label": "FASTA input", "action": "Convert to FASTQ", "show_frame": False,
        "placeholder": ">seq1\nATGGCCATTGTAATGGGCCGCTGAAAGGGTGCCCGATAG",
    },
    "bio-fastq-to-fasta": {
        "path": "/bio/fastq-to-fasta", "op": "fastq2fasta", "template": "bio_fastq_to_fasta.html",
        "title": "FASTQ to FASTA Converter — Free Online Bioinformatics Tool",
        "description": "Convert FASTQ sequencing reads to FASTA by removing quality scores. "
                       "Free online bioinformatics tool, multi-record files supported.",
        "h1": "FASTQ to FASTA Converter",
        "lead": "Strip per-base quality scores from FASTQ reads and keep clean FASTA sequences for "
                "alignment, assembly or BLAST. Headers stay (with @ changed to >); the sequence is "
                "unchanged; the + line and the quality string are discarded. This is the one-way "
                "cleanup after you already have reads — not the placeholder FASTA to FASTQ tool, "
                "and not a trimmer or adapter remover.",
        "input_label": "FASTQ input", "action": "Convert to FASTA", "show_frame": False,
        "placeholder": "@read1\nATGGCCATTGTAATGGGCCGCTGAAAGGGTGCCCGATAG\n+\nIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIII",
    },
    "bio-gc-content": {
        "path": "/bio/gc-content", "op": "stats", "template": "bio_gc_content.html",
        "title": "GC Content Calculator — Formula, Primer & Sequence Stats",
        "description": "Calculate GC content, AT content, length, N count and GC/AT skew for DNA "
                       "or RNA sequences. Includes the GC formula, primer guidance and "
                       "multi-FASTA support.",
        "h1": "GC Content Calculator",
        "lead": "Calculate GC content, AT content, length, N and other ambiguous-base counts, and "
                "GC/AT skew for each DNA or RNA record in a FASTA file. The GC percentage uses "
                "every base in the denominator, including N, so a gappy sequence reports a lower "
                "GC content than the same sequence with the Ns removed. Use this for composition "
                "and primer GC checks; melting temperature belongs on the primer Tm calculator.",
        "input_label": "FASTA input", "action": "Calculate statistics", "show_frame": False,
        "placeholder": ">seq1\nATGGCCATTGTAATGGGCCGCTGAAAGGGTGCCCGATAG",
    },
    "bio-reverse-complement": {
        "path": "/bio/reverse-complement", "op": "revcomp", "template": "bio_reverse_complement.html",
        "title": "Reverse Complement Calculator — DNA Sequence Tool",
        "description": "Calculate the reverse complement of a DNA sequence online. Supports IUPAC "
                       "ambiguity codes, lowercase bases and multi-record FASTA input.",
        "h1": "Reverse Complement Calculator",
        "lead": "Paste a DNA sequence or FASTA file to get its reverse complement, written "
                "5′→3′, with IUPAC ambiguity codes handled correctly. Use this when you are "
                "designing a reverse primer, checking an oligo, or reading the opposite strand — "
                "not when you only want the sequence reversed, and not as a substitute for a Tm "
                "calculator.",
        "input_label": "DNA sequence or FASTA", "action": "Reverse complement", "show_frame": False,
        "placeholder": "ATGGCCATTGTAATGGGCCGCTGAAAGGGTGCCCGATAG",
    },
    "bio-translate": {
        "path": "/bio/translate", "op": "translate", "template": "bio_translate.html",
        "title": "DNA to Protein Translation — Codon Chart & Amino Acid Decoder",
        "description": "Translate a DNA or RNA sequence into amino acids in a chosen forward "
                       "reading frame, using the standard genetic code. Includes a codon chart and "
                       "an amino acid decoder. It does not search for the first start codon.",
        "h1": "DNA to Protein Translation",
        "lead": "Translate a DNA or RNA sequence into amino acids with the standard genetic code, "
                "in the forward reading frame you select (+1, +2 or +3). The tool starts at the "
                "first base of that frame; it does not search for an ATG or predict an open "
                "reading frame. A codon chart and an amino acid decoder are below. For the "
                "opposite strand, reverse-complement the sequence first.",
        "input_label": "DNA or RNA sequence", "action": "Translate", "show_frame": True,
        "placeholder": ">seq1\nATGGCCATTGTAATGGGCCGCTGAAAGGGTGCCCGATAG",
    },
    "bio-protein-mw": {
        "path": "/protein-molecular-weight-calculator", "op": "protein_mw",
        "template": "bio_protein_mw.html",
        "title": "Protein Molecular Weight Calculator — Sequence to kDa",
        "description": "Calculate the average and monoisotopic molecular weight of a protein or "
                       "peptide from its amino acid sequence or FASTA file. Free online calculator "
                       "with worked examples and ambiguity notes.",
        "h1": "Protein Molecular Weight Calculator",
        "lead": "Paste a protein or peptide sequence, in one-letter code or FASTA, to get the "
                "average molecular weight and the monoisotopic mass in Da and kDa. The result is "
                "the reduced, unmodified chain: no disulfide subtraction, and no post-translational "
                "modifications. For a small-molecule formula or SMILES, use the molecular weight "
                "calculator; for a DNA or RNA oligo, use the DNA molecular weight calculator.",
        "input_label": "Protein sequence (one-letter code or FASTA)",
        "action": "Calculate molecular weight", "show_frame": False,
        "placeholder": ">peptide\nDRVYIHPF",
    },
    "bio-dna-mw": {
        "path": "/dna-molecular-weight-calculator", "op": "dna_mw",
        "template": "bio_dna_mw.html",
        "title": "DNA Molecular Weight Calculator — ssDNA & dsDNA",
        "description": "Calculate the molecular weight of single-stranded and double-stranded DNA "
                       "or RNA from a sequence, with base composition and GC content. Free online "
                       "calculator with worked examples.",
        "h1": "DNA Molecular Weight Calculator",
        "lead": "Paste a DNA or RNA sequence to get the single-stranded and double-stranded "
                "molecular weight, the base composition and the GC content. Masses are calculated "
                "from nucleotide residue averages for the strand you paste, not from a chemical "
                "formula, so this is not the small-molecule molecular weight calculator. Melting "
                "temperature belongs on the primer Tm calculator; this page reports mass and "
                "composition only.",
        "input_label": "DNA or RNA sequence", "action": "Calculate molecular weight",
        "show_frame": False,
        "placeholder": "ATGGCCATTGTAATGGGCCGCTGAAAGGGTGCCCGATAG",
    },
    "bio-primer-tm": {
        "path": "/primer-tm-calculator", "op": "primer_tm",
        "template": "bio_primer_tm.html",
        "title": "Primer Tm Calculator — Melting Temperature & GC Content",
        "description": "Calculate primer melting temperature (Tm) and GC content from a sequence. "
                       "Includes Wallace and salt-adjusted estimates, 3′ end GC and batch FASTA "
                       "support. Free online primer design calculator.",
        "h1": "Primer Tm Calculator",
        "lead": "Paste one or more primer sequences to estimate melting temperature with the "
                "Wallace rule and a salt-adjusted formula, and to read GC content and the GC "
                "count of the last five bases at the 3′ end. This page is a Tm estimate, not a "
                "nearest-neighbor design tool, and it is not a substitute for the GC content "
                "calculator when you only need composition. The salt-adjusted value on this page "
                "uses 50 mM Na⁺; the widget does not take a different salt concentration, and it "
                "does not include Mg²⁺, dNTPs or primer concentration.",
        "input_label": "Primer sequence (one per line or FASTA)",
        "action": "Calculate Tm", "show_frame": False,
        "placeholder": "ATGGCCATTGTAATGGGCCG",
    },
}

PAGE_META.update({
    "batch": {
        "page": "batch", "template": "batch.html",
        "title": "Batch Chemical Converter — Convert Hundreds of Molecules",
        "description": "Convert SDF, SMILES or MOL files in bulk. Upload a compound library and "
                       "get the whole file converted to another chemical format in one run.",
    },
    "formula": {
        "page": "formula", "template": "formula.html",
        "title": "Molecular Weight Calculator — Average MW from Formula or SMILES",
        "description": "Calculate average molecular weight and elemental composition from a chemical "
                       "formula, or from a structure in SMILES, MOL, SDF, PDB or InChI. For weighing "
                       "a sample or preparing a solution, not for monoisotopic mass or file conversion.",
    },
    "iupac": {
        "page": "iupac", "template": "iupac.html",
        "title": "IUPAC Name to Structure — SMILES, InChI and a 2D Drawing",
        "description": "Convert an IUPAC name or common chemical name into a structure: SMILES, "
                       "InChI, InChIKey and a 2D image. Powered by OPSIN with a PubChem fallback. "
                       "Free online name-to-structure tool.",
    },
    "bio": {
        "page": "bio", "template": "bio_index.html",
        "title": "FASTA / FASTQ Sequence Tools — Free Bioinformatics Utilities",
        "description": "Free online bioinformatics tools: FASTA to FASTQ, FASTQ to FASTA, GC "
                       "content, reverse complement, DNA to protein translation, codon chart and "
                       "protein/DNA molecular weight calculators.",
    },
    "codon-chart": {
        "page": "codon-chart", "template": "codon_chart.html",
        "title": "Codon Chart — Printable DNA & RNA Codon Table",
        "description": "A complete codon chart for the standard genetic code: 64 codons, amino "
                       "acids, start and stop codons, one-letter and three-letter codes, and a "
                       "printable reference.",
    },
    "privacy": {
        "page": "privacy", "template": "privacy.html",
        "title": "Privacy Policy — How SeqChem Handles Data",
        "description": "What SeqChem stores: anonymous feedback and aggregate analytics. "
                       "No accounts, no advertising cookies, and no sale of personal data.",
    },
    "about": {
        "page": "about", "template": "about.html",
        "title": "About SeqChem — Free Chemistry & Bioinformatics Tools",
        "description": "Who maintains SeqChem, how the tools work (OpenBabel, OPSIN, PubChem), "
                       "how data is handled, and the limits of the service.",
    },
})


def _bio_view(key):
    cfg = dict(BIO_PAGES[key])
    path = cfg.pop("path")
    template = cfg.pop("template")
    page_name = cfg["title"].split("—")[0].strip()
    return render_template(template, canonical=_base_url() + path, page="bio", nav="bio",
                           home_url=_base_url(), page_name=page_name,
                           credit=CREDITS["bio"], **cfg)


for _key, _cfg in BIO_PAGES.items():
    app.add_url_rule(_cfg["path"], endpoint=_key.replace("-", "_"), view_func=(lambda k=_key: _bio_view(k)))


@app.get("/batch")
def page_batch():
    return _render("batch")


@app.get("/formula")
def page_formula():
    return _render("formula")


@app.get("/iupac-to-structure")
def page_iupac():
    return _render("iupac")


def _legacy_iupac_redirect():
    target = "/iupac-to-structure"
    if request.query_string:
        target += "?" + request.query_string.decode()
    return redirect(target, code=301)


def _slashless_redirect(target):
    """301 one exact trailing-slash URL to its slashless canonical path."""
    if request.query_string:
        target += "?" + request.query_string.decode()
    return redirect(target, code=301)


@app.get("/iupac")
@app.get("/iupac/")
def page_iupac_legacy():
    return _legacy_iupac_redirect()


@app.get("/iupac-to-structure/")
def page_iupac_trailing():
    return _legacy_iupac_redirect()


@app.get("/bio/")
def page_bio_index():
    return _render("bio")


@app.get("/codon-chart")
def page_codon_chart():
    return _render("codon-chart")


# ---------------------------------------------------------------- 教程文章
GUIDE_DATE = "2026-11-16"


def _guide_view(slug):
    g = GUIDES[slug]
    return render_template("guide.html", canonical=_base_url() + g["path"],
                           home_url=_base_url(), page="guides", nav="",
                           page_name=g["h1"], credit=_credit_for("index"),
                           h1=g["h1"], title=g["title"], description=g["description"],
                           lead=g["lead"], prose=g["prose"], related=g["related"],
                           published=GUIDE_DATE)


for _slug, _g in GUIDES.items():
    app.add_url_rule(_g["path"], endpoint="guide_" + _slug.replace("-", "_"),
                     view_func=(lambda k=_slug: _guide_view(k)))


@app.get("/privacy")
def page_privacy():
    return _render("privacy")


@app.get("/about")
def page_about():
    return _render("about")


@app.get("/about/")
def page_about_trailing():
    return _slashless_redirect("/about")


@app.get("/guides/")
def page_guides_index():
    return render_template("guides_index.html",
                           canonical=_base_url() + GUIDE_INDEX["path"],
                           home_url=_base_url(), page="guides", nav="",
                           page_name=GUIDE_INDEX["h1"], credit=_credit_for("index"),
                           title=GUIDE_INDEX["title"],
                           description=GUIDE_INDEX["description"],
                           guides=[{"path": g["path"], "h1": g["h1"], "lead": g["lead"]}
                                   for g in GUIDES.values()])


# ---------------------------------------------------------------- 可嵌入组件
EMBED_TARGETS = ["can", "inchi", "inchikey", "mol", "sdf", "mol2", "pdb", "xyz", "cml", "svg", "png"]
EMBED_LABELS = {
    "can": "SMILES (canonical)", "inchi": "InChI", "inchikey": "InChIKey",
    "mol": "MOL", "sdf": "SDF", "mol2": "MOL2", "pdb": "PDB", "xyz": "XYZ",
    "cml": "CML", "svg": "SVG image", "png": "PNG image",
}


@app.get("/embed")
def page_embed():
    return _render("embed")


@app.get("/embed/")
def page_embed_trailing():
    return _slashless_redirect("/embed")


@app.get("/embed/convert")
def page_embed_convert():
    frm = (request.args.get("from") or "").strip() or "smi"
    to = (request.args.get("to") or "").strip() or "mol"
    if not valid_format(frm):
        frm = "smi"
    if to not in EMBED_TARGETS:
        to = "mol"
    title = (request.args.get("title") or "").strip()[:80]
    if not title:
        title = f"{FMT_LABEL.get(frm, frm.upper())} → {EMBED_LABELS.get(to, to.upper())}"
    return render_template(
        "embed_widget.html", title=title, from_fmt=frm, to_fmt=to,
        to_options=[{"id": f, "label": EMBED_LABELS[f]} for f in EMBED_TARGETS],
        placeholder="e.g. CC(=O)Oc1ccccc1C(=O)O",
        home_url=_base_url(),
    )


@app.get("/llms.txt")
def llms_txt():
    """Summary for LLM crawlers and agent tooling (https://llmstxt.org)."""
    base = _base_url()
    out = [
        "# SeqChem",
        "",
        "> Free online chemistry and bioinformatics tools. Convert between 190+ chemical formats, "
        "compute molecular descriptors, draw 2D structures, generate 3D conformers, run SMARTS "
        "substructure and Tanimoto similarity searches, resolve IUPAC names, and process "
        "FASTA/FASTQ sequences. No account, no paywall. Everything runs server-side through "
        "OpenBabel; the sequence tools are implemented in Python.",
        "",
        "## Core tools",
    ]
    core = [
        ("/convert", "Format converter", "Any OpenBabel-readable format to any writable one."),
        ("/properties", "Molecular properties", "Formula, MW, logP, TPSA, HBD, HBA, rotatable bonds, InChI, InChIKey."),
        ("/depict", "2D depiction", "Render a SMILES or InChI as a scalable SVG structure."),
        ("/3d", "3D structure", "Generate a force-field optimised conformer and view it in the browser."),
        ("/substructure", "Substructure search", "Filter a molecule list by a SMARTS pattern."),
        ("/similarity", "Molecular similarity", "Tanimoto coefficient over FP2, FP3, FP4 or MACCS."),
        ("/lipinski", "Drug-likeness", "Lipinski rule of five plus Veber criteria."),
        ("/batch", "Batch converter", "Whole compound libraries, up to 5,000 records per run."),
        ("/formula", "Formula calculator", "Molecular weight and composition from a formula or a structure."),
        ("/iupac-to-structure", "IUPAC name to structure", "OPSIN parsing with SMILES, InChI and InChIKey output."),
    ]
    for path, name, desc in core:
        out.append(f"- [{name}]({base}{path}): {desc}")

    out += ["", "## One-click converters"]
    for slug, cfg in PRESETS.items():
        label = f'{_fmt_label(cfg["from_fmt"])} to {_fmt_label(cfg["to_fmt"])}'
        out.append(f"- [{label}]({base}/{slug})")

    out += ["", "## Sequence tools"]
    for key, cfg in BIO_PAGES.items():
        name = cfg["title"].split("—")[0].strip()
        out.append(f"- [{name}]({base}{cfg['path']})")

    out += ["", "## Guides"]
    for key, g in GUIDES.items():
        out.append(f"- [{g['h1']}]({base}{g['path']})")

    out += [
        "",
        "## API",
        f"- [API documentation]({base}/api): JSON endpoints for conversion, descriptors, depiction, "
        "3D generation, substructure, similarity, IUPAC names, batch and FASTA/FASTQ.",
        f"- [OpenAPI 3.0 spec]({base}/api/openapi.json)",
        f"- [Embeddable converter]({base}/embed): one-line iframe widget",
        "",
        "## Notes",
        "- All endpoints are free and keyless; fair use is 120 requests/minute per client.",
        "- Batch limit: 64 MB input, 5,000 records (500 when the output is an image).",
        "- Chemistry engine: OpenBabel 3.1.1. Name parsing: OPSIN. 3D rendering: 3Dmol.js.",
        "",
    ]
    return Response("\n".join(out), mimetype="text/plain")


@app.get("/robots.txt")
def robots():
    base = _base_url()
    body = (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /api/v1/\n"
        f"Sitemap: {base}/sitemap.xml\n"
    )
    return Response(body, mimetype="text/plain")


@app.get("/sitemap.xml")
def sitemap():
    base = _base_url()
    entries = [
        ("", "1.0", "weekly"),
        ("/convert", "0.9", "monthly"),
        ("/properties", "0.9", "monthly"),
        ("/depict", "0.9", "monthly"),
        ("/3d", "0.9", "monthly"),
        ("/substructure", "0.8", "monthly"),
        ("/similarity", "0.8", "monthly"),
        ("/smiles-to-inchi", "0.8", "monthly"),
        ("/inchi-to-smiles", "0.8", "monthly"),
        ("/sdf-to-smiles", "0.8", "monthly"),
        ("/mol-to-smiles", "0.8", "monthly"),
        ("/smiles-to-sdf", "0.8", "monthly"),
        ("/smiles-to-png", "0.8", "monthly"),
        ("/lipinski", "0.8", "monthly"),
        ("/batch", "0.8", "monthly"),
        ("/formula", "0.9", "monthly"),
        ("/iupac-to-structure", "0.9", "monthly"),
        ("/bio/", "0.8", "weekly"),
        ("/bio/fasta-to-fastq", "0.8", "monthly"),
        ("/bio/fastq-to-fasta", "0.8", "monthly"),
        ("/bio/gc-content", "0.8", "monthly"),
        ("/bio/reverse-complement", "0.8", "monthly"),
        ("/bio/translate", "0.8", "monthly"),
        ("/codon-chart", "0.8", "monthly"),
        ("/protein-molecular-weight-calculator", "0.8", "monthly"),
        ("/dna-molecular-weight-calculator", "0.8", "monthly"),
        ("/primer-tm-calculator", "0.8", "monthly"),
        ("/guides/", "0.8", "monthly"),
        ("/guides/smiles-inchi-inchikey", "0.8", "monthly"),
        ("/guides/lipinski-rule-of-five", "0.8", "monthly"),
        ("/guides/fasta-vs-fastq", "0.8", "monthly"),
        ("/guides/smiles-to-pdbqt-autodock-vina", "0.8", "monthly"),
        ("/guides/molecular-weight-average-vs-monoisotopic", "0.8", "monthly"),
        ("/api", "0.8", "monthly"),
        ("/embed", "0.7", "monthly"),
        ("/about", "0.5", "yearly"),
        ("/privacy", "0.3", "yearly"),
    ]
    entries += [(f"/{slug}", "0.7", "monthly") for slug in PRESETS]
    # Static date: bump this when page content actually changes. A dynamic
    # "today" on every request makes lastmod meaningless to crawlers.
    lastmod = "2026-11-16"
    body = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    special_lastmod = {
        "": "2026-12-24",
        "/formula": "2026-12-04",
        "/bio/reverse-complement": "2026-12-04",
        "/pdb-to-smiles": "2026-12-04",
        "/3d": "2026-12-04",
        "/similarity": "2026-12-04",
        "/lipinski": "2026-12-24",
        "/bio/gc-content": "2026-12-04",
        "/bio/translate": "2026-12-04",
        "/properties": "2026-12-24",
        "/guides/lipinski-rule-of-five": "2026-12-24",
        "/iupac-to-structure": "2026-12-04",
        "/smiles-to-mol": "2026-12-04",
        "/mol-to-smiles": "2026-12-04",
        "/smiles-to-png": "2026-12-04",
        "/sdf-to-smiles": "2026-12-04",
        "/codon-chart": "2026-12-04",
        "/protein-molecular-weight-calculator": "2026-12-04",
        "/dna-molecular-weight-calculator": "2026-12-04",
        "/primer-tm-calculator": "2026-12-04",
        "/smiles-to-pdbqt": "2026-12-05",
        "/sdf-to-mol": "2026-12-10",
        "/inchi-to-mol": "2026-12-24",
        "/sdf-to-pdb": "2026-12-24",
        "/sdf-to-inchi": "2026-12-24",
        "/pdb-to-inchi": "2026-12-24",
        "/mol-to-sdf": "2026-12-24",
        "/inchi-to-inchikey": "2026-12-24",
        "/pdb-to-sdf": "2026-12-24",
        "/smiles-to-cml": "2026-12-24",
        "/cml-to-smiles": "2026-12-10",
        "/guides/smiles-to-pdbqt-autodock-vina": "2026-11-24",
        "/guides/molecular-weight-average-vs-monoisotopic": "2026-11-24",
        "/depict": "2026-12-04",
        "/substructure": "2026-12-04",
        "/convert": "2026-12-24",
        "/batch": "2026-12-04",
        "/bio/fasta-to-fastq": "2026-12-05",
        "/bio/fastq-to-fasta": "2026-12-24",
        "/mol-to-inchi": "2026-12-24",
        "/inchi-to-smiles": "2026-12-10",
        "/smiles-to-sdf": "2026-11-24",
        "/smiles-to-inchi": "2026-12-10",
        "/mol2-to-sdf": "2026-12-24",
        "/smiles-to-inchikey": "2026-12-10",
        "/smiles-to-mol2": "2026-12-04",
        "/smiles-to-xyz": "2026-12-05",
        "/xyz-to-sdf": "2026-12-05",
        "/about": "2026-11-26",
        "/privacy": "2026-11-24",
        "/bio/": "2026-12-24",
        "/guides/": "2026-12-24",
        "/embed": "2026-12-24",
        "/mol2-to-smiles": "2026-12-24",
        "/xyz-to-smiles": "2026-12-24",
    }
    for path, prio, freq in entries:
        # Per-page date for content that changed after the initial launch.
        lm = special_lastmod.get(path, lastmod)
        body += (f"  <url><loc>{base}{path}</loc><lastmod>{lm}</lastmod>"
                 f"<priority>{prio}</priority><changefreq>{freq}</changefreq></url>\n")
    body += "</urlset>\n"
    return Response(body, mimetype="application/xml")


@app.get("/health")
def health():
    return jsonify({"ok": True, "formats": len(supported_formats())})


@app.get("/favicon.ico")
def favicon_ico():
    return redirect("/favicon.svg", code=301)


@app.get("/.well-known/security.txt")
def security_txt():
    body = (
        "Contact: https://seqandchem.com/api\n"
        "Preferred-Languages: en\n"
        "Canonical: https://seqandchem.com/.well-known/security.txt\n"
        "Expires: 2027-11-16T00:00:00.000Z\n"
    )
    return Response(body, mimetype="text/plain")


def _error_page(status, title, description, template):
    return render_template(
        template, canonical=_base_url(), home_url=_base_url(),
        page="error", nav="", page_name="", credit=DEFAULT_CREDIT,
        title=title, description=description, robots="noindex,nofollow",
        no_analytics=True,
    ), status


@app.errorhandler(404)
def handle_404(exc):
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "error": "Not found"}), 404
    return _error_page(
        404, "Page not found — SeqChem",
        "The page you requested does not exist. Browse the tools or search from the home page.",
        "404.html",
    )


@app.errorhandler(500)
def handle_500(exc):
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "error": "Internal server error"}), 500
    return _error_page(
        500, "Something went wrong — SeqChem",
        "The server hit an unexpected error. Please try again, or send a note through feedback.",
        "500.html",
    )


@app.post("/api/feedback")
def api_feedback():
    data = request.get_json(silent=True) or {}
    # Hidden honeypot field: bots fill it, humans never see it.
    if str(data.get("website") or "").strip():
        return jsonify({"ok": True})

    message = str(data.get("message") or "").strip()
    if not message:
        return err("Please enter a message")
    if len(message) > 2000:
        return err("Please keep feedback under 2000 characters", 400)

    page = str(data.get("page") or "")[:300]
    category = str(data.get("category") or "other").strip().lower()
    if category not in {"idea", "bug", "other"}:
        category = "other"

    now = time.monotonic()
    with _FEEDBACK_LOCK:
        bucket = _FEEDBACK_HITS[_client_key()]
        while bucket and bucket[0] < now - 3600:
            bucket.popleft()
        if len(bucket) >= FEEDBACK_PER_HOUR:
            return err("Too many feedback messages", 429, "Please try again later.")
        bucket.append(now)
        if len(_FEEDBACK_HITS) > 5000:
            for key in [k for k, v in _FEEDBACK_HITS.items() if not v]:
                del _FEEDBACK_HITS[key]

    try:
        conn = sqlite3.connect(FEEDBACK_DB, timeout=10)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS feedback ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
                "category TEXT NOT NULL DEFAULT 'other', "
                "page TEXT NOT NULL DEFAULT '', "
                "message TEXT NOT NULL)"
            )
            conn.execute(
                "INSERT INTO feedback (category, page, message) VALUES (?, ?, ?)",
                (category, page, message),
            )
            conn.commit()
        finally:
            conn.close()
        # Feedback is user content; keep the SQLite files private.
        for suffix in ("", "-wal", "-shm"):
            try:
                os.chmod(FEEDBACK_DB + suffix, 0o600)
            except OSError:
                pass
    except sqlite3.Error:
        app.logger.exception("feedback insert failed")
        return err("Could not save feedback", 503)

    return jsonify({"ok": True})


@app.get("/api/formats")
def api_formats():
    formats = supported_formats()
    common = [
        "smi", "can", "inchi", "inchikey", "mol", "sdf", "mol2", "pdb",
        "xyz", "cml", "sdf", "json", "smi", "txt", "svg", "png",
    ]
    direction = (request.args.get("dir") or "both").strip().lower()
    if direction not in {"read", "write", "both"}:
        direction = "both"
    if direction in {"read", "write"}:
        formats = {
            k: v for k, v in formats.items()
            if v["read" if direction == "read" else "write"]
        }
    items = [
        {"id": k, "desc": v["desc"], "read": v["read"], "write": v["write"]}
        for k, v in sorted(formats.items())
    ]
    order = {k: i for i, k in enumerate(dict.fromkeys(common))}
    items.sort(key=lambda x: (order.get(x["id"], 999), x["id"]))
    return jsonify({"ok": True, "dir": direction, "items": items})


@app.get("/api/example")
def api_example():
    """Generate an example molecule (aspirin) in the requested format"""
    fmt = request.args.get("format", "smi")
    if not valid_format(fmt):
        return err("Unsupported format")
    if fmt in MIME_BY_FORMAT and not MIME_BY_FORMAT[fmt].startswith("text/"):
        fmt = "smi"

    args = ["-ismi", f"-o{fmt}"]
    if fmt in THREE_D_FORMATS:
        args.append("--gen3d")

    rc, out, _ = run_obabel(args, EXAMPLE_SMILES.encode("utf-8"), timeout=90)
    if rc != 0 or not out:
        return err("Failed to generate example")
    try:
        return jsonify({"ok": True, "format": fmt, "data": out.decode("utf-8")})
    except UnicodeDecodeError:
        return err("This format has no text example")


@app.post("/api/convert")
def api_convert():
    try:
        data, text = payload()
    except ValueError as exc:
        return err(str(exc))

    frm = (data.get("from") or "").strip() or "smi"
    to = (data.get("to") or "").strip() or "mol"
    opts = [o for o in (data.get("opts") or []) if isinstance(o, str)][:10]

    if not valid_format(frm) or not valid_format(to):
        return err("Unsupported format")
    if not text.strip():
        return err("Please enter molecule data")

    allowed_opts = {
        "--gen3d", "--canonical", "-h", "--addhydrogens", "--deletehydrogens",
        "--unique", "--separate", "--errorlevel", "--title",
    }
    safe_opts = [o for o in opts if o.split("=")[0] in allowed_opts]

    # Auto-add --gen3d for 3D formats, otherwise output would be flat
    if to in THREE_D_FORMATS and "--gen3d" not in safe_opts:
        safe_opts.append("--gen3d")

    rc, out, errtext = run_obabel(
        [f"-i{frm}", f"-o{to}"] + safe_opts,
        text.encode("utf-8"),
        timeout=180 if to in THREE_D_FORMATS else TIMEOUT,
    )
    if rc != 0 or not out:
        return _obabel_error(frm, errtext)

    # Build an SDF preview for 3D formats (3Dmol cannot render stl/obj meshes)
    preview_sdf = None
    if to in THREE_D_FORMATS:
        preview_args = [f"-i{frm}", "-osdf"]
        if frm in TWO_D_SOURCES:
            preview_args.append("--gen3d")
        rc2, out2, _ = run_obabel(preview_args, text.encode("utf-8"), timeout=180)
        if rc2 == 0 and out2:
            preview_sdf = out2.decode("utf-8", "replace")

    mime = MIME_BY_FORMAT.get(to, "application/octet-stream")
    try:
        decoded = out.decode("utf-8")
        binary = False
    except UnicodeDecodeError:
        decoded = None
        binary = True

    if binary:
        b64 = base64.b64encode(out).decode("ascii")
        return jsonify({
            "ok": True,
            "binary": True,
            "mime": mime,
            "data_url": f"data:{mime};base64,{b64}",
            "size": len(out),
            "preview_sdf": preview_sdf,
            "log": errtext.strip()[:2000],
        })

    return jsonify({
        "ok": True,
        "binary": False,
        "result": decoded,
        "mime": mime,
        "is_image": mime.startswith("image/"),
        "preview_sdf": preview_sdf,
        "log": errtext.strip()[:2000],
    })


DESCRIPTORS = [
    ("formula", "Formula"),
    ("MW", "Molecular weight"),
    ("logP", "logP"),
    ("TPSA", "TPSA"),
    ("HBD", "H-bond donors"),
    ("HBA1", "H-bond acceptors"),
    ("rotors", "Rotatable bonds"),
    ("atoms", "Atoms"),  # OpenBabel heavy-atom count; implicit hydrogens excluded
    ("bonds", "Bonds"),
    ("MR", "Molar refractivity"),
    ("cansmi", "Canonical SMILES"),
    ("InChI", "InChI"),
    ("InChIKey", "InChIKey"),
]


@app.post("/api/properties")
def api_properties():
    try:
        data, text = payload()
    except ValueError as exc:
        return err(str(exc))

    frm = (data.get("from") or "").strip() or "smi"
    if not valid_format(frm):
        return err("Unsupported input format")
    if not text.strip():
        return err("Please enter molecule data")

    names = " ".join(k for k, _ in DESCRIPTORS)
    rc, out, errtext = run_obabel(
        [f"-i{frm}", "-osmi", "--append", names], text.encode("utf-8")
    )
    if rc != 0 or not out:
        return err("Calculation failed", 422, errtext.strip()[:2000] or "No output")

    lines = [l for l in out.decode("utf-8", "replace").splitlines() if l.strip()]
    rows = []
    for line in lines:
        parts = line.split("\t")
        if not parts:
            continue
        smiles = parts[0]
        values = parts[1].split(" ") if len(parts) > 1 else []
        row = {"smiles": smiles, "props": {}}
        for i, (key, _label) in enumerate(DESCRIPTORS):
            row["props"][key] = values[i] if i < len(values) else ""
        rows.append(row)

    return jsonify({
        "ok": True,
        "rows": rows,
        "labels": {k: label for k, label in DESCRIPTORS},
        "log": errtext.strip()[:1000],
    })


@app.post("/api/depict")
def api_depict():
    try:
        data, text = payload()
    except ValueError as exc:
        return err(str(exc))

    frm = (data.get("from") or "").strip() or "smi"
    if not valid_format(frm) or not text.strip():
        return err("Please enter valid molecule data")

    rc, out, errtext = run_obabel([f"-i{frm}", "-osvg", "-xC"], text.encode("utf-8"))
    if rc != 0 or not out:
        return err("Failed to generate structure", 422, errtext.strip()[:2000] or "No output")

    svg = out.decode("utf-8", "replace")
    return jsonify({"ok": True, "svg": svg})


@app.post("/api/gen3d")
def api_gen3d():
    try:
        data, text = payload()
    except ValueError as exc:
        return err(str(exc))

    frm = (data.get("from") or "").strip() or "smi"
    if not valid_format(frm) or not text.strip():
        return err("Please enter valid molecule data")

    wait_start = time.monotonic()
    slot = _heavy_acquire(HEAVY_WAIT_SECONDS)
    waited = time.monotonic() - wait_start
    if slot is None:
        return heavy_busy()
    if waited >= 1:
        app.logger.info("gen3d queued %.1fs from %s", waited, request.remote_addr)
    try:
        rc, out, errtext = run_obabel(
            [f"-i{frm}", "-osdf", "--gen3d"], text.encode("utf-8"), timeout=120
        )
    finally:
        _heavy_release(slot)
    if rc != 0 or not out:
        return err("3D generation failed", 422, errtext.strip()[:2000] or "No output")

    return jsonify({"ok": True, "result": out.decode("utf-8", "replace")})


@app.post("/api/substructure")
def api_substructure():
    try:
        data, text = payload()
    except ValueError as exc:
        return err(str(exc))

    frm = (data.get("from") or "").strip() or "smi"
    smarts = (data.get("smarts") or "").strip()
    if not valid_format(frm):
        return err("Unsupported input format")
    if not text.strip():
        return err("Please enter molecule data")
    if not smarts:
        return err("Please enter a SMARTS pattern")
    if len(smarts) > 500:
        return err("SMARTS pattern too long")

    _rc, out, errtext = run_obabel(
        [f"-i{frm}", "-osmi", "-s", smarts], text.encode("utf-8")
    )
    if _smarts_is_invalid(errtext):
        return err("Invalid SMARTS pattern", 422, errtext.strip()[:1000])
    matched = [l.strip() for l in out.decode("utf-8", "replace").splitlines() if l.strip()]

    return jsonify({
        "ok": True,
        "count": len(matched),
        "matches": matched[:500],
        "log": errtext.strip()[:1000],
    })


@app.post("/api/fingerprint")
def api_fingerprint():
    try:
        data, text = payload()
    except ValueError as exc:
        return err(str(exc))

    frm = (data.get("from") or "").strip() or "smi"
    fp = data.get("fp", "FP2")
    if fp not in {"FP2", "FP3", "FP4", "MACCS", "ECFP2", "ECFP4", "ECFP6"}:
        return err("Unsupported fingerprint type")
    if not valid_format(frm) or not text.strip():
        return err("Please enter valid molecule data")

    rc, out, errtext = run_obabel(
        [f"-i{frm}", "-ofpt", "-xf", fp], text.encode("utf-8")
    )
    if rc != 0 or not out:
        return err("指纹Calculation failed", 422, errtext.strip()[:2000] or "No output")

    raw = out.decode("utf-8", "replace")
    bits = len(re.findall(r"[0-9a-fA-F]{8}", raw))
    return jsonify({"ok": True, "result": raw, "words": bits})


@app.post("/api/similarity")
def api_similarity():
    try:
        data, _ = payload()
    except ValueError as exc:
        return err(str(exc))

    a = (data.get("a") or "").strip()
    b = (data.get("b") or "").strip()
    frm = (data.get("from") or "").strip() or "smi"
    fp = data.get("fp", "FP2")
    if not a or not b:
        return err("Both molecules are required")
    if fp not in {"FP2", "FP3", "FP4", "MACCS"}:
        return err("Unsupported fingerprint type")

    def bits_of(smiles):
        rc, out, _ = run_obabel(
            [f"-i{frm}", "-ofpt", "-xf", fp], smiles.encode("utf-8")
        )
        if rc != 0 or not out:
            return None
        words = re.findall(r"[0-9a-fA-F]{8}", out.decode("utf-8", "replace"))
        value = 0
        for i, w in enumerate(words):
            value |= int(w, 16) << (32 * i)
        return value

    x, y = bits_of(a), bits_of(b)
    if x is None or y is None:
        return err("Could not parse one of the molecules")

    inter = bin(x & y).count("1")
    union = bin(x | y).count("1")
    tanimoto = inter / union if union else 0.0

    return jsonify({
        "ok": True,
        "tanimoto": round(tanimoto, 4),
        "bits_a": bin(x).count("1"),
        "bits_b": bin(y).count("1"),
        "common": inter,
        "union": union,
    })


# ────────────────────────────────────────────── IUPAC 名称解析（OPSIN + PubChem）
_IUPAC_CACHE = {}
_IUPAC_CACHE_LOCK = threading.Lock()
_IUPAC_CACHE_TTL = 24 * 3600
_IUPAC_CACHE_MAX = 512


def _opsin_lookup(name):
    url = "https://opsin.ch.cam.ac.uk/opsin/" + urllib.parse.quote(name) + ".json"
    req = urllib.request.Request(url, headers={"User-Agent": "SeqChem/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.load(resp)
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            return None, "OPSIN lookup failed"
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)[:200]

    if payload.get("status") != "SUCCESS":
        return None, payload.get("message", "OPSIN could not interpret the name")
    smiles = payload.get("smiles") or ""
    if not smiles:
        return None, "OPSIN returned no structure"
    return {
        "ok": True,
        "resolved": True,
        "source": "opsin",
        "smiles": smiles,
        "inchi": payload.get("stdinchi") or payload.get("inchi") or "",
        "inchikey": payload.get("stdinchikey") or "",
    }, ""


def _pubchem_lookup(name):
    props = "SMILES,ConnectivitySMILES,InChI,InChIKey,MolecularFormula,MolecularWeight"
    url = ("https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/"
           + urllib.parse.quote(name, safe="") + "/property/" + props + "/JSON")
    req = urllib.request.Request(
        url, headers={"User-Agent": "SeqChem/1.0 (+https://seqandchem.com)"}
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.load(resp)
    except Exception:  # noqa: BLE001
        return None
    table = payload.get("PropertyTable") or {}
    rows = table.get("Properties") or []
    if not rows:
        return None
    row = rows[0]
    smiles = (row.get("SMILES") or row.get("ConnectivitySMILES")
              or row.get("IsomericSMILES") or row.get("CanonicalSMILES") or "")
    if not smiles:
        return None
    return {
        "ok": True,
        "resolved": True,
        "source": "pubchem",
        "smiles": smiles,
        "inchi": row.get("InChI") or "",
        "inchikey": row.get("InChIKey") or "",
        "formula": row.get("MolecularFormula") or "",
        "mw": row.get("MolecularWeight") or None,
        "cid": row.get("CID") or None,
    }


def _resolve_iupac(name):
    opsin, opsin_error = _opsin_lookup(name)
    if opsin:
        return opsin
    pubchem = _pubchem_lookup(name)
    if pubchem:
        return pubchem
    return {
        "ok": True,
        "resolved": False,
        "source": "none",
        "message": opsin_error or "Name could not be resolved by OPSIN or PubChem",
    }


def _cached_iupac_lookup(name):
    key = name.strip().casefold()
    now = time.monotonic()
    with _IUPAC_CACHE_LOCK:
        hit = _IUPAC_CACHE.get(key)
        if hit and now - hit[0] < _IUPAC_CACHE_TTL:
            return hit[1]
    result = _resolve_iupac(name)
    if result.get("resolved"):
        with _IUPAC_CACHE_LOCK:
            if len(_IUPAC_CACHE) >= _IUPAC_CACHE_MAX:
                _IUPAC_CACHE.pop(next(iter(_IUPAC_CACHE)))
            _IUPAC_CACHE[key] = (now, result)
    return result


@app.post("/api/iupac")
def api_iupac():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return err("Please enter an IUPAC name")
    if len(name) > 300:
        return err("Name too long")
    try:
        return jsonify(_cached_iupac_lookup(name))
    except Exception as exc:  # noqa: BLE001
        return err("Name lookup failed", 502, str(exc)[:300])


# ────────────────────────────────────────────── 批量转换
def split_records(text: str, frm: str):
    """把多分子输入拆成单条记录，用于逐条生成图片"""
    text = text.strip()
    if frm in {"sdf", "sd"}:
        parts = [p.strip() for p in re.split(r"\$\$\$\$", text) if p.strip()]
        return [p + "\n$$$$\n" for p in parts]
    if frm in {"smi", "can", "smiles", "inchi", "inchikey", "txt"}:
        return [line.strip() for line in text.splitlines() if line.strip()]
    return [text]


def _batch_preview_sdf(frm, to, text, safe, limit=6):
    """Build a small SDF preview for 3D-capable batch output."""
    if to not in PREVIEW_3D_FORMATS:
        return None
    records = split_records(text, frm)
    if not records:
        return None
    if frm in {"sdf", "sd"}:
        subset = "".join(records[:limit])
    elif frm in {"smi", "can", "smiles", "inchi", "inchikey", "txt"}:
        subset = "\n".join(records[:limit])
    else:
        # Compressed/multi-record 3D inputs are not cheap to slice here.
        return None
    args = [f"-i{frm}", "-osdf"] + safe
    if "--gen3d" not in safe and frm in TWO_D_SOURCES:
        args.append("--gen3d")
    rc, out, _ = run_obabel(args, subset.encode("utf-8"), timeout=60)
    if rc != 0 or not out:
        return None
    return out.decode("utf-8", "replace")


@app.post("/api/batch")
def api_batch():
    try:
        data, text = payload(MAX_BATCH_INPUT)
    except ValueError as exc:
        return err(str(exc))

    frm = (data.get("from") or "").strip() or "sdf"
    to = (data.get("to") or "").strip() or "smi"
    if not valid_format(frm) or not valid_format(to):
        return err("Unsupported format")
    if not text.strip():
        return err("Please enter molecule data")

    opts = [o for o in (data.get("opts") or []) if isinstance(o, str)][:10]
    allowed = {"--canonical", "--unique", "--deletehydrogens", "--addhydrogens", "--gen3d"}
    safe = [o for o in opts if o.split("=")[0] in allowed]

    # 2D inputs need coordinates before a 3D format makes sense; match /api/convert.
    if to in THREE_D_FORMATS and frm in TWO_D_SOURCES and "--gen3d" not in safe:
        safe.append("--gen3d")

    # 明确的批量上限：先数记录数再跑 OpenBabel，避免大文件跑到一半才失败
    count = len(split_records(text, frm))
    is_image = to in MIME_BY_FORMAT
    limit = MAX_BATCH_IMAGES if is_image else MAX_BATCH_RECORDS
    if count > limit:
        what = "image output" if is_image else "records"
        hint = ("Each image is rendered in a separate pass — convert in smaller batches, "
                "or output SDF/SMILES instead.") if is_image else \
               "Split the file into several smaller batches and run them separately."
        return err(f"Batch limit exceeded: {count} records, maximum {limit} per run "
                   f"({what})", 400, hint)
    if "--gen3d" in safe and count > MAX_BATCH_3D:
        return err(f"3D generation limit exceeded: {count} records, maximum {MAX_BATCH_3D} per run",
                   400, f"Split the input into smaller batches of {MAX_BATCH_3D} or fewer. "
                        "3D generation is much slower than plain format conversion.")

    wait_start = time.monotonic()
    slot = _heavy_acquire(HEAVY_WAIT_SECONDS)
    waited = time.monotonic() - wait_start
    if slot is None:
        return heavy_busy("Server is busy converting another large file")
    if waited >= 1:
        app.logger.info("batch queued %.1fs from %s", waited, request.remote_addr)
    try:
        # Multi-image output is rendered per record by _batch_response. Running
        # the whole file through OpenBabel first would be discarded, so skip it.
        if is_image and count > 1:
            return _batch_response(frm, to, text, b"", "", safe)
        rc, out, errtext = run_obabel(
            [f"-i{frm}", f"-o{to}"] + safe, text.encode("utf-8"), timeout=BATCH_TIMEOUT
        )
        if rc != 0 or not out:
            return _obabel_error(frm, errtext)
        return _batch_response(frm, to, text, out, errtext, safe)
    finally:
        _heavy_release(slot)


def _batch_response(frm, to, text, out, errtext, safe):

    m = re.search(r"(\d+)\s+molecules? converted", errtext)
    converted = int(m.group(1)) if m else 0

    # 图片格式：批量导出会得到多个二进制文件拼接，无法直接展示
    mime = MIME_BY_FORMAT.get(to)
    if mime:
        all_records = split_records(text, frm)
        if len(all_records) <= 1:
            b64 = base64.b64encode(out).decode("ascii")
            return jsonify({
                "ok": True, "binary": True, "mime": mime,
                "data_url": f"data:{mime};base64,{b64}",
                "converted": converted, "log": errtext.strip()[:2000],
            })

        # 多条记录：逐条转换后打包成 ZIP
        records = all_records
        images, failed = [], 0
        deadline = time.monotonic() + BATCH_TIMEOUT
        for index, rec in enumerate(records):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                failed += len(records) - index
                break
            rc1, out1, _ = run_obabel(
                [f"-i{frm}", f"-o{to}"] + safe, rec.encode("utf-8"),
                timeout=max(1, min(60, remaining)),
            )
            if rc1 == 0 and out1:
                images.append(out1)
            else:
                failed += 1

        if not images:
            return err(f"Could not convert any molecule to {to}", 422)

        ext = to
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for i, img in enumerate(images, 1):
                zf.writestr(f"molecule-{i:03d}.{ext}", img)
        zip_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        previews = []
        if mime.startswith("image/"):
            previews = [
                f"data:{mime};base64,{base64.b64encode(img).decode('ascii')}"
                for img in images[:6]
            ]

        return jsonify({
            "ok": True,
            "binary": True,
            "mime": "application/zip",
            "zip_url": f"data:application/zip;base64,{zip_b64}",
            "previews": previews,
            "rendered": len(images),
            "failed": failed,
            "converted": len(images),
            "log": errtext.strip()[:2000],
        })

    preview_sdf = _batch_preview_sdf(frm, to, text, safe)
    return jsonify({
        "ok": True,
        "binary": False,
        "result": out.decode("utf-8", "replace"),
        "converted": converted,
        "preview_sdf": preview_sdf,
        "log": errtext.strip()[:2000],
    })


# ────────────────────────────────────────────── 分子式
@app.post("/api/formula")
def api_formula():
    data = request.get_json(silent=True) or {}
    mode = data.get("mode", "formula")

    if mode == "structure":
        text = (data.get("data") or "").strip()
        frm = (data.get("from") or "").strip() or "smi"
        if not text:
            return err("Please enter molecule data")
        if not valid_format(frm):
            return err("Unsupported format")
        rc, out, e = run_obabel([f"-i{frm}", "-osmi", "--append", "formula MW"], text.encode())
        if rc != 0 or not out:
            return err("Calculation failed", 422, e.strip()[:1000] or "No output")
        rows = []
        for line in out.decode("utf-8", "replace").splitlines():
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            vals = parts[1].split(" ")
            rows.append({
                "smiles": parts[0],
                "formula": vals[0] if len(vals) > 0 else "",
                "mw": round(float(vals[1]), 3) if len(vals) > 1 and vals[1] else None,
            })
        if not rows:
            return err("Could not parse the input")
        return jsonify({"ok": True, "rows": rows})

    formula = (data.get("formula") or "").strip()
    if not formula:
        return err("Please enter a molecular formula")
    try:
        counts = parse_formula(formula)
    except FormulaError as exc:
        return err(str(exc))

    return jsonify({
        "ok": True,
        "formula": hill_notation(counts),
        "mw": round(molecular_weight(counts), 3),
        "composition": composition(counts),
        "atoms": sum(counts.values()),
    })


# ────────────────────────────────────────────── FASTA / FASTQ
@app.post("/api/bio")
def api_bio():
    data = request.get_json(silent=True) or {}
    op = data.get("op", "")
    text = (data.get("data") or "").strip()
    if not text:
        return err("Please enter sequence data")

    try:
        if op == "fasta2fastq":
            records = parse_fasta(text)
            if not records:
                return err("No FASTA records found")
            return jsonify({"ok": True, "result": fasta_to_fastq(text), "count": len(records)})

        if op == "fastq2fasta":
            records = parse_fastq(text)
            if not records:
                return err("No FASTQ records found")
            return jsonify({"ok": True, "result": fastq_to_fasta(text), "count": len(records)})

        if op == "revcomp":
            return jsonify({"ok": True, "result": reverse_complement(text)})

        if op == "translate":
            frame = int(data.get("frame", 0))
            return jsonify({"ok": True, "result": translate(text, frame)})

        if op == "stats":
            rows = sequence_stats(text)
            if not rows:
                return err("No sequence found")
            return jsonify({"ok": True, "rows": rows})

        if op == "protein_mw":
            rows = protein_molecular_weight(text)
            lines = []
            for r in rows:
                lines.append(f'>{r["header"]}')
                lines.append(f'Length: {r["length"]} aa ({r["residues"]} residues)')
                lines.append(f'Average molecular weight: {r["mw"]} Da ({r["kda"]} kDa)')
                lines.append(f'Monoisotopic mass: {r["mono"]} Da')
                if r["unknown"]:
                    lines.append(f'Unknown residues ignored: {r["unknown"]} ({r["unknown_codes"]})')
                lines.append("")
            return jsonify({"ok": True, "result": "\n".join(lines).rstrip(), "rows": rows})

        if op == "dna_mw":
            rows = dna_molecular_weight(text)
            lines = []
            for r in rows:
                counts = " ".join(f"{k}={v}" for k, v in r["counts"].items())
                lines.append(f'>{r["header"]}')
                lines.append(f'{r["type"]} · {r["length"]} nt · GC {r["gc_pct"]}%')
                lines.append(f'Composition: {counts}')
                lines.append(f'ss{r["type"]} MW: {r["ss_mw"]} Da ({r["ss_kda"]} kDa)')
                lines.append(f'ds{r["type"]} MW: {r["ds_mw"]} Da ({r["ds_kda"]} kDa)')
                if r["unknown"]:
                    lines.append(f'Unknown bases ignored: {r["unknown"]}')
                lines.append("")
            return jsonify({"ok": True, "result": "\n".join(lines).rstrip(), "rows": rows})

        if op == "primer_tm":
            try:
                na_mm = float(data.get("na_mm", 50) or 50)
            except (TypeError, ValueError):
                na_mm = 50.0
            rows = primer_tm(text, na_mm)
            lines = []
            for r in rows:
                lines.append(f'>{r["header"]}')
                lines.append(f'Length: {r["length"]} nt · GC {r["gc_pct"]}%')
                lines.append(f'Wallace Tm: {r["wallace"]:.1f} °C (short-primer estimate)')
                if r["tm_salt"] is None:
                    lines.append('Salt-adjusted Tm: not calculated (sequence shorter than 14 nt)')
                else:
                    lines.append(f'Salt-adjusted Tm ({r["na_mm"]:g} mM Na+): {r["tm_salt"]:.1f} °C')
                lines.append(f'3′ end (last 5 nt: {r["last5"]}): {r["gc3"]}/5 GC')
                if r["warnings"]:
                    lines.append('Notes: ' + " ".join(r["warnings"]))
                lines.append("")
            return jsonify({"ok": True, "result": "\n".join(lines).rstrip(), "rows": rows})

        return err("Unknown operation")
    except SequenceError as exc:
        return err(str(exc), 400, exc.detail)
    except Exception as exc:  # noqa: BLE001
        return err("Processing failed", 422, str(exc)[:1000])


# ────────────────────────────────────────────── 公开 API 文档与版本化别名
@app.get("/api")
def page_api_docs():
    return _render("api")


@app.get("/api-docs")
@app.get("/api-docs/")
def page_api_docs_legacy():
    return _slashless_redirect("/api")


@app.get("/IUPAC-name-to-structure-online-text-to-image_converter-input_string_with_IUPAC_names.html")
def page_legacy_iupac_html():
    target = "/iupac-to-structure"
    if request.query_string:
        target += "?" + request.query_string.decode()
    return redirect(target, code=301)


_V1_ENDPOINTS = [
    ("formats", "get", api_formats),
    ("example", "get", api_example),
    ("convert", "post", api_convert),
    ("properties", "post", api_properties),
    ("depict", "post", api_depict),
    ("gen3d", "post", api_gen3d),
    ("substructure", "post", api_substructure),
    ("fingerprint", "post", api_fingerprint),
    ("similarity", "post", api_similarity),
    ("iupac", "post", api_iupac),
    ("batch", "post", api_batch),
    ("formula", "post", api_formula),
    ("bio", "post", api_bio),
]
for _name, _method, _fn in _V1_ENDPOINTS:
    app.add_url_rule(f"/api/v1/{_name}", endpoint=f"v1_{_name}",
                     view_func=_fn, methods=[_method.upper()])


# Crawlers discover POST-only /api/v1/* URLs from the OpenAPI spec and docs
# examples, then probe them with GET. Those GETs used to fall through to the
# static-file catch-all and return 404. Send GET/HEAD to the matching docs
# section instead; never run a conversion or calculation on GET.
_V1_GET_DOCS = {
    name: f"/api#ep-{name}"
    for name, method, _fn in _V1_ENDPOINTS
    if method == "post"
}
_V1_GET_DOCS.update({
    "iupac-to-structure": "/api#ep-iupac",
    "lipinski": "/api",
})


def _v1_get_docs_redirect(rest):
    target = _V1_GET_DOCS.get(rest)
    if target is None and rest.startswith("iupac/"):
        target = "/api#ep-iupac"
    if target is None:
        abort(404)
    return redirect(target, code=301)


@app.route("/api/v1/<path:rest>", methods=["GET", "HEAD"])
def v1_get_docs(rest):
    return _v1_get_docs_redirect(rest)


def _openapi_spec():
    base = _base_url()

    def body(props, required=None):
        return {
            "required": True,
            "content": {"application/json": {"schema": {
                "type": "object", "properties": props,
                "required": (required if required is not None
                             else [k for k in props if k in ("data", "name", "formula")]),
            }}},
        }

    def ok(desc):
        return {"200": {"description": desc,
                        "content": {"application/json": {"schema": {"type": "object"}}}}}

    def error_response(desc):
        return {"description": desc, "content": {"application/json": {
            "schema": {"$ref": "#/components/schemas/Error"}}}}

    def op(op_id, summary, description="", request_body=None, params=None, tags=None):
        o = {"operationId": op_id, "summary": summary, "description": description,
             "tags": tags or ["chemistry"], "responses": {
                 **ok("Success"),
                 "400": error_response("Invalid input"),
                 "422": error_response("Conversion failed"),
                 "429": error_response("Rate limit exceeded")}}
        if request_body:
            o["requestBody"] = request_body
        if params:
            o["parameters"] = params
        return o

    q = lambda name, desc, schema=None: {  # noqa: E731
        "name": name, "in": "query", "required": False,
        "description": desc, "schema": schema or {"type": "string"}}

    data_prop = {"type": "string", "description": "Molecule or sequence data"}
    from_prop = {"type": "string", "default": "smi",
                 "description": "Input format id, see GET /api/v1/formats"}
    to_prop = {"type": "string", "default": "mol", "description": "Output format id"}
    opts_prop = {"type": "array", "items": {"type": "string"},
                 "description": "OpenBabel options, e.g. [\"--gen3d\", \"--canonical\"]"}

    paths = {
        "/api/v1/formats": {"get": op(
            "listFormats", "List supported formats",
            "Returns every format OpenBabel can read and/or write. Use dir=read or dir=write "
            "to filter.", tags=["meta"],
            params=[q("dir", "Filter by direction: read, write, or both",
                      {"type": "string", "enum": ["read", "write", "both"], "default": "both"})])},
        "/api/v1/example": {"get": op(
            "example", "Get an example molecule",
            "Returns aspirin in the requested format, useful for testing.",
            tags=["meta"], params=[q("format", "Format id, default smi")])},
        "/api/v1/convert": {"post": op(
            "convert", "Convert between chemical formats",
            "Converts one or more records between any two OpenBabel formats. "
            "Binary outputs (PNG, PDF, STL) are returned base64-encoded.",
            request_body=body({"data": data_prop, "from": from_prop,
                               "to": to_prop, "opts": opts_prop}, ["data"]))},
        "/api/v1/properties": {"post": op(
            "properties", "Compute molecular descriptors",
            "Returns formula, MW, logP, TPSA, HBD, HBA, rotatable bonds, canonical SMILES, "
            "InChI and InChIKey for every record. atoms is the heavy-atom count and bonds "
            "counts bonds between those atoms; implicit hydrogens are excluded.",
            request_body=body({"data": data_prop, "from": from_prop}, ["data"]))},
        "/api/v1/depict": {"post": op(
            "depict", "Render a 2D structure as SVG",
            request_body=body({"data": data_prop, "from": from_prop}, ["data"]))},
        "/api/v1/gen3d": {"post": op(
            "gen3d", "Generate a 3D conformer",
            "Heavy endpoint — serialised across the server. Returns an SDF block.",
            request_body=body({"data": data_prop, "from": from_prop}, ["data"]))},
        "/api/v1/substructure": {"post": op(
            "substructure", "SMARTS substructure filter",
            "A valid pattern with no hits returns count 0 and matches []. A pattern "
            "OpenBabel cannot parse is HTTP 422 with ok false, not an empty match list.",
            request_body=body({"data": data_prop, "from": from_prop,
                               "smarts": {"type": "string"}}, ["data", "smarts"]))},
        "/api/v1/fingerprint": {"post": op(
            "fingerprint", "Compute a molecular fingerprint",
            request_body=body({"data": data_prop, "from": from_prop,
                               "fp": {"type": "string", "default": "FP2",
                                      "enum": ["FP2", "FP3", "FP4", "MACCS",
                                               "ECFP2", "ECFP4", "ECFP6"]}}, ["data"]))},
        "/api/v1/similarity": {"post": op(
            "similarity", "Tanimoto similarity between two molecules",
            request_body=body({"a": {"type": "string"}, "b": {"type": "string"},
                               "from": from_prop,
                               "fp": {"type": "string", "default": "FP2",
                                      "enum": ["FP2", "FP3", "FP4", "MACCS"]}},
                              ["a", "b"]))},
        "/api/v1/iupac": {"post": op(
            "iupac", "Resolve an IUPAC name to a structure",
            "Parses the name with OPSIN (Cambridge) and falls back to PubChem for trivial or "
            "common names. Returns SMILES, InChI and InChIKey when resolved.",
            tags=["chemistry", "naming"],
            request_body=body({"name": {"type": "string"}}, ["name"]))},
        "/api/v1/batch": {"post": op(
            "batch", "Bulk conversion",
            "Converts a whole file. Limits: 64 MB input, 5000 records (500 for image output, "
            "200 when 3D coordinates are generated); the server-side run timeout is about 14 minutes.",
            request_body=body({"data": data_prop, "from": from_prop,
                               "to": to_prop, "opts": opts_prop}, ["data"]))},
        "/api/v1/formula": {"post": op(
            "formula", "Molecular formula and weight",
            "mode=formula parses a formula string and returns top-level formula, mw, "
            "composition (a list of element rows) and atoms, counting every atom including "
            "hydrogen. mode=structure returns rows of smiles, formula and mw from OpenBabel, "
            "not those top-level fields.",
            request_body=body({"mode": {"type": "string", "enum": ["formula", "structure"],
                                        "default": "formula"},
                               "formula": {"type": "string"},
                               "data": data_prop, "from": from_prop}, []))},
        "/api/v1/bio": {"post": op(
            "bio", "FASTA / FASTQ operations",
            "op is one of fasta2fastq, fastq2fasta, revcomp, translate, stats, "
            "protein_mw, dna_mw, primer_tm. fastq2fasta accepts standard four-line FASTQ "
            "and returns 400 when a record is truncated or its quality length or Phred "
            "characters are invalid. revcomp accepts DNA, RNA (U) and IUPAC ambiguity "
            "codes and returns 400 for any other character. translate frame is 0, 1 or 2 "
            "(three forward frames only).",
            tags=["bioinformatics"],
            request_body=body({"op": {"type": "string",
                                      "enum": ["fasta2fastq", "fastq2fasta",
                                               "revcomp", "translate", "stats",
                                               "protein_mw", "dna_mw", "primer_tm"]},
                               "data": data_prop,
                               "frame": {"type": "integer", "default": 0},
                               "na_mm": {"type": "number", "default": 50}}, ["op", "data"]))},
    }

    servers = [{"url": base, "description": "CDN endpoint (100s origin timeout)"}]
    if base == "https://seqandchem.com":
        servers.append({"url": "https://api.seqandchem.com",
                        "description": "Direct origin for long-running batch jobs"})

    return {
        "openapi": "3.0.3",
        "info": {
            "title": "SeqChem API",
            "version": "1.0.0",
            "description": "Free JSON API for chemical format conversion, molecular descriptors, "
                           "2D depiction, 3D conformer generation, substructure and similarity "
                           "search, IUPAC name resolution and FASTA/FASTQ operations. "
                           "No API key required. Limits: 8 MB per request (64 MB batch), "
                           "120 requests/minute per client (approximate; nginx adds a shared "
                           "per-IP limit).",
            "license": {"name": "Free to use with attribution",
                        "url": base + "/api"},
            "contact": {"url": base + "/api"},
        },
        "servers": servers,
        "tags": [
            {"name": "meta", "description": "Discovery and example data"},
            {"name": "chemistry", "description": "Structure conversion and analysis"},
            {"name": "naming", "description": "IUPAC name handling"},
            {"name": "bioinformatics", "description": "Sequence tools"},
        ],
        "paths": paths,
        "components": {
            "schemas": {
                "Error": {
                    "type": "object",
                    "required": ["ok", "error"],
                    "properties": {
                        "ok": {"type": "boolean", "example": False},
                        "error": {"type": "string", "example": "Invalid input"},
                        "detail": {"type": "string"},
                    },
                },
            },
        },
    }


@app.get("/api/openapi.json")
def api_openapi():
    return jsonify(_openapi_spec())


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8080, threaded=True)
