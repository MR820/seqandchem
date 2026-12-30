import re

import app as app_module


def client():
    return app_module.app.test_client()


def test_privacy_page():
    response = client().get("/privacy")
    assert response.status_code == 200
    assert b"Privacy Policy" in response.data
    assert b"noindex" not in response.data


def test_custom_404_and_noindex():
    response = client().get("/does-not-exist")
    assert response.status_code == 404
    assert b"Page not found" in response.data
    assert b'content="noindex,nofollow"' in response.data


def test_api_404_is_json():
    response = client().get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.is_json
    assert response.get_json()["ok"] is False


def test_favicon_redirect():
    response = client().get("/favicon.ico")
    assert response.status_code == 301
    assert response.headers["Location"].endswith("/favicon.svg")


def _location_parts(response):
    from urllib.parse import urlparse
    parsed = urlparse(response.headers["Location"])
    return parsed.path, parsed.query


def test_about_and_embed_trailing_slash_redirects():
    cases = (
        ("/about/", "/about", ""),
        ("/embed/", "/embed", ""),
        ("/about/?utm=seo", "/about", "utm=seo"),
        ("/embed/?x=1", "/embed", "x=1"),
    )
    for src, path, query in cases:
        response = client().get(src)
        assert response.status_code == 301, src
        assert _location_parts(response) == (path, query)

    assert client().get("/about").status_code == 200
    assert client().get("/embed").status_code == 200

    widget = client().get("/embed/convert")
    assert widget.status_code == 200
    assert b"noindex" in widget.data
    assert client().get("/embed/convert/").status_code == 404

    home = client().get("/")
    body = home.get_data(as_text=True)
    assert 'href="/guides/molecular-weight-average-vs-monoisotopic"' in body
    assert 'href="/guides/smiles-to-pdbqt-autodock-vina"' in body
    for path in (
        "/guides/molecular-weight-average-vs-monoisotopic",
        "/guides/smiles-to-pdbqt-autodock-vina",
    ):
        assert client().get(path).status_code == 200


def test_page_title_is_the_only_h1():
    response = client().get("/convert")
    assert response.status_code == 200
    body = response.data.decode()
    assert len(re.findall(r"<h1\b", body, re.I)) == 1
    assert "Chemical File Format Converter" in body
    assert '<h1><a href="/">SeqChem</a></h1>' not in body


def test_sitemap_includes_privacy_and_new_lastmod():
    response = client().get("/sitemap.xml")
    assert response.status_code == 200
    assert b"/privacy" in response.data
    assert b"<lastmod>2026-11-16</lastmod>" in response.data


def test_main_site_api_noindex_and_sitemap_lastmod():
    c = client()
    robots = c.get("/robots.txt")
    assert robots.status_code == 200
    assert robots.get_data(as_text=True) == (
        "User-agent: *\nAllow: /\nDisallow: /api/\n"
        "Sitemap: http://localhost/sitemap.xml\n"
    )

    formats = c.get("/api/v1/formats")
    spec = c.get("/api/openapi.json")
    assert formats.headers.get("X-Robots-Tag") == "noindex"
    assert spec.headers.get("X-Robots-Tag") == "noindex"

    docs = c.get("/api")
    assert docs.status_code == 200
    assert docs.headers.get("X-Robots-Tag") == "noindex, nofollow"
    assert '<meta name="robots" content="noindex,nofollow">' in docs.get_data(as_text=True)

    for path in ("/api/v1/formats", "/api/openapi.json", "/api"):
        api_host = c.get(path, headers={"Host": "api.seqandchem.com"})
        assert api_host.headers.get("X-Robots-Tag") is None, path

    widget = c.get("/embed/convert")
    assert widget.status_code == 200
    assert b'content="noindex"' in widget.data
    assert widget.headers.get("X-Robots-Tag") is None
    assert c.get("/").headers.get("X-Robots-Tag") is None

    # Path, previous lastmod, new lastmod. Empty path is the homepage loc.
    updated = {
        "": ("2026-12-10", "2026-12-24"),
        "/formula": ("2026-11-24", "2026-12-04"),
        "/convert": ("2026-12-04", "2026-12-24"),
        "/3d": ("2026-11-24", "2026-12-04"),
        "/mol-to-smiles": ("2026-11-24", "2026-12-04"),
        "/smiles-to-mol": ("2026-11-24", "2026-12-04"),
        "/smiles-to-png": ("2026-11-24", "2026-12-04"),
        "/bio/reverse-complement": ("2026-11-24", "2026-12-04"),
        "/smiles-to-mol2": ("2026-11-16", "2026-12-04"),
        "/lipinski": ("2026-12-04", "2026-12-24"),
        "/similarity": ("2026-11-24", "2026-12-04"),
        "/bio/gc-content": ("2026-11-24", "2026-12-04"),
        "/substructure": ("2026-11-24", "2026-12-04"),
        "/depict": ("2026-11-24", "2026-12-04"),
        "/iupac-to-structure": ("2026-11-24", "2026-12-04"),
        "/bio/translate": ("2026-11-24", "2026-12-04"),
        "/batch": ("2026-11-24", "2026-12-04"),
        "/primer-tm-calculator": ("2026-11-24", "2026-12-04"),
        "/dna-molecular-weight-calculator": ("2026-11-24", "2026-12-04"),
        "/protein-molecular-weight-calculator": ("2026-11-24", "2026-12-04"),
        "/codon-chart": ("2026-11-24", "2026-12-04"),
        "/pdb-to-smiles": ("2026-11-24", "2026-12-04"),
        "/sdf-to-smiles": ("2026-11-24", "2026-12-04"),
        "/bio/fasta-to-fastq": ("2026-11-24", "2026-12-05"),
        "/bio/fastq-to-fasta": ("2026-12-05", "2026-12-24"),
        "/smiles-to-xyz": ("2026-11-16", "2026-12-05"),
        "/xyz-to-sdf": ("2026-11-24", "2026-12-05"),
        "/smiles-to-pdbqt": ("2026-11-24", "2026-12-05"),
        "/properties": ("2026-12-10", "2026-12-24"),
        "/smiles-to-inchi": ("2026-11-24", "2026-12-10"),
        "/inchi-to-smiles": ("2026-11-24", "2026-12-10"),
        "/smiles-to-inchikey": ("2026-11-24", "2026-12-10"),
        "/inchi-to-inchikey": ("2026-12-10", "2026-12-24"),
        "/smiles-to-cml": ("2026-12-10", "2026-12-24"),
        "/cml-to-smiles": ("2026-11-16", "2026-12-10"),
        "/mol-to-sdf": ("2026-12-10", "2026-12-24"),
        "/sdf-to-mol": ("2026-11-24", "2026-12-10"),
        "/bio/": ("2026-11-16", "2026-12-24"),
        "/guides/": ("2026-11-16", "2026-12-24"),
        "/guides/lipinski-rule-of-five": ("2026-11-24", "2026-12-24"),
        "/embed": ("2026-11-16", "2026-12-24"),
        "/mol-to-inchi": ("2026-11-24", "2026-12-24"),
        "/sdf-to-inchi": ("2026-11-24", "2026-12-24"),
        "/pdb-to-inchi": ("2026-11-24", "2026-12-24"),
        "/sdf-to-pdb": ("2026-11-24", "2026-12-24"),
        "/mol2-to-smiles": ("2026-11-16", "2026-12-24"),
        "/xyz-to-smiles": ("2026-11-16", "2026-12-24"),
        "/pdb-to-sdf": ("2026-11-24", "2026-12-24"),
        "/inchi-to-mol": ("2026-11-24", "2026-12-24"),
        "/mol2-to-sdf": ("2026-11-24", "2026-12-24"),
    }
    # Priority and changefreq stay on the pre-change sitemap.
    meta = {
        "": ("1.0", "weekly"),
        "/convert": ("0.9", "monthly"),
        "/properties": ("0.9", "monthly"),
        "/depict": ("0.9", "monthly"),
        "/3d": ("0.9", "monthly"),
        "/substructure": ("0.8", "monthly"),
        "/similarity": ("0.8", "monthly"),
        "/smiles-to-inchi": ("0.8", "monthly"),
        "/inchi-to-smiles": ("0.8", "monthly"),
        "/sdf-to-smiles": ("0.8", "monthly"),
        "/mol-to-smiles": ("0.8", "monthly"),
        "/smiles-to-sdf": ("0.8", "monthly"),
        "/smiles-to-png": ("0.8", "monthly"),
        "/lipinski": ("0.8", "monthly"),
        "/batch": ("0.8", "monthly"),
        "/formula": ("0.9", "monthly"),
        "/iupac-to-structure": ("0.9", "monthly"),
        "/bio/": ("0.8", "weekly"),
        "/bio/fasta-to-fastq": ("0.8", "monthly"),
        "/bio/fastq-to-fasta": ("0.8", "monthly"),
        "/bio/gc-content": ("0.8", "monthly"),
        "/bio/reverse-complement": ("0.8", "monthly"),
        "/bio/translate": ("0.8", "monthly"),
        "/codon-chart": ("0.8", "monthly"),
        "/protein-molecular-weight-calculator": ("0.8", "monthly"),
        "/dna-molecular-weight-calculator": ("0.8", "monthly"),
        "/primer-tm-calculator": ("0.8", "monthly"),
        "/guides/": ("0.8", "monthly"),
        "/guides/smiles-inchi-inchikey": ("0.8", "monthly"),
        "/guides/lipinski-rule-of-five": ("0.8", "monthly"),
        "/guides/fasta-vs-fastq": ("0.8", "monthly"),
        "/guides/smiles-to-pdbqt-autodock-vina": ("0.8", "monthly"),
        "/guides/molecular-weight-average-vs-monoisotopic": ("0.8", "monthly"),
        "/embed": ("0.7", "monthly"),
        "/about": ("0.5", "yearly"),
        "/privacy": ("0.3", "yearly"),
    }
    preset_priority = ("0.7", "monthly")
    for slug in (
        "smiles-to-mol", "mol-to-inchi", "inchi-to-inchikey", "pdb-to-smiles",
        "smiles-to-cml", "sdf-to-inchi", "mol2-to-smiles", "xyz-to-smiles",
        "smiles-to-xyz", "cml-to-smiles", "pdb-to-sdf", "inchi-to-mol",
        "sdf-to-mol", "mol-to-sdf", "smiles-to-mol2", "pdb-to-inchi",
        "smiles-to-inchikey", "mol2-to-sdf", "xyz-to-sdf", "sdf-to-pdb",
        "smiles-to-pdbqt",
    ):
        meta[f"/{slug}"] = preset_priority
    unchanged_lastmod = {
        "/smiles-to-sdf": "2026-11-24",
        "/guides/smiles-inchi-inchikey": "2026-11-16",
        "/guides/fasta-vs-fastq": "2026-11-16",
        "/guides/smiles-to-pdbqt-autodock-vina": "2026-11-24",
        "/guides/molecular-weight-average-vs-monoisotopic": "2026-11-24",
        "/about": "2026-11-26",
        "/privacy": "2026-11-24",
    }
    assert len(updated) == 50
    assert set(updated).isdisjoint(unchanged_lastmod)
    assert set(meta) == set(updated) | set(unchanged_lastmod)

    xml = c.get("/sitemap.xml").get_data(as_text=True)
    rows = re.findall(
        r"<loc>(.*?)</loc><lastmod>(.*?)</lastmod>"
        r"<priority>(.*?)</priority><changefreq>(.*?)</changefreq>",
        xml,
    )
    assert len(rows) == 57
    assert "<loc>http://localhost/api</loc>" not in xml
    seen = {}
    for loc, lastmod, priority, freq in rows:
        assert loc.startswith("http://localhost")
        path = loc.removeprefix("http://localhost")
        assert path not in seen
        seen[path] = (lastmod, priority, freq)
    assert set(seen) == set(meta)
    changed = []
    for path, (lastmod, priority, freq) in seen.items():
        assert (priority, freq) == meta[path], path
        if path in updated:
            previous, new = updated[path]
            assert lastmod == new, path
            assert lastmod != previous
            changed.append(path)
        else:
            assert lastmod == unchanged_lastmod[path], path
    assert len(changed) == 50


def test_formats_dir_filter(monkeypatch):
    fake = {
        "smi": {"desc": "SMILES", "read": True, "write": True},
        "png": {"desc": "PNG", "read": False, "write": True},
    }
    monkeypatch.setattr(app_module, "supported_formats", lambda: fake)
    response = client().get("/api/formats?dir=read")
    data = response.get_json()
    assert data["dir"] == "read"
    assert [item["id"] for item in data["items"]] == ["smi"]


def test_iupac_cache(monkeypatch):
    calls = []
    app_module._IUPAC_CACHE.clear()

    def fake(name):
        calls.append(name)
        return {"ok": True, "resolved": True, "source": "test", "smiles": "CCO"}

    monkeypatch.setattr(app_module, "_resolve_iupac", fake)
    first = app_module._cached_iupac_lookup("ethanol")
    second = app_module._cached_iupac_lookup("ethanol")
    assert first == second
    assert calls == ["ethanol"]


def test_feedback_body_limit():
    response = client().post(
        "/api/feedback",
        data='{"message":"' + "x" * 20000 + '"}',
        content_type="application/json",
    )
    assert response.status_code == 413
    assert response.get_json()["ok"] is False


def test_batch_page_has_3d_preview():
    response = client().get("/batch")
    assert response.status_code == 200
    body = response.data.decode()
    assert 'id="batch-3d-wrap"' in body
    assert 'id="batch-3d"' in body
    assert 'value="--gen3d"' in body


def test_batch_preview_sdf_uses_gen3d(monkeypatch):
    seen = {}

    def fake_obabel(args, data=b"", timeout=None):
        seen["args"] = args
        seen["data"] = data
        return 0, b"SDF\n$$$$\n", "1 molecule converted"

    monkeypatch.setattr(app_module, "run_obabel", fake_obabel)
    out = app_module._batch_preview_sdf("smi", "sdf", "CCO\nCCC", ["--gen3d"])
    assert out == "SDF\n$$$$\n"
    assert "--gen3d" in seen["args"]
    assert seen["data"] == b"CCO\nCCC"


def test_batch_3d_limit(monkeypatch):
    fake = {
        "smi": {"desc": "SMILES", "read": True, "write": True},
        "sdf": {"desc": "SDF", "read": True, "write": True},
    }
    monkeypatch.setattr(app_module, "supported_formats", lambda: fake)
    data = "\n".join(["CCO"] * (app_module.MAX_BATCH_3D + 1))
    response = client().post("/api/batch", json={
        "data": data, "from": "smi", "to": "sdf", "opts": ["--gen3d"],
    })
    assert response.status_code == 400
    body = response.get_json()
    assert body["ok"] is False
    assert "3D generation limit" in body["error"]


def test_batch_auto_gen3d_and_preview(monkeypatch):
    fake = {
        "smi": {"desc": "SMILES", "read": True, "write": True},
        "sdf": {"desc": "SDF", "read": True, "write": True},
    }
    monkeypatch.setattr(app_module, "supported_formats", lambda: fake)
    calls = []

    def fake_obabel(args, data=b"", timeout=None):
        calls.append((args, data))
        return 0, b"SDF\n$$$$\n", "1 molecule converted"

    monkeypatch.setattr(app_module, "run_obabel", fake_obabel)
    monkeypatch.setattr(app_module, "_heavy_acquire", lambda timeout: object())
    monkeypatch.setattr(app_module, "_heavy_release", lambda slot: None)

    response = client().post("/api/batch", json={
        "data": "CCO", "from": "smi", "to": "sdf",
    })
    assert response.status_code == 200
    body = response.get_json()
    assert body["ok"] is True
    assert body["preview_sdf"] == "SDF\n$$$$\n"
    assert calls and all("--gen3d" in args for args, _ in calls)


def _bio(op, data, **extra):
    body = {"op": op, "data": data}
    body.update(extra)
    return client().post("/api/v1/bio", json=body)


def test_fastq_length_mismatch_is_400_and_not_a_success():
    response = _bio("fastq2fasta", "@read1\nATGC\n+\nII\n")
    assert response.status_code == 400
    body = response.get_json()
    assert body["ok"] is False
    assert body["error"] == "Invalid FASTQ: sequence and quality lengths differ"
    assert body["detail"] == (
        "Record 1 (read1): sequence length 4, quality length 2"
    )
    assert "result" not in body

    same = client().post("/api/bio", json={
        "op": "fastq2fasta", "data": "@read1\nATGC\n+\nII\n",
    })
    assert same.status_code == 400
    assert same.get_json()["ok"] is False


def test_fastq_valid_multi_record_and_middle_failure():
    good = "@read1\nATGC\n+\nIIII\n@read2\nTTAA\n+\nIIII\n"
    response = _bio("fastq2fasta", good)
    assert response.status_code == 200
    body = response.get_json()
    assert body["ok"] is True
    assert body["count"] == 2
    assert body["result"] == ">read1\nATGC\n>read2\nTTAA"

    bad = "@ok\nATGC\n+\nIIII\n@bad\nATGC\n+\nII\n@later\nGG\n+\nII\n"
    response = _bio("fastq2fasta", bad)
    assert response.status_code == 400
    body = response.get_json()
    assert body["ok"] is False
    assert "result" not in body
    assert "Record 2 (bad)" in body["detail"]


def test_revcomp_rejects_digits_and_keeps_iupac_rna_and_records():
    bad = _bio("revcomp", "12345")
    assert bad.status_code == 400
    body = bad.get_json()
    assert body["ok"] is False
    assert body["error"] == (
        "Invalid sequence: characters are not DNA, RNA or IUPAC ambiguity codes"
    )
    assert "result" not in body
    assert "'1'" in body["detail"]

    iupac = _bio("revcomp", "ATGCRY")
    assert iupac.status_code == 200
    assert iupac.get_json() == {"ok": True, "result": "RYGCAT"}

    rna = _bio("revcomp", "AUGC")
    assert rna.status_code == 200
    assert rna.get_json()["result"] == "GCAT"

    records = _bio("revcomp", ">a\nATGC\nRY\n>b\nAU\n")
    assert records.status_code == 200
    assert records.get_json()["result"] == ">a\nRYGCAT\n>b\nAT"

    lines = _bio("revcomp", "ATGC\nRY")
    assert lines.status_code == 200
    assert lines.get_json()["result"] == "RYGCAT"


def test_bio_empty_and_unknown_op_stay_client_errors():
    empty = _bio("stats", "")
    assert empty.status_code == 400
    assert empty.get_json()["ok"] is False
    unknown = _bio("nope", "ATGC")
    assert unknown.status_code == 400
    assert unknown.get_json()["error"] == "Unknown operation"


def test_formula_mode_shape_matches_the_docs():
    response = client().post("/api/v1/formula", json={
        "mode": "formula", "formula": "C9H8O4",
    })
    assert response.status_code == 200
    body = response.get_json()
    assert body["ok"] is True
    assert body["formula"] == "C9H8O4"
    assert body["mw"] == 180.159
    assert body["atoms"] == 21
    assert [row["element"] for row in body["composition"]] == ["C", "O", "H"]
    assert body["composition"][0]["count"] == 9


def test_docs_describe_the_implemented_behavior():
    api = client().get("/api")
    assert api.status_code == 200
    page = api.get_data(as_text=True)
    assert '"atoms": "13"' in page
    assert '"MW": "180.157"' in page
    assert '"MR": "44.9003"' in page
    assert "180.159" in page
    assert "heavy-atom count" in page
    assert "not 21" in page
    assert '"rows"' in page
    assert "not a map of" in page
    assert "Invalid SMARTS pattern" in page
    assert "six-frame" not in page

    bio = client().get("/bio/")
    assert bio.status_code == 200
    text = bio.get_data(as_text=True)
    assert "six-frame" not in text
    assert "three forward reading frames" in text

    fastq = client().get("/bio/fastq-to-fasta")
    assert fastq.status_code == 200
    assert b"ASCII 33-126" in fastq.data

    rev = client().get("/bio/reverse-complement")
    assert rev.status_code == 200
    assert b"complemented to A" in rev.data

    sub = client().get("/substructure")
    assert sub.status_code == 200
    assert b"not a search with zero hits" in sub.data

    guide = client().get("/guides/fasta-vs-fastq")
    assert guide.status_code == 200
    assert b"does not drop the quality string" in guide.data

    embed = client().get("/embed")
    widget = client().get("/embed/convert?from=smi&to=inchi")
    assert embed.status_code == 200
    assert embed.headers.get("X-Frame-Options") == "SAMEORIGIN"
    assert widget.status_code == 200
    assert b'id="w-in"' in widget.data
    assert widget.headers.get("Content-Security-Policy") == "frame-ancestors https: http: 'self'"

    spec = client().get("/api/openapi.json").get_json()
    assert "heavy-atom" in spec["paths"]["/api/v1/properties"]["post"]["description"]
    assert "422" in spec["paths"]["/api/v1/substructure"]["post"]["description"]
    formula = spec["paths"]["/api/v1/formula"]["post"]["description"]
    assert "rows" in formula and "composition" in formula
    bio_desc = spec["paths"]["/api/v1/bio"]["post"]["description"]
    assert "0, 1 or 2" in bio_desc
    assert "six" not in bio_desc.lower()


def _assert_redirect(response, suffix):
    assert response.status_code == 301
    location = response.headers["Location"]
    assert location.endswith(suffix), location


def test_get_and_head_on_post_only_v1_redirect_to_api_docs(monkeypatch):
    calls = []

    def boom(*_args, **_kwargs):
        calls.append(True)
        raise AssertionError("GET/HEAD must not run a conversion")

    cases = (
        ("/api/v1/convert", "/api#ep-convert"),
        ("/api/v1/convert?from=smi&to=inchi&data=CCO", "/api#ep-convert"),
        ("/api/v1/properties?smiles=CCO", "/api#ep-properties"),
        ("/api/v1/properties?smi=CCO", "/api#ep-properties"),
        ("/api/v1/iupac?name=aspirin", "/api#ep-iupac"),
        ("/api/v1/iupac/(6R)-2-bromo-3-methyl-6-(prop-1-en-2-yl)cyclohept-2-en-1-one",
         "/api#ep-iupac"),
        ("/api/v1/iupac-to-structure?name=aspirin", "/api#ep-iupac"),
        ("/api/v1/lipinski", "/api"),
        ("/api/v1/depict", "/api#ep-depict"),
        ("/api/v1/gen3d", "/api#ep-gen3d"),
        ("/api/v1/substructure", "/api#ep-substructure"),
        ("/api/v1/fingerprint", "/api#ep-fingerprint"),
        ("/api/v1/similarity", "/api#ep-similarity"),
        ("/api/v1/batch", "/api#ep-batch"),
        ("/api/v1/formula", "/api#ep-formula"),
        ("/api/v1/bio", "/api#ep-bio"),
    )
    c = client()
    example = c.get("/api/v1/example")
    assert example.status_code == 200
    assert example.get_json()["ok"] is True
    formats = c.get("/api/v1/formats")
    assert formats.status_code == 200
    assert formats.get_json()["ok"] is True

    monkeypatch.setattr(app_module, "run_obabel", boom)
    monkeypatch.setattr(app_module, "_cached_iupac_lookup", boom)
    for path, suffix in cases:
        _assert_redirect(c.get(path), suffix)
        _assert_redirect(c.head(path), suffix)
    assert calls == []

    missing = c.get("/api/v1/does-not-exist")
    assert missing.status_code == 404
    assert missing.get_json()["error"] == "Not found"


def test_post_v1_endpoints_are_unchanged():
    c = client()
    convert = c.post("/api/v1/convert", json={
        "from": "smi", "to": "inchi", "data": "CC(=O)Oc1ccccc1C(=O)O",
    })
    assert convert.status_code == 200
    body = convert.get_json()
    assert body["ok"] is True
    assert body["result"].startswith("InChI=")
    assert convert.headers.get("X-Robots-Tag") == "noindex"

    empty = c.post("/api/v1/convert", json={})
    assert empty.status_code == 400
    assert empty.get_json()["ok"] is False
    assert empty.headers.get("X-Robots-Tag") == "noindex"

    props = c.post("/api/v1/properties", json={"data": "CCO", "from": "smi"})
    assert props.status_code == 200
    assert props.get_json()["ok"] is True
    assert props.headers.get("X-Robots-Tag") == "noindex"

    formula = c.post("/api/v1/formula", json={"mode": "formula", "formula": "C9H8O4"})
    assert formula.status_code == 200
    assert formula.get_json()["ok"] is True
    assert formula.headers.get("X-Robots-Tag") == "noindex"


def test_legacy_docs_and_iupac_html_redirects():
    c = client()
    for path in ("/api-docs", "/api-docs/"):
        redirected = c.get(path)
        _assert_redirect(redirected, "/api")
        assert redirected.headers.get("X-Robots-Tag") == "noindex, nofollow"
    docs = c.get("/api-docs?utm=seo")
    assert docs.status_code == 301
    assert _location_parts(docs) == ("/api", "utm=seo")
    assert docs.headers.get("X-Robots-Tag") == "noindex, nofollow"

    legacy = (
        "/IUPAC-name-to-structure-online-text-to-image_converter-input_string_with_IUPAC_names.html"
    )
    _assert_redirect(c.get(legacy), "/iupac-to-structure")
    with_query = c.get(legacy + "?name=aspirin")
    assert with_query.status_code == 301
    assert _location_parts(with_query) == ("/iupac-to-structure", "name=aspirin")
    assert c.get("/api").status_code == 200
    assert c.get("/iupac-to-structure").status_code == 200


def test_robots_txt_disallows_api_endpoints_but_keeps_docs_crawlable():
    robots = client().get("/robots.txt").get_data(as_text=True)
    lines = robots.splitlines()
    assert "Disallow: /api/" in lines
    assert "Allow: /" in lines
    assert "Disallow: /api" not in lines
    assert "Disallow: /api/v1/" not in lines
    docs = client().get("/api")
    assert docs.status_code == 200
    assert docs.headers.get("X-Robots-Tag") == "noindex, nofollow"
    assert '<meta name="robots" content="noindex,nofollow">' in docs.get_data(as_text=True)
    sitemap = client().get("/sitemap.xml").get_data(as_text=True)
    assert "<loc>http://localhost/api</loc>" not in sitemap
    formats = client().get("/api/v1/formats")
    assert formats.headers.get("X-Robots-Tag") == "noindex"


def test_batch_sample_templates_are_served_from_static():
    page = client().get("/batch")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert 'href="/sample-batch.smi"' in html
    assert 'href="/sample-batch.sdf"' in html

    smi = client().get("/sample-batch.smi")
    sdf = client().get("/sample-batch.sdf")
    assert smi.status_code == 200
    assert sdf.status_code == 200
    smi_text = smi.get_data(as_text=True)
    sdf_text = sdf.get_data(as_text=True)
    for token in ("CCO", "CCN", "c1ccccc1O", "CC(=O)O", "C1CCCCC1"):
        assert token in smi_text
    assert sdf_text.count("$$$$") == 5
    for title in ("ethanol", "ethylamine", "phenol", "acetic_acid", "cyclohexane"):
        assert title in sdf_text


def test_html_get_responses_carry_edge_cache_headers():
    """Public HTML GETs carry the s-maxage the Cloudflare Cache Rule respects."""
    resp = client().get("/")
    assert resp.status_code == 200
    assert resp.headers.get("Cache-Control") == (
        "public, max-age=60, s-maxage=3600, stale-while-revalidate=300"
    )
    assert resp.headers.get("Vary") == "Accept-Encoding"

    # HEAD responses are not edge-cacheable by the GET-only Cache Rule.
    head = client().head("/")
    assert head.headers.get("Cache-Control") is None

    # API responses never get the HTML cache header.
    api = client().get("/api/v1/formats")
    assert api.status_code == 200
    assert api.headers.get("Cache-Control") is None
