"""The map of the Emerson blog: what each post teaches, point by point (10 December 2026).

scripts/catalogue/build_blog_map.py writes the map,
data/simasia/emerson_blog_map.json, next to the blog copy. A model reads each
post once and lists the points that the post teaches. Each point names the
lines of the post that show it, and a few topics from TOPICS. The blog reader
reads the list of posts with their main topics, opens the points of the posts
that bear on the question, and names the points that it uses. Code copies the
words of a point's lines. A model wrote the map, so a point can be wrong, but
its quote is always the post's own words.

The topics are the first nodes of a knowledge graph of the blog: the guest's
signals, Mrs Eve's routine steps, and the traits and conditions of a guest's
hair. A later graph can link the topics, with the points as its evidence.

The map keeps a fingerprint of each post's text. When a post changes, its
points are left out until the map is built again, so a line number never
points to other words. tests/tools/retrieve_evidence/test_blog_map.py fails
when the map is older than the blog.
"""
import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Dict, List, Tuple

from app.chat.knowledge.blog import CORPUS, BlogPost, blog_posts, describe_post, post_lines
from app.chat.knowledge.routine_steps import ROUTINE_STEPS
from app.chat.models import SIGNAL_NAMES
from app.core.behaviour.limits import READER_TOPICS_PER_POST as TOPICS_PER_POST

MAP_FILE = CORPUS.parent / "emerson_blog_map.json"

# The signals that describe the hair. The other two names in SIGNAL_NAMES
# record what the guest already did, which no post teaches.
SIGNAL_TOPICS = tuple(name for name in SIGNAL_NAMES if name not in ("clarified_recently", "chelated_recently"))

# The traits and conditions of a guest's hair that the posts teach about: the
# profile and the climate. A draft for Mrs Eve.
TRAIT_TOPICS = (
    "low_porosity", "high_porosity", "mixed_porosity",
    "fine_strands", "coarse_strands", "low_density", "high_density",
    "oily_scalp", "dry_scalp", "chemically_treated", "heat_styling",
    "hard_water", "humidity", "heat_and_sun", "air_conditioning",
)

TOPICS = SIGNAL_TOPICS + tuple(ROUTINE_STEPS) + TRAIT_TOPICS


@dataclass(frozen=True)
class BlogPoint:
    id: str                    # "<post id>#<n>", e.g. "blog:curl-detox-guide#3"
    post_id: str
    point: str                 # what the post teaches, in one short sentence
    lines: Tuple[int, ...]     # the lines of the post that show it
    topics: Tuple[str, ...]    # from TOPICS


def fingerprint(text: str) -> str:
    """The SHA-256 of a post's text. The map keeps it, so code can see when a post changed."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def clean_points(raw_points: Any, line_count: int) -> List[Dict]:
    """The points of one post that fit: a point, and only lines of the post. Unknown topics are dropped.

    The map builder checks the model's points with it, and blog_map() checks the
    file with it, because a person can edit the file.
    """
    kept = []
    for raw in raw_points if isinstance(raw_points, list) else []:
        if not isinstance(raw, dict):
            continue
        point = str(raw.get("point") or "").strip()
        numbers = raw.get("lines") if isinstance(raw.get("lines"), list) else []
        if not point or not numbers or not all(isinstance(n, int) and 1 <= n <= line_count for n in numbers):
            continue
        topics = [t for t in raw.get("topics") or [] if t in TOPICS]
        kept.append({"point": point, "lines": sorted(set(numbers)), "topics": list(dict.fromkeys(topics))})
    return kept


def parse_map(raw: Dict, posts: Dict[str, BlogPost]) -> Dict[str, List[BlogPoint]]:
    """The points of each post whose text is the same as when the map was built.

    A post that changed, or that the map does not have, is left out. A post
    that teaches nothing about curl care is in the map with no points.
    """
    points: Dict[str, List[BlogPoint]] = {}
    for post_id, entry in (raw.get("posts") or {}).items():
        post = posts.get(post_id)
        if not post:
            continue   # the post is no longer on the blog
        if entry.get("fingerprint") != fingerprint(post.text):
            print(f"[Blog map] {post_id} changed after the map was built, so its points are left out.")
            continue
        cleaned = clean_points(entry.get("points"), len(post_lines(post)))
        points[post_id] = [
            BlogPoint(f"{post_id}#{n}", post_id, p["point"], tuple(p["lines"]), tuple(p["topics"]))
            for n, p in enumerate(cleaned, start=1)
        ]
    return points


@lru_cache(maxsize=1)
def blog_map() -> Dict[str, List[BlogPoint]]:
    """The points of the map, by post id. Empty before the map is built. The file is read once for each process."""
    if not MAP_FILE.exists():
        return {}
    return parse_map(json.loads(MAP_FILE.read_text(encoding="utf-8")), blog_posts())


def post_topics(points: List[BlogPoint]) -> List[str]:
    """The main topics of a post: the topics of most of its points, at most READER_TOPICS_PER_POST."""
    counts = Counter(topic for point in points for topic in point.topics)
    return [topic for topic, _ in counts.most_common(TOPICS_PER_POST)]


def post_list(posts: Dict[str, BlogPost], points: Dict[str, List[BlogPoint]]) -> str:
    """The posts as the reader sees them first: one line for each post, with the main topics of a mapped post.

    A post with no points in the map teaches nothing about curl care, so it is
    left out. A post that the map does not have shows no topics.
    """
    shown = []
    for post in posts.values():
        if post.id not in points:
            shown.append(describe_post(post))
        elif points[post.id]:
            shown.append(f"{describe_post(post)} topics: {', '.join(post_topics(points[post.id]))}")
    return "\n".join(shown)
