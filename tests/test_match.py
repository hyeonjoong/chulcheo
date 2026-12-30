from decimal import Decimal

import pytest

from chulcheo.match import Text, claimed_numbers, find_numbers, find_quote, numbers


@pytest.mark.parametrize(
    "text,values",
    [
        ("1,000 and 2.5", ["1000", "2.5"]),
        ("-$1,200 lost", ["1200"]),
        ("3만 5천 명", ["35000"]),
        ("3만", ["30000"]),
        ("1억 2,000만 원", ["120000000"]),
        ("3.2 million", ["3200000"]),
        ("5M users, 5 m deep", ["5000000", "5"]),
        ("약30%", ["30"]),
        ("version 1.2.3", []),
        ("1,0000", []),
        ("3-5%", ["3", "5"]),
        ("3D and 7zip", []),
    ],
)
def test_numbers(text, values):
    assert [n.value for n in numbers(text)] == [Decimal(v) for v in values]


def test_percent_is_part_of_the_number():
    assert [n.percent for n in numbers("12% 12\\% 12 percent 12퍼센트 12 per cent 12")] == [True, True, True, True, True, False]


@pytest.mark.parametrize(
    "claim,shown",
    [
        ("Table 2 shows 14 cases", ["14"]),
        ("(Kim, 2031) found 14", ["14"]),
        ("Lee et al. 2031 found 14", ["14"]),
        ("In 2031 it was 14", ["2031", "14"]),
        ("On 2031-05-07 it was 14", ["14"]),
        ("Covid-19 hit 14 towns", ["14"]),
        ("see lines 2-3 for 14", ["14"]),
        ("Nine percent of three towns", ["Nine percent"]),
    ],
)
def test_claimed_numbers(claim, shown):
    assert [n.shown for n in claimed_numbers(claim)] == shown


@pytest.mark.parametrize(
    "quote,there",
    [
        ("we were unable to sail", True),
        ("able to sail", False),
        ("We  were un-\nable to sail", True),
        ("unable to sail in win", False),
        ("We were ... in winter", True),
        ("in winter ... We were", False),
        ("rose by 3.5 points", True),
        ("rose by 35 points", False),
        ("the captain\u2019s log", True),
    ],
)
def test_quotes(quote, there):
    text = Text("We were unable to sail in winter. Costs rose by 3.5 points, says the captain's log.")
    assert (find_quote(quote, text) is not None) is there


def test_korean_quotes_respect_word_starts_and_allow_particles():
    text = Text("그는 겨울 운행이 불가능했다고 말했다.")
    assert find_quote("겨울 운행이 불가능했다", text)
    assert not find_quote("가능했다고 말했다", text)


def state(claim, text):
    return find_numbers(claim, claimed_numbers(claim), Text(text)).state


@pytest.mark.parametrize(
    "claim,text,want",
    [
        ("The fleet has 12 boats", "The fleet grew to 12 boats.", "found"),
        ("The fleet has twelve percent and 12 boats", "The fleet grew to twelve boats.", "other unit"),
        ("Share of the fleet is 12%", "Fleet share: 12.4%", "rounded"),
        ("Share of the fleet is 12.4%", "Fleet share: 12%", "missing"),
        ("Share of the fleet is 12%", "Fleet share: 12", "other unit"),
        ("The share of the fleet is 12", "Fleet share: 12%", "other unit"),
        ("Fleet share 3-5%", "Fleet share: 3% to 5%", "found"),
        ("A dose of 5 g", "A dose of 5 mg", "other unit"),
        ("A pier of 310 m", "A pier of 310 metres", "found"),
        ("The trip takes 5 days", "The trip takes 5 hours", "other unit"),
        ("The fleet has 12 boats and 90 sailors", "The fleet has 12 boats." + " x" * 400 + " 90 sailors", "apart"),
        ("The fleet has 12 boats", "Page 12", "other words"),
        ("The office replaced 17 boats", "The office has 17 employees.", "other words"),
        ("Delays rose by 12%", "Delays fell by 12%", "direction"),
        ("The north has 340 pupils", "The north has 210 pupils and the south has 340 pupils.", "other words"),
        ("\ubc30\ub294 12\ucc99\uc774\ub2e4", "The fleet has 12 boats.", "language"),
    ],
)
def test_number_states(claim, text, want):
    assert state(claim, text) == want


@pytest.mark.parametrize(
    "quote,text,doubt",
    [
        ("the drug ... reduced deaths", "The drug was safe. Placebo reduced deaths.", "different sentences"),
        ("the drug ... reduced deaths", "The drug has not reduced deaths.", "contain a negation"),
        ("approved by the mayor", "It was not approved by the mayor.", "after a negation"),
        ("the drug ... reduced deaths", "The drug, given daily, reduced deaths.", ""),
    ],
)
def test_doubtful_quotes(quote, text, doubt):
    found = find_quote(quote, Text(text))
    assert found and doubt in found.doubt and bool(doubt) is bool(found.doubt)
