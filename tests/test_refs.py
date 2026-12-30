import pytest

from chulcheo.refs import find, overlap, path_key, same_path, url_keys


@pytest.mark.parametrize(
    "a,b",
    [
        ("http://www.Example.org/a/?utm_source=x#top", "https://example.org/a"),
        ("https://arxiv.org/pdf/2999.01234v2", "https://arxiv.org/abs/2999.01234"),
        ("https://export.arxiv.org/api/query?id_list=2999.00001,2999.01234", "https://arxiv.org/abs/2999.01234"),
        ("https://doi.org/10.48550/arXiv.2999.01234", "https://arxiv.org/abs/2999.01234"),
        ("https://doi.org/10.1234/AbC.5", "https://journal.example.org/doi/full/10.1234/abc.5"),
        ("https://raw.githubusercontent.com/o/r/main/a.md", "https://github.com/o/r/blob/main/a.md"),
        ("https://example.org/a?b=1&a=2", "https://example.org/a?a=2&b=1"),
    ],
)
def test_same_source(a, b):
    assert overlap(url_keys(a), url_keys(b))


def test_other_pages_stay_other():
    assert not overlap(url_keys("https://example.org/a"), url_keys("https://example.org/ab"))
    assert not overlap(url_keys("https://example.org/a?id=1"), url_keys("https://example.org/a?id=2"))


def test_find_trims_the_sentence_and_keeps_brackets():
    text = "See (https://example.org/Tea_(drink)), doi:10.1234/x.y. PMID 123456, arXiv:2999.01234v3, notes/a.md:12 and http://localhost:80/x.md"
    assert [(r.kind, r.shown) for r in find(text)] == [
        ("url", "https://example.org/Tea_(drink)"),
        ("doi", "doi:10.1234/x.y"),
        ("pmid", "PMID 123456"),
        ("arxiv", "arXiv:2999.01234v3"),
        ("path", "notes/a.md"),
    ]


def test_korean_text_does_not_stick_to_an_address():
    assert find("출처는 https://example.org/a입니다.")[0].shown == "https://example.org/a"


def test_paths():
    assert same_path(path_key("notes/a.md"), path_key("/work/notes/a.md"))
    assert same_path(path_key("C:\\w\\a.md"), path_key("C:/w/a.md"))
    assert not same_path(path_key("other/a.md"), path_key("/work/notes/a.md"))
    assert not same_path(path_key("/x/a.md"), path_key("/work/x/a.md"))
    assert same_path(path_key("/work/notes/a.md"), path_key("a.md"))
