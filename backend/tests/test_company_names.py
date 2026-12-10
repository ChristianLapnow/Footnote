"""readable_name: company names as people write them, not as the SEC stores them."""

import pytest

from app.companies import readable_name


@pytest.mark.parametrize(
    ("stored", "shown"),
    [
        # The SEC often stores names in capitals.
        ("ABBOTT LABORATORIES", "Abbott Laboratories"),
        ("MCDONALDS CORP", "McDonalds Corp"),
        ("ARCHER-DANIELS-MIDLAND CO", "Archer-Daniels-Midland Co"),
        ("JOHNSON & JOHNSON", "Johnson & Johnson"),
        ("BANK OF AMERICA CORP /DE/", "Bank of America Corp"),
        # A short word in capitals is usually an abbreviation, so it stays that way...
        ("CME GROUP INC.", "CME Group Inc."),
        ("IBM", "IBM"),
        ("AT&T INC.", "AT&T Inc."),
        ("3M CO", "3M Co"),
        # ...unless it is one of the common short words of a company name.
        ("THE HOME DEPOT INC", "The Home Depot Inc"),
        # A note about the company's state or history, such as "/NEW", is left out.
        ("COSTCO WHOLESALE CORP /NEW", "Costco Wholesale Corp"),
        # A name with small letters was written by the company itself: kept as it is.
        ("Apple Inc.", "Apple Inc."),
        ("AbbVie Inc.", "AbbVie Inc."),
        ("CME GROUP INC. ", "CME Group Inc."),
    ],
)
def test_names_in_capitals_are_written_as_people_write_them(stored: str, shown: str) -> None:
    assert readable_name(stored) == shown
