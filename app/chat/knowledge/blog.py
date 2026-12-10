"""The Emerson blog: the posts that the evidence reader can open (63 on 5 December 2026).

docs/REBUILD_PLAN.md, section 6.2. The posts come from
data/simasia/emerson_blog_corpus.txt, which
scripts/catalogue/build_emerson_simasia_corpus.py writes. Each post there starts
with "Source: <link>", then a date line such as "August 28, 2024•29 min read ★".

There is no index and no embedding. The reader reads the map of the blog
(blog_map.py, next to this file), and opens a post when the map is not enough.
"""
import re
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterable, List

CORPUS = Path(__file__).resolve().parents[3] / "data" / "simasia" / "emerson_blog_corpus.txt"

# Each post id starts with this prefix, so a saved guess shows which of its ids are posts.
POST_ID_PREFIX = "blog:"

_SOURCE = re.compile(r"^Source: (\S+)\s*$", re.MULTILINE)
_DATE_LINE = re.compile(r"^([A-Z][a-z]+ \d{1,2}, \d{4})\s*•")


@dataclass(frozen=True)
class BlogPost:
    id: str        # e.g. "blog:curl-detox-guide"
    title: str     # from the link, e.g. "curl detox guide"
    url: str
    date: str      # the date of the post, e.g. "2024-08-28"; empty when the post has none
    text: str


def parse_posts(corpus: str) -> List[BlogPost]:
    """Split the corpus into posts, each with its link and its date."""
    parts = _SOURCE.split(corpus)   # [text before the first post, link 1, post 1, link 2, post 2, ...]
    posts = []
    for url, body in zip(parts[1::2], parts[2::2]):
        slug = url.rstrip("/").rsplit("/", 1)[-1]
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        date = ""
        if lines and _DATE_LINE.match(lines[0]):
            date = datetime.strptime(_DATE_LINE.match(lines.pop(0)).group(1), "%B %d, %Y").date().isoformat()
        posts.append(BlogPost(
            id=f"{POST_ID_PREFIX}{slug}", title=slug.replace("-", " "), url=url, date=date, text="\n".join(lines),
        ))
    return posts


@lru_cache(maxsize=1)
def blog_posts() -> Dict[str, BlogPost]:
    """Every post, by its id. The file is read once for each process."""
    return {post.id: post for post in parse_posts(CORPUS.read_text(encoding="utf-8"))}


def describe_post(post: BlogPost) -> str:
    """One post as a model sees it in a list: its id, its title, its date and its length."""
    return f"- {post.id}: {post.title} ({post.date or 'no date'}, {len(post.text.split())} words)"


def post_lines(post: BlogPost) -> List[str]:
    """The lines of a post. Line n is at index n - 1. A quote is always whole lines of a post."""
    return post.text.split("\n")


def numbered_lines(post: BlogPost, numbers: Iterable[int]) -> str:
    """Lines of a post as a model reads them, each after its number, e.g. "[12] Heavy butters build up."."""
    lines = post_lines(post)
    return "\n".join(f"[{n}] {lines[n - 1]}" for n in numbers)
