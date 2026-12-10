"""Build the map of the Emerson blog: a model reads each post once and lists what the post teaches.

Usage:
    python scripts/catalogue/build_blog_map.py --dry-run   # what it would build; no model calls
    python scripts/catalogue/build_blog_map.py --only blog:curl-detox-guide   # a trial on some posts
    python scripts/catalogue/build_blog_map.py             # the posts that are new or changed
    python scripts/catalogue/build_blog_map.py --all       # every post again

Caution: each post that the script builds is one call to BLOG_MAP_MODEL, which
costs money. Run --dry-run first.

Run the script after build_emerson_simasia_corpus.py refreshes the blog. A post
whose text did not change keeps its points, so a refresh builds only the new
and changed posts. A post whose call fails stays out of the map, and the next
run builds it. The script writes data/simasia/emerson_blog_map.json, which
app/chat/knowledge/blog_map.py reads.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Awaitable, Callable, Dict, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from app.chat.knowledge.blog import BlogPost, blog_posts, numbered_lines, post_lines  # noqa: E402
from app.chat.knowledge.blog_map import (  # noqa: E402
    MAP_FILE, SIGNAL_TOPICS, TRAIT_TOPICS, clean_points, fingerprint,
)
from app.chat.knowledge.routine_steps import ROUTINE_STEPS  # noqa: E402
from app.core.behaviour.ai_models import BLOG_MAP_EFFORT, BLOG_MAP_MODEL  # noqa: E402
from app.core.behaviour.prompts.blog_map import BLOG_MAP_PROMPT  # noqa: E402
from app.core.llm import generate_reasoning_json  # noqa: E402

# The model calls that run at the same time.
WORKERS = 4

Ask = Callable[[str], Awaitable[Dict]]


def prompt_for(post: BlogPost) -> str:
    return BLOG_MAP_PROMPT.format(
        signals=", ".join(SIGNAL_TOPICS),
        steps=", ".join(f"{name} ({step.title})" for name, step in ROUTINE_STEPS.items()),
        traits=", ".join(TRAIT_TOPICS),
        title=post.title,
        date=post.date or "no date",
        text=numbered_lines(post, range(1, len(post_lines(post)) + 1)),
    )


def to_build(posts: Dict[str, BlogPost], old: Dict[str, Dict], everything: bool, only: Sequence[str] = ()) -> list:
    """The posts that need a model call: the posts named in `only`, or new or changed posts, or every post."""
    if only:
        return [posts[post_id] for post_id in only]
    return [post for post in posts.values()
            if everything or old.get(post.id, {}).get("fingerprint") != fingerprint(post.text)]


async def build(posts: Dict[str, BlogPost], old: Dict[str, Dict], ask: Ask, everything: bool = False,
                only: Sequence[str] = ()) -> Dict:
    """The entries of the new map, by post id. A post whose call fails is left out, and its error is printed."""
    semaphore = asyncio.Semaphore(WORKERS)

    async def one(post: BlogPost):
        async with semaphore:
            try:
                answer = await ask(prompt_for(post))
            except Exception as error:
                print(f"{post.id}: the call failed ({error!r}), so the post stays out of the map", flush=True)
                return None
        raw_points = answer.get("points") if isinstance(answer, dict) else None
        points = clean_points(raw_points, len(post_lines(post)))
        dropped = len(raw_points) - len(points) if isinstance(raw_points, list) else 0
        print(f"{post.id}: {len(points)} point(s), {dropped} dropped", flush=True)
        return post.id, {"fingerprint": fingerprint(post.text), "model": BLOG_MAP_MODEL, "points": points}

    building = to_build(posts, old, everything, only)
    built = dict(entry for entry in await asyncio.gather(*(one(p) for p in building)) if entry)
    entries = {}
    for post_id, post in posts.items():
        if post_id in built:
            entries[post_id] = built[post_id]
        elif old.get(post_id, {}).get("fingerprint") == fingerprint(post.text):
            entries[post_id] = old[post_id]   # the post did not change, or its new call failed
    return entries


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--all", action="store_true", help="build every post again")
    parser.add_argument("--dry-run", action="store_true", help="say what the script would build; no model calls")
    parser.add_argument("--only", nargs="+", default=[], metavar="POST_ID", help="build only these posts")
    args = parser.parse_args()

    posts = blog_posts()
    unknown = [post_id for post_id in args.only if post_id not in posts]
    if unknown:
        sys.exit(f"These posts are not in the blog: {', '.join(unknown)}")
    old = json.loads(MAP_FILE.read_text(encoding="utf-8")).get("posts", {}) if MAP_FILE.exists() else {}
    building = to_build(posts, old, args.all, args.only)
    characters = sum(len(prompt_for(post)) for post in building)
    print(f"{len(building)} of {len(posts)} posts to build with {BLOG_MAP_MODEL} ({BLOG_MAP_EFFORT}), "
          f"{characters} characters of prompts")
    if args.dry_run or not building:
        return

    async def ask(prompt: str) -> Dict:
        return await generate_reasoning_json(prompt, model=BLOG_MAP_MODEL, effort=BLOG_MAP_EFFORT)

    entries = await build(posts, old, ask, args.all, args.only)
    MAP_FILE.write_text(json.dumps({"posts": entries}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    points = sum(len(entry["points"]) for entry in entries.values())
    print(f"Wrote {MAP_FILE.relative_to(PROJECT_ROOT)}: {len(entries)} posts, {points} points")


if __name__ == "__main__":
    asyncio.run(main())
