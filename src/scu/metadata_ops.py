from __future__ import annotations

import logging
import re
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .config import SCUError
from .tsv import read_tsv, write_tsv


ENA_FIELDS = [
    "run_accession",
    "study_accession",
    "experiment_accession",
    "sample_accession",
    "sample_alias",
    "library_layout",
    "library_strategy",
    "library_source",
    "library_selection",
    "scientific_name",
    "instrument_platform",
    "instrument_model",
    "fastq_ftp",
    "sra_ftp",
]

STANDARD_FIELDS = [
    "run_accession",
    "study_accession",
    "experiment_accession",
    "sample_accession",
    "sample_alias",
    "library_layout",
    "fastq_ftp",
    "sra_ftp",
]

BIOPROJECT_PATTERN = re.compile(r"BioProject:\s+https?://[^\s/]+/.+/(PRJNA\d+)")


def _fetch_text(url: str) -> str:
    request = Request(url, headers={"User-Agent": "sc-upstream/0.1.0"})
    with urlopen(request) as response:
        return response.read().decode("utf-8")


def fetch_geo_metadata(geo_accession: str, out_path: Path, dry_run: bool = False) -> Path:
    if not re.fullmatch(r"GSE\d+", geo_accession):
        raise SCUError(f"GEO accession 格式不正确: {geo_accession}")

    geo_url = (
        "https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?"
        + urlencode({"acc": geo_accession, "targ": "self", "form": "text", "view": "quick"})
    )
    if dry_run:
        logging.info("dry-run: GEO metadata 请求 %s", geo_url)
        return out_path

    geo_text = _fetch_text(geo_url)
    match = BIOPROJECT_PATTERN.search(geo_text)
    if match is None:
        raise SCUError(f"未在 {geo_accession} 的 GEO 页面中解析到 BioProject accession")

    bioproject = match.group(1)
    params = {
        "accession": bioproject,
        "result": "read_run",
        "fields": ",".join(ENA_FIELDS),
        "format": "tsv",
        "download": "true",
    }
    ena_url = "https://www.ebi.ac.uk/ena/portal/api/filereport?" + urlencode(params)
    logging.info("GEO %s -> BioProject %s", geo_accession, bioproject)
    ena_text = _fetch_text(ena_url)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(ena_text, encoding="utf-8")
    return out_path


def normalize_metadata(input_path: Path, out_path: Path) -> Path:
    fieldnames, rows = read_tsv(input_path)
    if "run_accession" not in fieldnames:
        raise SCUError("metadata 缺少必需字段 run_accession")

    extras = [name for name in fieldnames if name not in STANDARD_FIELDS]
    output_fields = STANDARD_FIELDS + extras
    normalized_rows: list[dict[str, str]] = []
    for row in rows:
        if not row.get("run_accession"):
            raise SCUError("metadata 存在空的 run_accession")
        normalized = {name: row.get(name, "") for name in output_fields}
        normalized_rows.append(normalized)
    write_tsv(out_path, output_fields, normalized_rows)
    return out_path
