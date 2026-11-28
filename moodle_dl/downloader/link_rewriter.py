"""Point embedded-file links in saved Page HTML at the locally downloaded copies.

Moodle returns page content with its embedded files as webservice/pluginfile.php URLs,
which only work with the API token. The files themselves are downloaded as page files of
the same module, so once all downloads are done each such URL can be replaced by the path
the file was actually saved to, relative to the HTML file.
"""

import logging
import os
import re
from typing import Dict, Iterable, List, Tuple
from urllib.parse import quote, unquote, urlsplit

from moodle_dl.types import File

_ATTR_URL = re.compile(r'(\b(?:src|href)\s*=\s*)(["\'])(https?://[^"\']*?pluginfile\.php/[^"\']*)\2', re.IGNORECASE)


_PAGE_CONTENT_ITEMID = re.compile(r'(/pluginfile\.php/\d+/mod_page/content/)\d+/')


def normalize_pluginfile_url(url: str) -> str:
    """Key for matching: no query/fragment, no /webservice prefix, decoded path.

    In page content, Moodle puts the page revision where the itemid goes
    (.../mod_page/content/<revision>/file.png), while contentfiles report itemid 0.
    The page pluginfile handler ignores that number, so it is dropped here too.
    """
    parts = urlsplit(url)
    path = unquote(parts.path).replace('/webservice/pluginfile.php/', '/pluginfile.php/', 1)
    path = _PAGE_CONTENT_ITEMID.sub(r'\1', path, count=1)
    return f'{parts.netloc.lower()}{path}'


def build_url_map(files: Iterable[Tuple[int, File]]) -> Dict[Tuple[int, int, str], str]:
    """(course_id, module_id, normalized url) -> saved_to, for downloaded page files."""
    url_map = {}
    for course_id, file in files:
        if file.content_type != 'page_file' or not file.saved_to or not file.content_fileurl:
            continue
        url_map[(course_id, file.module_id, normalize_pluginfile_url(file.content_fileurl))] = file.saved_to
    return url_map


def rewrite_html(html: str, html_path: str, course_id: int, module_id: int, url_map) -> Tuple[str, int]:
    html_dir = os.path.dirname(html_path)
    count = 0

    def repl(match: re.Match) -> str:
        nonlocal count
        saved_to = url_map.get((course_id, module_id, normalize_pluginfile_url(match.group(3))))
        if saved_to is None or not os.path.isfile(saved_to):
            return match.group(0)
        rel = os.path.relpath(saved_to, html_dir).replace(os.sep, '/')
        count += 1
        return f'{match.group(1)}{match.group(2)}{quote(rel)}{match.group(2)}'

    return _ATTR_URL.sub(repl, html), count


def rewrite_file(html_file: File, course_id: int, url_map) -> int:
    path = html_file.saved_to
    try:
        with open(path, encoding='utf-8', newline='') as f:
            html = f.read()
    except (OSError, UnicodeDecodeError) as err:
        logging.warning('Could not read %s for link rewriting: %s', path, err)
        return 0

    new_html, count = rewrite_html(html, path, course_id, html_file.module_id, url_map)
    if count == 0:
        return 0

    stat = os.stat(path)
    tmp_path = path + '.tmp'
    try:
        with open(tmp_path, 'w', encoding='utf-8', newline='') as f:
            f.write(new_html)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
        os.utime(path, (stat.st_atime, stat.st_mtime))
    except OSError as err:
        logging.warning('Could not rewrite links in %s: %s', path, err)
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        return 0
    return count


def rewrite_page_links(written: List[Tuple[int, File]], known: Iterable[Tuple[int, File]]) -> int:
    """Rewrite links in the Page HTML files written in this run.

    @param written: (course_id, file) of every file finished in this run.
    @param known: (course_id, file) of files from earlier runs (database), so unchanged
                  images still resolve. Files of this run take precedence.
    """
    written = list(written)
    url_map = build_url_map(known)
    url_map.update(build_url_map(written))

    total = 0
    for course_id, file in written:
        if file.content_type == 'html' and file.module_modname.endswith('page') and file.saved_to:
            total += rewrite_file(file, course_id, url_map)
    if total:
        logging.info('Pointed %d embedded file link(s) in saved pages at their local copies', total)
    return total
