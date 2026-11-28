import os

from moodle_dl.downloader.link_rewriter import normalize_pluginfile_url, rewrite_page_links
from moodle_dl.types import File

M = "https://moodle.example.edu/webservice/pluginfile.php/876116/mod_page"


def mkfile(content_type, url, saved_to, module_id=7, name="x"):
    return File(
        module_id=module_id,
        section_name="s",
        section_id=1,
        module_name="p",
        content_filepath="/",
        content_filename=name,
        content_fileurl=url,
        content_filesize=1,
        content_timemodified=0,
        module_modname="page",
        content_type=content_type,
        content_isexternalfile=False,
        saved_to=str(saved_to),
    )


def page(tmp_path, html, newline="\n"):
    p = tmp_path / "page.html"
    p.write_bytes(html.replace("\n", newline).encode())
    os.utime(p, (1_000_000, 1_000_000))
    return p


def test_revision_itemid_is_ignored():
    a = normalize_pluginfile_url(f"{M}/content/2/k%C3%A9p.png?time=1")
    b = normalize_pluginfile_url(f"{M}/content/0/k%C3%A9p.png")
    assert a == b
    assert normalize_pluginfile_url(f"{M}/intro/k%C3%A9p.png") != b


def test_intro_content_collision_uses_real_saved_file(tmp_path):
    (tmp_path / "kép (2).png").write_bytes(b"intro")
    (tmp_path / "kép (2)_01.png").write_bytes(b"content")
    p = page(
        tmp_path, f'<img src="{M}/content/2/k%C3%A9p%20%282%29.png">\n<img src="{M}/intro/k%C3%A9p%20%282%29.png">\n'
    )
    files = [
        (1, mkfile("html", "", p)),
        (1, mkfile("page_file", f"{M}/intro/k%C3%A9p%20%282%29.png", tmp_path / "kép (2).png")),
        (1, mkfile("page_file", f"{M}/content/0/k%C3%A9p%20%282%29.png", tmp_path / "kép (2)_01.png")),
    ]
    assert rewrite_page_links(files, []) == 2
    out = p.read_text()
    assert 'src="k%C3%A9p%20%282%29_01.png"' in out.splitlines()[0]
    assert 'src="k%C3%A9p%20%282%29.png"' in out.splitlines()[1]


def test_subfolder_href_crlf_mtime_and_idempotence(tmp_path):
    (tmp_path / "img").mkdir()
    (tmp_path / "img" / "a b.png").write_bytes(b"x")
    (tmp_path / "doc.pdf").write_bytes(b"x")
    p = page(
        tmp_path,
        f"<img src='{M}/content/3/img/a%20b.png'>\n<a href=\"{M}/content/3/doc.pdf?forcedownload=1\">pdf</a>\n",
        "\r\n",
    )
    files = [
        (1, mkfile("html", "", p)),
        (1, mkfile("page_file", f"{M}/content/0/img/a%20b.png", tmp_path / "img" / "a b.png")),
        (1, mkfile("page_file", f"{M}/content/0/doc.pdf", tmp_path / "doc.pdf")),
    ]
    assert rewrite_page_links(files, []) == 2
    raw = p.read_bytes()
    assert b"src='img/a%20b.png'" in raw and b'href="doc.pdf"' in raw
    assert raw.count(b"\r\n") == 2
    assert os.stat(p).st_mtime == 1_000_000
    assert rewrite_page_links(files, []) == 0  # second run changes nothing


def test_unknown_missing_or_other_module_left_alone(tmp_path):
    other = "https://moodle.example.edu/pluginfile.php/9/course/overviewfiles/a.png"
    p = page(tmp_path, f'<img src="{other}"><img src="{M}/content/1/gone.png"><img src="{M}/content/1/b.png">')
    (tmp_path / "a.png").write_bytes(b"x")
    files = [
        (1, mkfile("html", "", p)),
        (1, mkfile("page_file", f"{M}/content/0/gone.png", tmp_path / "gone.png")),  # never saved
        (1, mkfile("page_file", f"{M}/content/0/b.png", tmp_path / "a.png", module_id=8)),  # other module
    ]
    before = p.read_text()
    assert rewrite_page_links(files, []) == 0
    assert p.read_text() == before


def test_unchanged_images_resolve_from_database(tmp_path):
    (tmp_path / "old.png").write_bytes(b"x")
    p = page(tmp_path, f'<img src="{M}/content/4/old.png">')
    written = [(1, mkfile("html", "", p))]
    known = [(1, mkfile("page_file", f"{M}/content/0/old.png", tmp_path / "old.png"))]
    assert rewrite_page_links(written, known) == 1
    assert 'src="old.png"' in p.read_text()
