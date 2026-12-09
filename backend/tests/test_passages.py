"""Cutting a section's paragraphs into passages small enough to embed and cite."""

from app.ingest.passages import split_into_passages


def test_short_paragraphs_are_packed_into_one_passage() -> None:
    assert split_into_passages(["One.", "Two.", "Three."], max_chars=100) == ["One.\nTwo.\nThree."]


def test_a_new_passage_starts_when_the_next_paragraph_would_not_fit() -> None:
    first, second, third = "a" * 60, "b" * 60, "c" * 30

    assert split_into_passages([first, second, third], max_chars=100) == [
        first,
        f"{second}\n{third}",
    ]


def test_a_paragraph_longer_than_the_limit_is_split_between_sentences() -> None:
    paragraph = "First sentence is here. Second sentence is here. Third sentence is here."

    assert split_into_passages([paragraph], max_chars=50) == [
        "First sentence is here. Second sentence is here.",
        "Third sentence is here.",
    ]


def test_a_sentence_longer_than_the_limit_is_split_between_words() -> None:
    sentence = " ".join(["word"] * 40)  # 199 characters and no full stop

    passages = split_into_passages([sentence], max_chars=50)

    assert all(len(passage) <= 50 for passage in passages)
    assert " ".join(passages) == sentence


def test_no_passage_is_longer_than_the_limit_and_no_words_are_lost() -> None:
    paragraphs = [
        "Short heading",
        "A medium paragraph with two sentences. This is the second one.",
        "x" * 130,  # one unbroken run of characters, longer than the limit
        " ".join(["A long paragraph made of many sentences."] * 12),
        "Closing line.",
    ]

    passages = split_into_passages(paragraphs, max_chars=120)

    assert all(0 < len(passage) <= 120 for passage in passages)
    assert "".join(passages).replace("\n", "").replace(" ", "") == "".join(paragraphs).replace(
        " ", ""
    )


def test_no_paragraphs_gives_no_passages() -> None:
    assert split_into_passages([]) == []
