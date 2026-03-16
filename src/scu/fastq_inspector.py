from __future__ import annotations

from dataclasses import dataclass
import gzip
from pathlib import Path
from statistics import median

from .config import SCUError


@dataclass(slots=True)
class FastqProfile:
    path: Path
    average_length: float
    median_length: float
    sampled_reads: int
    role: str
    chemistry: str | None


def _open_text(path: Path):
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8")
    return path.open("r", encoding="utf-8")


def profile_fastq(path: Path, sample_reads: int = 32) -> FastqProfile:
    if not path.exists():
        raise SCUError(f"FASTQ 文件不存在: {path}")

    lengths: list[int] = []
    try:
        with _open_text(path) as handle:
            while len(lengths) < sample_reads:
                header = handle.readline()
                if not header:
                    break
                sequence = handle.readline().strip()
                plus = handle.readline()
                quality = handle.readline()
                if not plus or not quality:
                    raise SCUError(f"FASTQ 文件格式不完整: {path}")
                lengths.append(len(sequence))
    except UnicodeDecodeError as exc:
        raise SCUError(f"FASTQ 文件无法按文本读取: {path}") from exc

    if not lengths:
        raise SCUError(f"FASTQ 文件为空: {path}")

    avg = sum(lengths) / len(lengths)
    med = float(median(lengths))
    role = _infer_role(med)
    chemistry = _infer_chemistry(med) if role == "barcode_umi" else None
    return FastqProfile(path=path, average_length=avg, median_length=med, sampled_reads=len(lengths), role=role, chemistry=chemistry)


def _infer_role(median_length: float) -> str:
    if median_length <= 32:
        return "barcode_umi"
    if median_length >= 40:
        return "cdna"
    return "unknown"


def _infer_chemistry(median_length: float) -> str | None:
    if 24 <= median_length <= 27:
        return "v2"
    if 28 <= median_length <= 32:
        return "v3"
    return None

