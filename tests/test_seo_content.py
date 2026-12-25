from pathlib import Path

import app as app_module
from app import BIO_PAGES, PAGE_META
from presets import PRESETS
from seo_copy import PRESET_EXTRAS

ROOT = Path(__file__).resolve().parents[1]


def test_unindexed_presets_have_long_copy():
    assert set(PRESET_EXTRAS) <= set(PRESETS)
    for slug, extra in PRESET_EXTRAS.items():
        assert "Frequently asked questions" in extra
        assert len(PRESETS[slug]["prose"]) >= 1900


def test_priority_pages_have_substantive_copy():
    assert len(PRESETS["pdb-to-smiles"]["prose"]) >= 3500
    for term in ("RDKit", "OpenBabel", "Frequently asked questions", "FAQPage"):
        assert term in PRESETS["pdb-to-smiles"]["prose"]

    formula = (ROOT / "templates" / "formula.html").read_text(encoding="utf-8")
    assert "Molecular Weight Calculator" in formula
    assert "monoisotopic" in formula
    assert "FAQPage" in formula
    assert PAGE_META["formula"]["title"].startswith("Molecular Weight Calculator")

    revcomp = (ROOT / "templates" / "bio_reverse_complement.html").read_text(encoding="utf-8")
    assert BIO_PAGES["bio-reverse-complement"]["h1"] == "Reverse Complement Calculator"
    assert "IUPAC" in revcomp
    assert "Biopython" in revcomp
    assert "FAQPage" in revcomp

    privacy = (ROOT / "templates" / "privacy.html").read_text(encoding="utf-8")
    privacy_flat = " ".join(privacy.split())
    assert "Cloudflare Web Analytics" in privacy_flat
    assert "cookie-free" in privacy_flat
    assert "goatcounter" not in privacy.lower()

    base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
    assert "goatcounter" not in base.lower()
    app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert "goatcounter" not in app_js.lower()


def test_second_batch_pages_have_substantive_copy():
    checks = {
        "three_d.html": ("Frequently asked questions", "FAQPage", "force field"),
        "similarity.html": ("Frequently asked questions", "FAQPage", "Worked example"),
        "lipinski.html": ("Frequently asked questions", "FAQPage", "aspirin"),
        "bio_gc_content.html": ("GC content formula", "FAQPage", "primer"),
    }
    for name, terms in checks.items():
        html = (ROOT / "templates" / name).read_text(encoding="utf-8")
        for term in terms:
            assert term in html, f"{name} missing {term}"

    assert PAGE_META["3d"]["description"].startswith("Generate an interactive 3D")
    assert PAGE_META["similarity"]["title"].startswith("Tanimoto Similarity Calculator")
    assert PAGE_META["lipinski"]["title"].startswith("Lipinski Rule of Five Calculator")
    assert BIO_PAGES["bio-gc-content"]["title"].startswith("GC Content Calculator")


def test_third_batch_pages_have_substantive_copy():
    checks = {
        "properties.html": ("Descriptors provided", "FAQPage", "aspirin"),
        "bio_translate.html": ("Amino acid decoder", "FAQPage", "How to read a codon chart"),
    }
    for name, terms in checks.items():
        html = (ROOT / "templates" / name).read_text(encoding="utf-8")
        for term in terms:
            assert term in html, f"{name} missing {term}"

    assert PAGE_META["properties"]["title"].startswith("Molecular Property Calculator")
    assert BIO_PAGES["bio-translate"]["title"].startswith("DNA to Protein Translation")

    iupac = (ROOT / "templates" / "iupac.html").read_text(encoding="utf-8")
    for term in ("IUPAC Name to Structure Generator", "Example names", "FAQPage"):
        assert term in iupac
    assert PAGE_META["iupac"]["title"] == (
        "IUPAC Name to Structure — SMILES, InChI and a 2D Drawing"
    )
    assert "molecular formula" not in PAGE_META["iupac"]["description"].lower()
    assert "start codon" in BIO_PAGES["bio-translate"]["description"]
    assert "all three reading frames" not in BIO_PAGES["bio-translate"]["description"]

    converter_checks = {
        "mol_to_smiles.html": ("What can go wrong", "FAQPage", "V3000"),
        "smiles_to_png.html": ("PNG or SVG", "FAQPage", "300 × 300"),
        "sdf_to_smiles.html": ("What is preserved and what is lost", "FAQPage", "$$$$"),
    }
    for name, terms in converter_checks.items():
        html = (ROOT / "templates" / name).read_text(encoding="utf-8")
        for term in terms:
            assert term in html, f"{name} missing {term}"
    assert PRESETS["smiles-to-mol"]["title"].startswith("SMILES to MOL Converter")
    assert "V2000" in PRESETS["smiles-to-mol"]["prose"]
    assert "FAQPage" in PRESETS["smiles-to-mol"]["prose"]
    assert PAGE_META["mol-to-smiles"]["title"].startswith("MOL to SMILES Converter")
    assert PAGE_META["smiles-to-png"]["title"].startswith("SMILES to PNG")



def test_new_tool_pages_have_content():
    checks = {
        "bio_protein_mw.html": ("Frequently asked questions", "FAQPage", "monoisotopic"),
        "bio_dna_mw.html": ("Frequently asked questions", "FAQPage", "dsDNA"),
        "codon_chart.html": ("Codon chart", "FAQPage", "TGA"),
        "bio_primer_tm.html": ("Frequently asked questions", "FAQPage", "salt-adjusted"),
    }
    for name, terms in checks.items():
        html = (ROOT / "templates" / name).read_text(encoding="utf-8")
        for term in terms:
            assert term in html, f"{name} missing {term}"

    pdbqt = PRESETS["smiles-to-pdbqt"]["prose"]
    assert "AutoDock" in pdbqt
    assert "FAQPage" in pdbqt
    assert BIO_PAGES["bio-protein-mw"]["title"].startswith("Protein Molecular Weight Calculator")
    assert BIO_PAGES["bio-dna-mw"]["title"].startswith("DNA Molecular Weight Calculator")
    assert BIO_PAGES["bio-primer-tm"]["title"].startswith("Primer Tm Calculator")
    assert PAGE_META["codon-chart"]["title"].startswith("Codon Chart")


def test_expanded_converter_presets():
    for slug in ("sdf-to-mol", "inchi-to-mol", "sdf-to-pdb",
                 "sdf-to-inchi", "pdb-to-inchi", "mol-to-sdf", "inchi-to-inchikey",
                 "pdb-to-sdf", "smiles-to-cml"):
        prose = PRESETS[slug]["prose"]
        assert len(prose) >= 3000
        assert "FAQPage" in prose
        assert "Frequently asked questions" in prose


def test_pdbqt_guide():
    from guides import GUIDES
    g = GUIDES["smiles-to-pdbqt-autodock-vina"]
    assert "AutoDock Vina" in g["title"]
    assert "FAQPage" in g["prose"]
    assert len(g["prose"]) >= 5000


def test_about_page():
    about = (ROOT / "templates" / "about.html").read_text(encoding="utf-8")
    for term in ("About SeqChem", "AboutPage", "Cloudflare Web Analytics",
                 "Cite SeqChem", "10.5281/zenodo.24310592", "bio.tools/seqchem",
                 "github.com/MR820/seqandchem/issues", 'id="how-the-tools-work"',
                 'id="cite-seqchem"'):
        assert term in about
    assert PAGE_META["about"]["title"].startswith("About SeqChem")

    base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
    for term in ("https://bio.tools/seqchem", "https://doi.org/10.5281/zenodo.24310592",
                 "Methodology", "Cite"):
        assert term in base


def test_structured_data_is_valid_json():
    import json
    import re

    client = app_module.app.test_client()
    for path in ("/", "/about", "/properties", "/3d"):
        html = client.get(path).data.decode()
        blocks = re.findall(
            r'<script type="application/ld\+json">(.*?)</script>', html, re.S
        )
        assert blocks, f"{path} has no JSON-LD"
        for block in blocks:
            json.loads(block)


def test_molecular_weight_guide():
    from guides import GUIDES
    g = GUIDES["molecular-weight-average-vs-monoisotopic"]
    assert "Monoisotopic" in g["title"]
    assert "FAQPage" in g["prose"]
    assert len(g["prose"]) >= 5000


def test_under_500_pages_expanded():
    page_checks = {
        "depict.html": ("2D structure generator", "FAQPage"),
        "substructure.html": ("SMARTS syntax essentials", "FAQPage"),
        "convert.html": ("Format families", "FAQPage"),
        "batch.html": ("What is preserved", "FAQPage"),
        "bio_fasta_to_fastq.html": ("placeholder quality scores", "FAQPage"),
        "bio_fastq_to_fasta.html": ("What is preserved and what is lost", "FAQPage"),
        "smiles_to_inchi.html": ("Worked example", "FAQPage"),
        "inchi_to_smiles.html": ("Worked example", "FAQPage"),
        "smiles_to_sdf.html": ("2D vs 3D", "FAQPage"),
    }
    for name, terms in page_checks.items():
        html = (ROOT / "templates" / name).read_text(encoding="utf-8")
        for term in terms:
            assert term in html, f"{name} missing {term}"

    for slug in ("mol-to-inchi", "mol2-to-sdf", "smiles-to-inchikey", "xyz-to-sdf"):
        prose = PRESETS[slug]["prose"]
        assert len(prose) >= 3000
        assert "FAQPage" in prose


def test_copy_batch_three_pages():
    import json
    import re

    from markupsafe import escape

    dna_ss = (
        "ssDNA is one strand; dsDNA is reported as a duplex of the same length. "
        "This calculator gives the double-stranded mass as twice the single-stranded mass. "
        "It does not sum a separately composed complementary strand. The masses shown on "
        "this page are rounded to two decimal places, so twice the displayed single-stranded "
        "mass can differ from the displayed double-stranded mass by 0.01 Da. For the 39-base "
        "example, 2 × 12,192.89 = 24,385.78, and the calculator reports 24,385.77."
    )
    inchikey_27 = (
        "The format uses a 14-character skeleton hash, a 10-character second block and a "
        "one-character protonation flag, plus two hyphens, so every key is 27 characters. "
        "That makes it easy to store and index. The final character is not a check character."
    )
    pdb_title = "PDB to SMILES Converter — Ligand Structures from PDB Files"
    pdb_description = (
        "Convert a ligand or cofactor PDB fragment to SMILES online, with notes on "
        "bond orders, missing hydrogens and stereochemistry."
    )
    unchanged_titles = {
        "/batch": "Batch Chemical Converter — Convert Hundreds of Molecules",
        "/primer-tm-calculator": "Primer Tm Calculator — Melting Temperature & GC Content",
        "/dna-molecular-weight-calculator": "DNA Molecular Weight Calculator — ssDNA & dsDNA",
        "/protein-molecular-weight-calculator": "Protein Molecular Weight Calculator — Sequence to kDa",
        "/codon-chart": "Codon Chart — Printable DNA & RNA Codon Table",
        "/sdf-to-smiles": "SDF to SMILES Converter — Free Online Chemistry Tool",
        "/inchi-to-inchikey": "InChI to InChIKey Converter — Free Online Chemistry Tool",
    }
    h1s = {
        "/batch": "Batch Chemical Format Converter",
        "/primer-tm-calculator": "Primer Tm Calculator",
        "/dna-molecular-weight-calculator": "DNA Molecular Weight Calculator",
        "/protein-molecular-weight-calculator": "Protein Molecular Weight Calculator",
        "/codon-chart": "Codon Chart",
        "/pdb-to-smiles": "PDB to SMILES Converter",
        "/sdf-to-smiles": "SDF to SMILES Converter",
        "/inchi-to-inchikey": "InChI to InChIKey Converter",
    }

    assert PRESETS["pdb-to-smiles"]["title"] == pdb_title
    assert PRESETS["pdb-to-smiles"]["description"] == pdb_description
    assert PRESETS["pdb-to-smiles"]["h1"] == "PDB to SMILES Converter"
    assert "UHFFFFFFF" not in PRESETS["inchi-to-inchikey"]["prose"]
    assert "UHFFFAFFSA" not in PRESETS["inchi-to-inchikey"]["prose"]
    assert "UHFFFAFF" not in PRESETS["inchi-to-inchikey"]["prose"]
    assert "UHFFFAOYSA" in PRESETS["inchi-to-inchikey"]["prose"]
    assert "UHFFFAOY" in PRESETS["inchi-to-inchikey"]["prose"]
    assert len(PRESETS["pdb-to-smiles"]["prose"]) >= 3500
    assert len(PRESETS["inchi-to-inchikey"]["prose"]) >= 3000

    client = app_module.app.test_client()

    def faq_page(html):
        blocks = re.findall(
            r'<script type="application/ld\+json">(.*?)</script>', html, re.S
        )
        pages = [json.loads(block) for block in blocks if '"FAQPage"' in block]
        assert len(pages) == 1
        return pages[0]

    def visible_answer(html, question):
        match = re.search(
            r"<h3>" + re.escape(question) + r"</h3>\s*<p>(.*?)</p>", html, re.S
        )
        assert match, question
        return re.sub(r"\s+", " ", match.group(1)).strip()

    for path, title in unchanged_titles.items():
        html = client.get(path).data.decode()
        shown = escape(title)
        assert f"<title>{shown}</title>" in html
        assert f'<meta property="og:title" content="{shown}">' in html
        assert f'<meta name="twitter:title" content="{shown}">' in html
        assert f'<link rel="canonical" href="http://localhost{path}">' in html
        assert f'<h1 class="page-title">{h1s[path]}</h1>' in html

    pdb = client.get("/pdb-to-smiles").data.decode()
    shown_title = escape(pdb_title)
    shown_description = escape(pdb_description)
    assert f"<title>{shown_title}</title>" in pdb
    assert f'<meta property="og:title" content="{shown_title}">' in pdb
    assert f'<meta name="twitter:title" content="{shown_title}">' in pdb
    assert f'<meta name="description" content="{shown_description}">' in pdb
    assert f'<meta property="og:description" content="{shown_description}">' in pdb
    assert f'<meta name="twitter:description" content="{shown_description}">' in pdb
    assert '<link rel="canonical" href="http://localhost/pdb-to-smiles">' in pdb
    assert f'<h1 class="page-title">{h1s["/pdb-to-smiles"]}</h1>' in pdb
    assert "Ligand Extraction" not in pdb
    assert "Extract ligands" not in pdb
    assert 'href="/mol-to-smiles">MOL to SMILES</a>' in pdb
    assert "CC(=O)Oc1ccccc1C(=O)O" in pdb
    assert "How do I convert PDB to SMILES with RDKit?" not in pdb
    assert "How do I convert PDB to SMILES with OpenBabel?" not in pdb
    assert "RDKit" in pdb and "OpenBabel" in pdb
    pdb_names = [q["name"] for q in faq_page(pdb)["mainEntity"]]
    assert pdb_names == [
        "Why does my SMILES contain the whole protein?",
        "Does it work with mmCIF files?",
        "Can I convert many PDB files at once?",
        "Why is the stereochemistry missing?",
    ]

    dna = client.get("/dna-molecular-weight-calculator").data.decode()
    assert "dsMW = 2 × ssMW" in dna
    assert "same base composition" not in dna
    assert "exactly twice" not in dna
    assert "12,192.89" in dna and "24,385.77" in dna
    assert "2 × 12,192.89 = 24,385.78" in dna
    assert 'href="/formula">small-molecule molecular weight calculator</a>' in dna
    assert 'href="/primer-tm-calculator">primer Tm calculator</a>' in dna
    assert visible_answer(dna, "What is the difference between ssDNA and dsDNA molecular weight?") == dna_ss
    dna_faq = faq_page(dna)
    dna_json = next(
        q["acceptedAnswer"]["text"] for q in dna_faq["mainEntity"]
        if q["name"] == "What is the difference between ssDNA and dsDNA molecular weight?"
    )
    assert dna_json == dna_ss
    assert len(dna_faq["mainEntity"]) == 6

    primer = client.get("/primer-tm-calculator").data.decode()
    assert "by default" not in primer
    assert "uses 50 mM Na⁺" in primer
    assert "What is primer Tm?" not in primer
    assert "CGATCGATCGATCGATCGAT" in primer
    assert len(faq_page(primer)["mainEntity"]) == 5

    protein = client.get("/protein-molecular-weight-calculator").data.decode()
    assert "1046.19" in protein and "1045.54" in protein
    assert "GIVEQCCTSICSLYQLENYCN" in protein
    assert "2383.71" in protein and "2382.0" in protein
    assert "oxidised" in protein
    assert len(faq_page(protein)["mainEntity"]) == 6

    batch = client.get("/batch").data.decode()
    batch_text = re.sub(r"\s+", " ", batch)
    assert "64 MB" in batch and "5,000" in batch and "500" in batch
    assert "200 records" in batch
    assert "separately prepared two-record file" in batch_text
    assert "ethanol, ethylamine, phenol, acetic acid and cyclohexane" in batch
    assert 'href="/convert">the format converter</a>' in batch
    assert len(faq_page(batch)["mainEntity"]) == 6

    codon = client.get("/codon-chart").data.decode()
    assert "How many codons are there?" not in codon
    assert "What are the stop codons?" not in codon
    assert "all three reading frames" not in codon
    assert "+1, +2 or +3" in codon
    assert 'href="/bio/translate">DNA to protein translator</a>' in codon
    assert len(faq_page(codon)["mainEntity"]) == 4

    sdf = client.get("/sdf-to-smiles").data.decode()
    assert "Are SDF properties lost?" not in sdf
    assert "Cn1cnc2c1c(=O)n(C)c(=O)n2C" in sdf
    assert len(faq_page(sdf)["mainEntity"]) == 5

    inchikey = client.get("/inchi-to-inchikey").data.decode()
    assert "UHFFFFFFF" not in inchikey
    assert "UHFFFAFFSA" not in inchikey
    assert "UHFFFAFF" not in inchikey
    assert "UHFFFAOYSA" in inchikey
    assert "UHFFFAOY" in inchikey
    assert "BSYNRYMUTXBXSQ-UHFFFAOYSA-N" in inchikey
    assert "is a check character" not in inchikey
    assert "is not a check character" in inchikey
    assert "protonation flag" in inchikey
    assert 'href="/smiles-to-inchi">SMILES to InChI</a>' in inchikey
    assert 'href="/smiles-to-inchikey">SMILES to InChIKey</a>' in inchikey
    assert visible_answer(inchikey, "Why is the InChIKey always 27 characters?") == inchikey_27
    key_faq = faq_page(inchikey)
    key_json = next(
        q["acceptedAnswer"]["text"] for q in key_faq["mainEntity"]
        if q["name"] == "Why is the InChIKey always 27 characters?"
    )
    assert key_json == inchikey_27
    assert len(key_faq["mainEntity"]) == 6

    # Shared lead rendering still leaves batch-1 and batch-2 leads as plain text.
    for path, snippet in (
        ("/smiles-to-mol", "Turn a one-line SMILES into an MDL MOL file"),
        ("/bio/reverse-complement", "reverse complement"),
        ("/bio/gc-content", "GC content"),
        ("/formula", "average molecular weight"),
    ):
        html = client.get(path).data.decode()
        lead = re.search(r'<p class="lead">(.*?)</p>', html, re.S).group(1)
        assert "<a " not in lead
        assert snippet in lead


def test_copy_batch_four_pages():
    import json
    import re

    from markupsafe import escape

    key = "BSYNRYMUTXBXSQ-UHFFFAOYSA-N"
    skeleton, mid, proton = key.split("-")
    head = mid[:8]
    assert [len(skeleton), len(mid), len(proton)] == [14, 10, 1]
    assert mid == key.split("-")[1]
    assert head == key.split("-")[1][:8]
    assert [ord(char) for char in mid] == [85, 72, 70, 70, 70, 65, 79, 89, 83, 65]
    assert [ord(char) for char in head] == [85, 72, 70, 70, 70, 65, 79, 89]
    # These spellings are the live typo and the all-F mistranscription. They must
    # not appear as the correct second block.
    forbidden_mid_spellings = (
        "UHFFFAFFSA",
        "UHFFFAFF",
        "UHFFFFFFSA",
        "UHFFFFFF",
    )

    pages = {
        "/smiles-to-pdbqt": {
            "title": "SMILES to PDBQT Converter — AutoDock Ligand Preparation",
            "description": (
                "Convert SMILES to PDBQT for AutoDock Vina and AutoDock 4. Generates 3D "
                "coordinates and rotatable-bond torsions, with notes on charges and protonation."
            ),
            "h1": "SMILES to PDBQT Converter",
        },
        "/bio/fasta-to-fastq": {
            "title": "FASTA to FASTQ Converter — Free Online Bioinformatics Tool",
            "description": (
                "Convert FASTA sequences to FASTQ format by adding placeholder quality scores. "
                "Free online bioinformatics converter, multi-record files supported."
            ),
            "h1": "FASTA to FASTQ Converter",
        },
        "/bio/fastq-to-fasta": {
            "title": "FASTQ to FASTA Converter — Free Online Bioinformatics Tool",
            "description": (
                "Convert FASTQ sequencing reads to FASTA by removing quality scores. "
                "Free online bioinformatics tool, multi-record files supported."
            ),
            "h1": "FASTQ to FASTA Converter",
        },
        "/smiles-to-inchi": {
            "title": "SMILES to InChI Converter — Free Online Chemistry Tool",
            "description": (
                "Convert a SMILES string to standard InChI and InChIKey online. "
                "Canonical, IUPAC-standard identifier for database lookup and deduplication."
            ),
            "h1": "SMILES to InChI Converter",
        },
        "/inchi-to-smiles": {
            "title": "InChI to SMILES Converter — Free Online Chemistry Tool",
            "description": (
                "Convert InChI identifiers back to editable SMILES strings online with "
                "OpenBabel. Connectivity and defined stereochemistry are recovered."
            ),
            "h1": "InChI to SMILES Converter",
        },
        "/smiles-to-inchikey": {
            "title": "SMILES to InChIKey Converter — 27-Character Compound Key",
            "description": (
                "Convert SMILES directly to the 27-character InChIKey hash online. Ideal for "
                "database keys, structure lookup and compound matching."
            ),
            "h1": "SMILES to InChIKey Converter",
        },
        "/smiles-to-xyz": {
            "title": "SMILES to XYZ Converter — 3D Coordinates for QM",
            "description": (
                "Convert SMILES to XYZ coordinate files with generated 3D geometry. Ready as "
                "a starting input for quantum chemistry calculations."
            ),
            "h1": "SMILES to XYZ Converter",
        },
        "/xyz-to-sdf": {
            "title": "XYZ to SDF Converter — Add Bonds to Coordinates",
            "description": (
                "Convert XYZ coordinate files to SDF online. Bonds are inferred from geometry "
                "so the result opens as a proper structure in viewers."
            ),
            "h1": "XYZ to SDF Converter",
        },
    }
    coord_faq = (
        "The SDF includes 3D coordinates for each atom, but they are not guaranteed to match "
        "the input XYZ line-for-line. In public checks with water and ethanol, OpenBabel "
        "rewrote the positions while inferring bonds. If you must keep the exact input "
        "coordinates, verify the output or use a local toolkit workflow that you have tested "
        "for that guarantee."
    )

    client = app_module.app.test_client()

    def faq_page(html):
        blocks = re.findall(
            r'<script type="application/ld\+json">(.*?)</script>', html, re.S
        )
        pages_ld = [json.loads(block) for block in blocks if '"FAQPage"' in block]
        assert len(pages_ld) == 1
        return pages_ld[0]

    def visible_answer(html, question):
        match = re.search(
            r"<h3>" + re.escape(question) + r"</h3>\s*<p>(.*?)</p>", html, re.S
        )
        assert match, question
        return re.sub(r"\s+", " ", match.group(1)).strip()

    for path, meta in pages.items():
        html = client.get(path).data.decode()
        shown_title = escape(meta["title"])
        shown_description = escape(meta["description"])
        assert f"<title>{shown_title}</title>" in html
        assert f'<meta property="og:title" content="{shown_title}">' in html
        assert f'<meta name="twitter:title" content="{shown_title}">' in html
        assert f'<meta name="description" content="{shown_description}">' in html
        assert f'<meta property="og:description" content="{shown_description}">' in html
        assert f'<meta name="twitter:description" content="{shown_description}">' in html
        assert f'<link rel="canonical" href="http://localhost{path}">' in html
        assert f'<h1 class="page-title">{meta["h1"]}</h1>' in html

    pdbqt = client.get("/smiles-to-pdbqt").data.decode()
    assert "5 active torsions" in pdbqt and "TORSDOF 4" in pdbqt
    assert "+0.000" in pdbqt
    assert 'href="/smiles-to-mol2">MOL2 export for modelling</a>' in pdbqt
    assert 'href="/3d">interactive 3D viewer</a>' in pdbqt
    assert len(faq_page(pdbqt)["mainEntity"]) == 6

    fasta = client.get("/bio/fasta-to-fastq").data.decode()
    fasta_text = re.sub(r"\s+", " ", fasta)
    assert "by default" not in fasta_text.lower()
    assert "The page always writes the character I" in fasta_text
    assert "The widget does not offer another quality character." in fasta_text
    seq = "ATGGCCATTGTAATGGGCCGCTGAAAGGGTGCCCGATAG"
    assert len(seq) == 39
    assert "I" * 39 in fasta
    assert 'href="/bio/fastq-to-fasta">the reverse converter that strips qualities from real reads</a>' in fasta
    assert len(faq_page(fasta)["mainEntity"]) == 6

    fastq = client.get("/bio/fastq-to-fasta").data.decode()
    assert "&gt;read1" in fastq
    assert "sequence length 4, quality length 2" in fastq
    assert 'href="/bio/fasta-to-fastq">placeholder FASTA→FASTQ tool</a>' in fastq
    assert len(faq_page(fastq)["mainEntity"]) == 6

    smiles_inchi = client.get("/smiles-to-inchi").data.decode()
    assert "O=C(C)Oc1ccccc1C(=O)O" in smiles_inchi
    assert f"The matching InChIKey is <code>{key}</code>" in smiles_inchi
    assert 'href="/smiles-to-inchikey">SMILES to InChIKey</a>' in smiles_inchi
    assert len(faq_page(smiles_inchi)["mainEntity"]) == 6

    inchi_smiles = client.get("/inchi-to-smiles").data.decode()
    assert "The converter returns <code>CC(=O)Oc1ccccc1C(=O)O</code>" in inchi_smiles
    assert "Enabling Canonicalize for this" in inchi_smiles
    assert 'href="/smiles-to-inchi">SMILES to InChI</a>' in inchi_smiles
    assert len(faq_page(inchi_smiles)["mainEntity"]) == 6

    inchikey = client.get("/smiles-to-inchikey").data.decode()
    assert mid in inchikey and head in inchikey
    assert f"<code>{mid}</code> (10)" in inchikey
    assert f"<code>{head}</code> is the usual eight-character hash" in inchikey
    assert "The second block is 10 characters" in inchikey
    assert "8 characters" not in inchikey
    assert "is a check character" not in inchikey
    assert "not a check character" in inchikey
    assert "protonation flag" in inchikey
    for spelling in forbidden_mid_spellings:
        assert spelling not in inchikey
    prose = PRESETS["smiles-to-inchikey"]["prose"]
    assert mid in prose and head in prose
    assert mid == key.split("-")[1] and head == key.split("-")[1][:8]
    for spelling in forbidden_mid_spellings:
        assert spelling not in prose
    assert len(faq_page(inchikey)["mainEntity"]) == 6

    xyz = client.get("/smiles-to-xyz").data.decode()
    assert "atom count 21" in xyz
    assert "0.92881" in xyz
    assert 'href="/3d">interactive 3D viewer</a>' in xyz

    sdf = client.get("/xyz-to-sdf").data.decode()
    lowered = sdf.lower()
    assert "preserved exactly" not in lowered
    assert "exactly as they appear" not in lowered
    assert "same coordinates" not in lowered
    assert "0.117300" in sdf and "3 atoms and 2 bonds" in sdf
    assert visible_answer(sdf, "Are the coordinates preserved?") == coord_faq
    sdf_json = next(
        q["acceptedAnswer"]["text"] for q in faq_page(sdf)["mainEntity"]
        if q["name"] == "Are the coordinates preserved?"
    )
    assert sdf_json == coord_faq
    assert len(faq_page(sdf)["mainEntity"]) == 6


def test_copy_batch_five_pages():
    import html as html_lib
    import json
    import re

    from markupsafe import escape

    pages = {
        "/smiles-to-cml": {
            "title": "SMILES to CML Converter — Chemical Markup Language",
            "description": (
                "Convert SMILES to CML (Chemical Markup Language) XML online. CML is the "
                "XML standard used for chemical data interchange and ELN exports."
            ),
            "h1": "SMILES to CML Converter",
        },
        "/cml-to-smiles": {
            "title": "CML to SMILES Converter — Chemical Markup Language",
            "description": (
                "Convert Chemical Markup Language (CML) XML files to SMILES strings online. "
                "Useful for ELN exports, instrument data and chemistry XML pipelines."
            ),
            "h1": "CML to SMILES Converter",
        },
        "/mol-to-sdf": {
            "title": "MOL to SDF Converter — Add SDF Record Separator",
            "description": (
                "Convert MOL files to SDF format online, adding the record delimiter and "
                "packaging needed by SDF-aware viewers and databases."
            ),
            "h1": "MOL to SDF Converter",
        },
        "/sdf-to-mol": {
            "title": "SDF to MOL Converter — Split Library Records Online",
            "description": (
                "Convert SDF files to MOL structure blocks online. Each record becomes one "
                "MOL structure for editors and legacy chemistry tools."
            ),
            "h1": "SDF to MOL Converter",
        },
    }
    cml_coord = (
        "Yes. The CML document includes atom coordinates. In public checks the attributes "
        "are x3, y3 and z3 rather than a flat x2/y2 layout, with or without the 3D "
        "coordinates option enabled. Treat them as toolkit-generated positions for "
        "interchange, then validate against the schema your downstream application expects."
    )
    mol_coord = (
        "The SDF includes coordinates in the atom block, but they are not guaranteed to be "
        "identical to the input MOL. In public checks with a water MOL at the origin and with "
        "the site's aspirin example, OpenBabel rewrote the positions in the result. If you "
        "must keep exact input coordinates, verify the file or use a local toolkit workflow "
        "you have tested for that guarantee."
    )
    sdf_coord = (
        "The MOL block includes coordinates, but they are not guaranteed to match the SDF "
        "atom block exactly. Public checks with water and multi-record inputs showed rewritten "
        "positions in the result. Verify the output if exact coordinates matter."
    )
    sdf_props = (
        "Property blocks such as > <Name> are not kept as SDF data fields. A value may still "
        "appear as the MOL title line (for example a Name of water becoming the header). Keep "
        "the SDF if annotations are the system of record, or join MOL output back to the source "
        "by record order."
    )
    sdf_multi = (
        "Each SDF record becomes its own structure block, in the same order as the source. For "
        "more than one record, inspect the output: blocks may be separated by $$$$ even though "
        "this page's job is MOL-oriented packaging. Split on MOL headers or $$$$ if you need "
        "separate files."
    )
    coordinate_claims = (
        "carried exactly",
        "coordinates are preserved",
        "coordinates are carried",
        "coordinates are retained",
        "preserved exactly",
        "are carried into",
    )
    chemical_reasons = (
        "minimised",
        "minimized",
        "force field",
        "force-field",
        "bond length",
        "because the geometry",
        "because openbabel",
    )

    client = app_module.app.test_client()

    def faq_pages(html):
        blocks = re.findall(
            r'<script type="application/ld\+json">(.*?)</script>', html, re.S
        )
        return [json.loads(block) for block in blocks if '"FAQPage"' in block]

    def visible_answer(html, question):
        match = re.search(
            r"<h3>" + re.escape(question) + r"</h3>\s*<p>(.*?)</p>", html, re.S
        )
        assert match, question
        text = html_lib.unescape(re.sub(r"<[^>]+>", "", match.group(1)))
        return re.sub(r"\s+", " ", text).strip()

    def json_answer(page_ld, name):
        return next(
            q["acceptedAnswer"]["text"]
            for q in page_ld["mainEntity"]
            if q["name"] == name
        )

    rendered = {}
    for path, meta in pages.items():
        html = client.get(path).data.decode()
        rendered[path] = html
        shown_title = escape(meta["title"])
        shown_description = escape(meta["description"])
        assert f"<title>{shown_title}</title>" in html
        assert f'<meta property="og:title" content="{shown_title}">' in html
        assert f'<meta name="twitter:title" content="{shown_title}">' in html
        assert f'<meta name="description" content="{shown_description}">' in html
        assert f'<meta property="og:description" content="{shown_description}">' in html
        assert f'<meta name="twitter:description" content="{shown_description}">' in html
        assert f'<link rel="canonical" href="http://localhost{path}">' in html
        assert f'<h1 class="page-title">{meta["h1"]}</h1>' in html
        slug = path.strip("/")
        copy = (
            PRESETS[slug]["lead"]
            + PRESETS[slug].get("lead_html", "")
            + PRESETS[slug]["prose"]
        )
        assert 'href="/guides' not in copy
        assert "preview_sdf" not in copy
        for spelling in ("modeling", "optimization", "optimizing", "oxidized", "behavior"):
            assert spelling not in copy.lower()

    smiles = rendered["/smiles-to-cml"]
    assert not re.search(r"2D coordinates", smiles, re.I)
    assert not re.search(r"2D layout", smiles, re.I)
    assert "2D-only layout" in smiles
    assert "x3, y3 and z3" in smiles
    assert 'xmlns="http://www.xml-cml.org/schema"' in smiles
    assert "21 atom elements" in smiles and "21 bond elements" in smiles
    assert visible_answer(smiles, "Does the CML output include coordinates?") == cml_coord
    smiles_ld = faq_pages(smiles)
    assert len(smiles_ld) == 1 and len(smiles_ld[0]["mainEntity"]) == 6
    assert json_answer(smiles_ld[0], "Does the CML output include coordinates?") == cml_coord
    assert "x3" in cml_coord and "y3" in cml_coord and "z3" in cml_coord
    assert "x2/y2" in cml_coord
    assert "with or without the 3D coordinates option" in cml_coord

    mol = rendered["/mol-to-sdf"]
    mol_text = re.sub(r"\s+", " ", mol).lower()
    for phrase in coordinate_claims:
        assert phrase not in mol_text, phrase
    assert "O at the origin" in mol
    assert "3 atoms, 2 bonds" in mol
    assert "No data fields are invented" in mol
    assert "does not invent names, IDs or property values" in mol
    assert "&lt;Name&gt;" not in mol and "> <Name>" not in mol
    assert "not guaranteed to match your input MOL line-for-line" in re.sub(r"\s+", " ", mol)
    mol_answer = visible_answer(mol, "Does it preserve coordinates?")
    assert mol_answer == mol_coord
    for phrase in chemical_reasons:
        assert phrase not in mol_answer.lower()
    mol_ld = faq_pages(mol)
    assert len(mol_ld) == 1 and len(mol_ld[0]["mainEntity"]) == 6
    assert json_answer(mol_ld[0], "Does it preserve coordinates?") == mol_coord
    assert 'href="/mol-to-smiles">SMILES conversion</a>' in mol
    assert 'href="/3d">interactive 3D viewer</a>' in mol

    sdf = rendered["/sdf-to-mol"]
    sdf_text = re.sub(r"\s+", " ", sdf).lower()
    for phrase in coordinate_claims:
        assert phrase not in sdf_text, phrase
    for phrase in (
        "separators are also removed",
        "not a valid sdf",
        "strips the record separator",
        "separators are always removed",
        "always a pure",
    ):
        assert phrase not in sdf_text, phrase
    assert "do not assume a pure separator-free stream" in sdf
    assert "without a trailing" in sdf
    assert "M  END" in sdf
    assert "then the second record" in sdf
    assert "title line may read water" in sdf
    assert "3 atoms" in sdf and "2 bonds" in sdf
    assert visible_answer(sdf, "Are the coordinates preserved?") == sdf_coord
    assert visible_answer(sdf, "Does it preserve SDF properties?") == sdf_props
    assert visible_answer(sdf, "Why does the output look like several files concatenated?") == sdf_multi
    for phrase in chemical_reasons:
        assert phrase not in visible_answer(sdf, "Are the coordinates preserved?").lower()
    sdf_ld = faq_pages(sdf)
    assert len(sdf_ld) == 1 and len(sdf_ld[0]["mainEntity"]) == 6
    assert json_answer(sdf_ld[0], "Are the coordinates preserved?") == sdf_coord
    assert json_answer(
        sdf_ld[0], "Does the SDF to MOL converter preserve SDF properties?"
    ) == sdf_props
    assert json_answer(
        sdf_ld[0], "Why does the output look like several files concatenated?"
    ) == sdf_multi
    assert 'href="/mol-to-sdf">MOL→SDF</a>' in sdf
    assert 'href="/sdf-to-smiles">SDF→SMILES</a>' in sdf

    cml = rendered["/cml-to-smiles"]
    plain = html_lib.unescape(cml)
    softened = (
        "XML ids, namespaces and atom-level <scalar> properties are lost. "
        "A molecule title may appear in the optional SMILES name field after a tab; "
        "do not treat that as structured metadata still being present."
    )
    assert softened in plain
    assert "XML ids, namespaces, titles and atom-level" not in plain
    assert "titles and atom-level <scalar> properties do not" not in plain
    assert 'href="/smiles-to-cml">SMILES→CML emitter</a>' in cml
    assert "CC(=O)Oc1ccccc1C(=O)O" in cml
    assert "trailing tab" in plain
    assert faq_pages(cml) == []
    for question in (
        "Does it preserve stereochemistry?",
        "Can I get CML back from SMILES?",
        "Why are there several output lines?",
    ):
        assert f"<h3>{question}</h3>" in cml


def test_tool_pages_link_approved_guides():
    import re

    from markupsafe import escape

    guide = "/guides/smiles-inchi-inchikey"
    anchor = "SMILES vs InChI vs InChIKey"
    sentences = {
        "/smiles-to-inchi": (
            "For when to choose SMILES, InChI or InChIKey — and why SMILES is a poor "
            "database key — see SMILES vs InChI vs InChIKey."
        ),
        "/inchi-to-smiles": (
            "For how InChI differs from SMILES and from the one-way InChIKey, see "
            "SMILES vs InChI vs InChIKey."
        ),
        "/smiles-to-inchikey": (
            "For why the key exists alongside InChI, and why a SMILES string is a poor "
            "database key, see SMILES vs InChI vs InChIKey."
        ),
        "/inchi-to-inchikey": (
            "For the difference between SMILES, InChI and InChIKey in a registration "
            "pipeline, see SMILES vs InChI vs InChIKey."
        ),
    }
    leads = {
        "/smiles-to-inchi": (
            "Turn a SMILES string into a standard InChI — the layered, canonical IUPAC "
            "identifier used for registration, deduplication and database lookup. Different "
            "valid SMILES for the same structure produce the same InChI. This page returns the "
            "full InChI string, not the 27-character InChIKey hash; use SMILES to InChIKey when "
            "you only need the key, or InChI to SMILES when you already have an InChI and need "
            "an editable structure line. " + sentences["/smiles-to-inchi"]
        ),
        "/inchi-to-smiles": (
            "Recover a usable SMILES string from an InChI so you can paste it into a viewer, "
            "editor, model or script. Connectivity and defined stereochemistry come back; the "
            "exact SMILES text may differ from the string that originally produced the InChI. "
            "This page starts from InChI, not from SMILES to InChI, and it does not decode an "
            "InChIKey — keys are one-way. " + sentences["/inchi-to-smiles"]
        ),
        "/smiles-to-inchikey": (
            "Go straight from a SMILES string to the fixed-length, case-sensitive InChIKey used by "
            "PubChem, ChEMBL and Wikidata. The converter builds the standard InChI internally and "
            "returns only the 27-character key. Use SMILES to InChI when you need the layered "
            "identifier itself, or InChI to InChIKey when you already have an InChI. The key "
            "cannot be decoded back into a structure — keep the SMILES or InChI alongside it. "
            + sentences["/smiles-to-inchikey"]
        ),
        "/inchi-to-inchikey": (
            "Derive the InChIKey — a fixed 27-character, case-sensitive hash — from an InChI "
            "string. This is not a structure-format conversion and it is not reversible: you "
            "cannot get the InChI back from the key. Paste one InChI, or one per line, and you "
            "get one InChIKey per line in the same order. To build an InChI from a structure "
            "first, use SMILES to InChI; to go from a SMILES straight to a key, use SMILES to "
            "InChIKey. " + sentences["/inchi-to-inchikey"]
        ),
        "/properties": (
            "Calculate a descriptor table from a SMILES string or a structure file: molecular "
            "weight, formula, logP, TPSA, hydrogen-bond donors and acceptors, rotatable bonds, "
            "molar refractivity, canonical SMILES, InChI and InChIKey. Values are computed from "
            "the structure by OpenBabel, with no database lookup. For a pass/fail Lipinski "
            "verdict use the drug-likeness checker; for what the rule of five measures and when "
            "to ignore it, see the practical guide to Lipinski's rule of five; for average "
            "molecular weight and elemental composition only, use the molecular weight calculator."
        ),
    }
    link_sets = {
        "/smiles-to-inchi": [
            ("/smiles-to-inchikey", "SMILES to InChIKey"),
            ("/inchi-to-smiles", "InChI to SMILES"),
            (guide, anchor),
        ],
        "/inchi-to-smiles": [
            ("/smiles-to-inchi", "SMILES to InChI"),
            (guide, anchor),
        ],
        "/smiles-to-inchikey": [
            ("/smiles-to-inchi", "SMILES to InChI"),
            ("/inchi-to-inchikey", "InChI to InChIKey"),
            (guide, anchor),
        ],
        "/inchi-to-inchikey": [
            ("/smiles-to-inchi", "SMILES to InChI"),
            ("/smiles-to-inchikey", "SMILES to InChIKey"),
            (guide, anchor),
        ],
        "/properties": [
            ("/lipinski", "drug-likeness checker"),
            ("/guides/lipinski-rule-of-five", "practical guide to Lipinski's rule of five"),
            ("/formula", "molecular weight calculator"),
        ],
    }
    meta = {
        "/smiles-to-inchi": {
            "title": "SMILES to InChI Converter — Free Online Chemistry Tool",
            "description": (
                "Convert a SMILES string to standard InChI and InChIKey online. "
                "Canonical, IUPAC-standard identifier for database lookup and deduplication."
            ),
            "h1": "SMILES to InChI Converter",
        },
        "/inchi-to-smiles": {
            "title": "InChI to SMILES Converter — Free Online Chemistry Tool",
            "description": (
                "Convert InChI identifiers back to editable SMILES strings online with "
                "OpenBabel. Connectivity and defined stereochemistry are recovered."
            ),
            "h1": "InChI to SMILES Converter",
        },
        "/smiles-to-inchikey": {
            "title": "SMILES to InChIKey Converter — 27-Character Compound Key",
            "description": (
                "Convert SMILES directly to the 27-character InChIKey hash online. Ideal for "
                "database keys, structure lookup and compound matching."
            ),
            "h1": "SMILES to InChIKey Converter",
        },
        "/inchi-to-inchikey": {
            "title": "InChI to InChIKey Converter — Free Online Chemistry Tool",
            "description": (
                "Convert InChI strings into the fixed 27-character InChIKey hash, ready to "
                "use as a database primary key, join field or search term."
            ),
            "h1": "InChI to InChIKey Converter",
        },
        "/properties": {
            "title": "Molecular Property Calculator — MW, logP, TPSA, HBD, HBA",
            "description": (
                "Calculate molecular weight, logP, TPSA, H-bond donors and acceptors, "
                "rotatable bonds, InChI and InChIKey from SMILES or a structure file."
            ),
            "h1": "Molecular Property Calculator",
        },
    }

    client = app_module.app.test_client()

    def lead_html(html):
        match = re.search(r'<p class="lead">(.*?)</p>', html, re.S)
        assert match, "missing lead"
        return match.group(1)

    def lead_text(fragment):
        text = re.sub(r"<[^>]+>", "", fragment)
        return re.sub(r"\s+", " ", text).strip()

    for path, expected in leads.items():
        html = client.get(path).data.decode()
        fragment = lead_html(html)
        text = lead_text(fragment)
        assert text == expected
        assert text.endswith(sentences[path] if path != "/properties" else (
            "For a pass/fail Lipinski verdict use the drug-likeness checker; for what the "
            "rule of five measures and when to ignore it, see the practical guide to "
            "Lipinski's rule of five; for average molecular weight and elemental composition "
            "only, use the molecular weight calculator."
        ))
        anchors = re.findall(r'<a href="([^"]+)">([^<]+)</a>', fragment)
        assert anchors == link_sets[path]
        shown_title = escape(meta[path]["title"])
        shown_description = escape(meta[path]["description"])
        assert f"<title>{shown_title}</title>" in html
        assert f'<meta property="og:title" content="{shown_title}">' in html
        assert f'<meta name="twitter:title" content="{shown_title}">' in html
        assert f'<meta name="description" content="{shown_description}">' in html
        assert f'<meta property="og:description" content="{shown_description}">' in html
        assert f'<meta name="twitter:description" content="{shown_description}">' in html
        assert f'<link rel="canonical" href="http://localhost{path}">' in html
        assert f'<h1 class="page-title">{meta[path]["h1"]}</h1>' in html
        if path == "/properties":
            assert html.count('href="/guides/lipinski-rule-of-five"') == 1
            assert 'href="/guides/smiles-inchi-inchikey"' not in html
            assert 'href="/guides/molecular-weight-average-vs-monoisotopic"' not in html
        else:
            assert html.count(f'href="{guide}"') == 1
            assert "wrong thing to store" not in html
            more = html.split("More converters", 1)[1]
            assert guide not in more

    assert "also output InChIKey" not in leads["/smiles-to-inchi"]
    assert "returns the full InChI string, not the 27-character InChIKey hash" in (
        leads["/smiles-to-inchi"]
    )


def test_error_pages_skip_cloudflare_analytics(monkeypatch):
    monkeypatch.setattr(app_module, "CF_BEACON_TOKEN", "test-token")
    client = app_module.app.test_client()
    assert "cloudflareinsights" in client.get("/").data.decode()
    for path in ("/no-such-page", "/panel/"):
        body = client.get(path).data.decode()
        assert "cloudflareinsights" not in body


def test_homepage_links_mol2_to_smiles_without_changing_metadata():
    import re

    from markupsafe import escape

    title = "SeqChem — Free Chemistry & Bioinformatics Tools"
    description = (
        "Free online chemistry and bioinformatics tools: convert SMILES, InChI, "
        "MOL and SDF, compute properties, draw structures and process FASTA/FASTQ."
    )
    popular = [
        '<li><a href="/smiles-to-inchi">SMILES to InChI converter</a> — canonical IUPAC identifier</li>',
        '<li><a href="/inchi-to-smiles">InChI to SMILES converter</a> — recover an editable SMILES</li>',
        '<li><a href="/sdf-to-smiles">SDF to SMILES converter</a> — flatten a compound library</li>',
        '<li><a href="/mol-to-smiles">MOL to SMILES converter</a> — single-molecule MOL files</li>',
        '<li><a href="/smiles-to-sdf">SMILES to SDF converter</a> — with 3D coordinates</li>',
        '<li><a href="/smiles-to-png">SMILES to PNG</a> — structure images</li>',
        '<li><a href="/lipinski">Lipinski rule of five calculator</a> — drug-likeness check</li>',
        '<li><a href="/smiles-to-mol">SMILES to MOL converter</a> — open structures in ChemDraw / Marvin</li>',
        '<li><a href="/pdb-to-smiles">PDB to SMILES converter</a> — extract ligands from crystal structures</li>',
        '<li><a href="/smiles-to-pdbqt">SMILES to PDBQT converter</a> — AutoDock / Vina ligand preparation</li>',
        '<li><a href="/protein-molecular-weight-calculator">Protein molecular weight calculator</a> — sequence to kDa</li>',
        '<li><a href="/dna-molecular-weight-calculator">DNA molecular weight calculator</a> — ssDNA, dsDNA and RNA</li>',
        '<li><a href="/primer-tm-calculator">Primer Tm calculator</a> — melting temperature and GC content</li>',
        '<li><a href="/codon-chart">Codon chart</a> — printable genetic code reference</li>',
        '<li><a href="/mol2-to-smiles">MOL2 to SMILES converter</a> — Tripos MOL2 files from docking and modelling tools</li>',
        '<li><a href="/convert">All 27 converters</a></li>',
    ]

    client = app_module.app.test_client()
    html = client.get("/").data.decode()
    shown_title = escape(title)
    shown_description = escape(description)
    assert f"<title>{shown_title}</title>" in html
    assert "<h1>Free online chemistry and sequence tools</h1>" in html
    assert '<link rel="canonical" href="http://localhost">' in html
    assert '<meta name="robots" content="index,follow">' in html
    assert f'<meta name="description" content="{shown_description}">' in html
    assert f'<meta property="og:title" content="{shown_title}">' in html
    assert f'<meta property="og:description" content="{shown_description}">' in html
    assert '<meta property="og:url" content="http://localhost">' in html
    assert f'<meta name="twitter:title" content="{shown_title}">' in html
    assert f'<meta name="twitter:description" content="{shown_description}">' in html
    assert html.count('href="/mol2-to-smiles"') == 2

    start = html.index("<h2>Popular conversions</h2>")
    end = html.index("<h2>Guides</h2>")
    items = re.findall(r"<li>.*?</li>", html[start:end])
    assert items == popular


def test_indexed_pages_link_unknown_and_high_value_urls():
    unknown = (
        "/codon-chart",
        "/protein-molecular-weight-calculator",
        "/dna-molecular-weight-calculator",
        "/primer-tm-calculator",
        "/guides/smiles-to-pdbqt-autodock-vina",
        "/mol2-to-smiles",
    )
    client = app_module.app.test_client()

    home = client.get("/").data.decode()
    for path in unknown:
        assert f'href="{path}"' in home, path

    fastq = client.get("/bio/fastq-to-fasta").data.decode()
    for path in (
        "/codon-chart",
        "/protein-molecular-weight-calculator",
        "/dna-molecular-weight-calculator",
        "/primer-tm-calculator",
        "/bio/translate",
    ):
        assert f'href="{path}"' in fastq, path

    embed = client.get("/embed").data.decode()
    assert 'href="/mol2-to-smiles"' in embed
    assert 'href="/guides/smiles-to-pdbqt-autodock-vina"' in embed
    assert 'href="/smiles-to-pdbqt"' in embed

    mol_inchi = client.get("/mol-to-inchi").data.decode()
    assert 'href="/pdb-to-inchi"' in mol_inchi
    assert 'href="/sdf-to-inchi"' in mol_inchi

    sdf_inchi = client.get("/sdf-to-inchi").data.decode()
    assert 'href="/sdf-to-mol"' in sdf_inchi
    assert 'href="/sdf-to-pdb"' in sdf_inchi
    assert "InChI=1S/H2O/h1H2" in sdf_inchi

    mol_sdf = client.get("/mol-to-sdf").data.decode()
    assert 'href="/mol2-to-smiles"' in mol_sdf
    assert 'href="/sdf-to-pdb"' in mol_sdf

    bio = client.get("/bio/").data.decode()
    for path in unknown[:4]:
        assert f'href="{path}"' in bio, path

    guides = client.get("/guides/").data.decode()
    assert 'href="/guides/smiles-to-pdbqt-autodock-vina"' in guides
    assert 'href="/mol2-to-smiles"' in guides
    assert 'href="/codon-chart"' in guides


def test_html_pages_do_not_link_post_api_endpoints():
    import re

    client = app_module.app.test_client()
    sitemap = client.get("/sitemap.xml").data.decode()
    paths = re.findall(r"<loc>http://localhost(.*?)</loc>", sitemap)
    post_href = re.compile(
        r'href="(/api/v1/(?:convert|properties|depict|gen3d|substructure|'
        r'fingerprint|similarity|iupac|batch|formula|bio|name))"'
    )
    for path in paths:
        html = client.get(path or "/").data.decode()
        match = post_href.search(html)
        assert match is None, f"{path} links to {match.group(1)}"
        assert 'href="/sdf-to-mol2"' not in html, path
        properties_get = client.get("/api/v1/properties")
        assert properties_get.status_code == 301
        assert properties_get.headers["Location"].endswith("/api#ep-properties")
        break

    for path in ("/properties", "/lipinski"):
        html = client.get(path).data.decode()
        assert 'href="/api/v1/properties"' not in html
        assert 'href="/api#ep-properties"' not in html

    properties = client.get("/properties").data.decode()
    assert 'href="/batch"' in properties
    lipinski = client.get("/lipinski").data.decode()
    assert 'href="/properties"' in lipinski

    guide = client.get("/guides/lipinski-rule-of-five").data.decode()
    assert 'href="/api/v1/properties"' not in guide
    assert 'href="/api#ep-properties"' in guide


def test_converter_pages_are_format_pair_specific():
    client = app_module.app.test_client()

    mol2 = client.get("/mol2-to-smiles").data.decode()
    assert "GASTEIGER" in mol2
    assert "*****" in mol2
    assert "C[C@H](O)C(=O)O" in mol2
    assert 'href="/mol2-to-sdf"' in mol2

    pdb_inchi = client.get("/pdb-to-inchi").data.decode()
    assert "InChI=1S/C9H8O4/c1-6(10)13-8-5-3-2-4-7(8)9(11)12/h2-5H,1H3,(H,11,12)" in pdb_inchi
    assert "treated the file as one molecule" in pdb_inchi
    assert 'href="/pdb-to-smiles"' in pdb_inchi

    sdf_pdb = client.get("/sdf-to-pdb").data.decode()
    assert "CONECT" in sdf_pdb
    assert "HOH" in sdf_pdb
    assert "UNL" in sdf_pdb
    assert "MODEL" in sdf_pdb
    assert 'href="/guides/smiles-to-pdbqt-autodock-vina"' in sdf_pdb

    pdb_sdf = client.get("/pdb-to-sdf").data.decode()
    assert "rewrote the positions" in pdb_sdf
    assert "original PDB frame" not in pdb_sdf

    mol2_sdf = client.get("/mol2-to-sdf").data.decode()
    assert "not guaranteed to match the MOL2" in mol2_sdf
    assert 'href="/sdf-to-mol2"' not in mol2_sdf

    inchi_mol = client.get("/inchi-to-mol").data.decode()
    assert "21 atoms and 21 bonds" in inchi_mol
    assert "laid out in 2D" not in inchi_mol

    inchikey = client.get("/inchi-to-inchikey").data.decode()
    assert "RYYVLZVUVIJVGH-UHFFFAOYSA-N" in inchikey

    xyz = client.get("/xyz-to-smiles").data.decode()
    assert "O\twater" in xyz or ">O\twater" in xyz or "converts to <code>O</code>" in xyz


def test_sitemap_pages_have_unique_healthy_titles_and_descriptions():
    import html as html_lib
    import re

    title_min, title_max = 45, 65
    description_min, description_max = 120, 160

    client = app_module.app.test_client()
    sitemap = client.get("/sitemap.xml").data.decode()
    paths = re.findall(r"<loc>http://localhost(.*?)</loc>", sitemap)
    assert paths, "sitemap has no URLs"

    titles = {}
    descriptions = {}
    for path in paths:
        url = path or "/"
        response = client.get(url)
        assert response.status_code == 200, url
        body = response.data.decode()
        title_match = re.search(r"<title>(.*?)</title>", body, re.S)
        description_match = re.search(
            r'<meta name="description" content="(.*?)"', body, re.S
        )
        assert title_match, f"{url} is missing a <title>"
        assert description_match, f"{url} is missing a meta description"
        title = html_lib.unescape(title_match.group(1)).strip()
        description = html_lib.unescape(description_match.group(1)).strip()
        assert title_min <= len(title) <= title_max, (
            f"{url} title length {len(title)} is outside {title_min}-{title_max}: {title}"
        )
        assert description_min <= len(description) <= description_max, (
            f"{url} description length {len(description)} is outside "
            f"{description_min}-{description_max}: {description}"
        )
        assert title not in titles, f"duplicate title on {url} and {titles[title]}: {title}"
        assert description not in descriptions, (
            f"duplicate description on {url} and {descriptions[description]}: {description}"
        )
        titles[title] = url
        descriptions[description] = url
