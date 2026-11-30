"""Which import profile fits this file? (handoff M12). Pure: reads only the first lines.

For every profile, the line among the first 30 that matches the most of its columns is
its best header candidate. A profile *fits* when all its required columns are there. The
suggestion is the fitting profile that matched the most columns (a verified profile wins
a tie). Nothing is stored.
"""

import csv
import io
import itertools
from dataclasses import dataclass

from app.importers.parser import HEADER_SEARCH_LINES, ImportFileError, decode_bytes
from app.importers.profiles import PROFILES, ImportProfile


@dataclass(frozen=True)
class Candidate:
    profile: ImportProfile
    header_row_number: int | None  # 1-based line of the best header candidate
    matched: dict[str, str]  # field -> the header text found in the file
    missing_required: list[str]

    @property
    def fits(self) -> bool:
        return not self.missing_required


@dataclass(frozen=True)
class Detection:
    best: ImportProfile | None
    candidates: list[Candidate]  # fitting first, then by columns matched


def _head(text: str) -> list[tuple[int, list[str]]]:
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        return [(reader.line_num, cells) for cells in itertools.islice(reader, HEADER_SEARCH_LINES)]
    except csv.Error as exc:
        raise ImportFileError(
            422, "import.malformed_csv", "The file is not valid CSV (check quotes)."
        ) from exc


def _candidate(profile: ImportProfile, head: list[tuple[int, list[str]]]) -> Candidate:
    best_line: int | None = None
    best_cells: list[str] = []
    best: dict[str, int] = {}
    for line, cells in head:
        found = profile.matched_columns(cells)
        if len(found) > len(best):
            best_line, best_cells, best = line, cells, found
    return Candidate(
        profile=profile,
        header_row_number=best_line,
        matched={name: best_cells[index].strip() for name, index in best.items()},
        missing_required=[name for name in profile.required if name not in best],
    )


def detect(data: bytes) -> Detection:
    head = _head(decode_bytes(data))
    candidates = sorted(
        (_candidate(p, head) for p in PROFILES.values()),
        key=lambda c: (not c.fits, -len(c.matched), not c.profile.verified, c.profile.id),
    )
    best = candidates[0].profile if candidates and candidates[0].fits else None
    return Detection(best=best, candidates=candidates)


# What a user can do about each row problem (shown next to the row in the preview).
ROW_HELP: dict[str, str] = {
    "import.row.bad_date": (
        "Fix the date in the file. If every row has this problem, the file probably uses another "
        "layout: try 'Detect format' or choose another profile."
    ),
    "import.row.bad_amount": (
        "Make the amount a plain number such as 1250.50 (commas and ₹ are fine). If the file came "
        "from Excel, fix the cell there and save it again as CSV."
    ),
    "import.row.two_amounts": (
        "A row needs either a withdrawal or a deposit. Fix the row in the file, or import the "
        "others and add this one by hand."
    ),
    "import.row.no_amount": (
        "Rows without an amount are usually notes or subtotals. If it is a real transaction, add "
        "the amount in the file; otherwise you can ignore this row."
    ),
    "import.row.duplicate_in_file": (
        "Nothing to do: the bank printed the same transaction twice. It is imported once."
    ),
}
