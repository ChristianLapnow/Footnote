"""Process the stored filings again, after the code that splits them has changed.

Every filing that is ready to read is split into sections and passages again
from the copy of its HTML that was saved the first time, so the SEC is not
asked for anything. The new passages are embedded again, which costs a little
with a paid embedding provider. Run it where the API runs:

    docker compose exec api python -m app.reprocess
"""

import logging
import sys
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import Embedder
from app.config import get_settings
from app.db import SessionLocal
from app.deps import get_embedder
from app.ingest.pipeline import explain, reprocess_filing
from app.models import Company, Filing, FilingStatus

logger = logging.getLogger(__name__)


def reprocess(
    db: Session,
    embedder: Embedder,
    batch_size: int,
    report: Callable[[str], None] = print,
) -> int:
    """Process every ready filing again. Returns how many could not be."""
    ready = select(Filing.id).where(Filing.status == FilingStatus.READY).order_by(Filing.id)
    filing_ids = list(db.scalars(ready))
    problems = 0
    # One filing at a time: a filing's HTML is large, and the server is small.
    for filing_id in filing_ids:
        filing = db.get(Filing, filing_id)
        if filing is None:
            continue
        label = f"{_company_label(db, filing)} {filing.form_type} filed {filing.filing_date}"
        try:
            reprocess_filing(db, embedder, filing, batch_size)
            report(f"{label}: done")
        except Exception as error:
            logger.exception("Processing filing %s again failed", filing_id)
            report(f"{label}: failed. {explain(error)}")
            problems += 1
        db.expire_all()  # let go of this filing's HTML before loading the next
    report(f"{len(filing_ids) - problems} of {len(filing_ids)} filings processed again.")
    return problems


def _company_label(db: Session, filing: Filing) -> str:
    """The company's ticker, or its name if it has none."""
    company = db.get(Company, filing.company_id)
    if company is None:
        return f"Filing {filing.id}"
    return company.tickers[0] if company.tickers else company.name


def main() -> int:
    with SessionLocal() as db:
        problems = reprocess(db, get_embedder(), get_settings().embedding_batch_size)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
