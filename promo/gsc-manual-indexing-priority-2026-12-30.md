# GSC Manual Indexing Priority — 2026-12-30

Basis: full URL Inspection of all 57 sitemap URLs (2026-12-30).
Only 4 are indexed (`/`, `/bio/fastq-to-fasta`, `/embed`, `/mol-to-sdf`).
52 are `Crawled - currently not indexed` (all fetch SUCCESSFUL, robots/canonical clean),
1 is `URL is unknown to Google` (`/codon-chart`).

Google's URL Inspection API is read-only and has no request-indexing endpoint, so
these must be requested manually in the GSC UI (URL Inspection → Request indexing).
Work top-down; GSC rate-limits manual requests per day, so do not submit all 52
in one sitting — prioritise P1, then P2, then P3 across several days.

## P1 — Highest value (do first)

| URL | Why |
|---|---|
| `https://seqandchem.com/codon-chart` | Only URL unknown to Google; never crawled. Largest bioinformatics gap. |
| `https://seqandchem.com/convert` | Core tool hub; last crawled 2026-11-22. |
| `https://seqandchem.com/formula` | Molecular Weight Calculator; last crawled 2026-11-19. |
| `https://seqandchem.com/bio/translate` | Codon chart + translation; last crawled 2026-11-23. |
| `https://seqandchem.com/properties` | High-intent descriptor tool; last crawled 2026-12-20. |
| `https://seqandchem.com/3d` | 3D viewer; last crawled 2026-11-22. |

## P2 — Core tools and guides

| URL |
|---|
| `https://seqandchem.com/depict` |
| `https://seqandchem.com/substructure` |
| `https://seqandchem.com/similarity` |
| `https://seqandchem.com/lipinski` |
| `https://seqandchem.com/iupac-to-structure` |
| `https://seqandchem.com/batch` |
| `https://seqandchem.com/bio/gc-content` |
| `https://seqandchem.com/bio/reverse-complement` |
| `https://seqandchem.com/protein-molecular-weight-calculator` |
| `https://seqandchem.com/dna-molecular-weight-calculator` |
| `https://seqandchem.com/primer-tm-calculator` |
| `https://seqandchem.com/guides/smiles-inchi-inchikey` |
| `https://seqandchem.com/guides/lipinski-rule-of-five` |
| `https://seqandchem.com/guides/fasta-vs-fastq` |
| `https://seqandchem.com/guides/smiles-to-pdbqt-autodock-vina` |
| `https://seqandchem.com/guides/molecular-weight-average-vs-monoisotopic` |
| `https://seqandchem.com/about` |

## P3 — Converter presets (submit in batches, several per day)

`smiles-to-inchi`, `inchi-to-smiles`, `sdf-to-smiles`, `mol-to-smiles`,
`smiles-to-sdf`, `smiles-to-png`, `bio/`, `bio/fasta-to-fastq`,
`smiles-to-mol`, `pdb-to-smiles`, `smiles-to-cml`, `sdf-to-inchi`,
`mol2-to-smiles`, `xyz-to-smiles`, `smiles-to-xyz`, `cml-to-smiles`,
`pdb-to-sdf`, `inchi-to-mol`, `sdf-to-mol`, `smiles-to-mol2`,
`pdb-to-inchi`, `smiles-to-inchikey`, `mol2-to-sdf`, `xyz-to-sdf`,
`sdf-to-pdb`, `smiles-to-pdbqt`, `mol-to-inchi`, `inchi-to-inchikey`,
`guides/`, `privacy`.

## Notes

- Before requesting: confirm in the GSC UI that **Manual Actions** and
  **Security Issues** are empty (the API endpoints returned 404 during this audit).
- Re-check after 2–7 days; `Crawled - currently not indexed` is a quality
  decision by Google, not a fetch problem — manual requests help only when the
  page itself is strong.
- IndexNow (Bing/Yandex) was re-submitted for all 57 URLs on 2026-12-30 (HTTP 200).
