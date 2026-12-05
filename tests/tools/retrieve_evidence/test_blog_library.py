"""The blog library: the posts that the evidence reader can open.

app/chat/knowledge/blog.py. It reads data/simasia/emerson_blog_corpus.txt. No model is called.
"""
import unittest

from app.chat.knowledge.blog import blog_posts, contents, parse_posts

CORPUS = """Source: https://www.emersonhairandbeauty.com/blogs/news/curl-detox-guide

March 01, 2025•6 min read ★
First paragraph about buildup.

Second paragraph about detox.


Source: https://www.emersonhairandbeauty.com/blogs/news/no-date-post

A post without a date line.
"""


class BlogLibraryTests(unittest.TestCase):
    def test_each_post_keeps_its_link_and_its_date(self):
        posts = parse_posts(CORPUS)
        self.assertEqual([(p.id, p.title, p.date) for p in posts], [
            ("blog:curl-detox-guide", "curl detox guide", "2025-03-01"),
            ("blog:no-date-post", "no date post", ""),
        ])
        self.assertEqual(posts[0].url, "https://www.emersonhairandbeauty.com/blogs/news/curl-detox-guide")
        self.assertEqual(posts[0].text, "First paragraph about buildup.\nSecond paragraph about detox.")

    def test_the_reader_sees_one_line_for_each_post(self):
        listed = contents({p.id: p for p in parse_posts(CORPUS)})
        self.assertEqual(listed.splitlines(), [
            "- blog:curl-detox-guide: curl detox guide (2025-03-01, 8 words)",
            "- blog:no-date-post: no date post (no date, 6 words)",
        ])

    def test_every_post_of_the_real_blog_has_its_link_and_its_date(self):
        # The copy grows when it is refreshed, so the test checks each post, not the count.
        posts = blog_posts()
        self.assertGreaterEqual(len(posts), 63)
        self.assertTrue(all(p.date and p.url.startswith("https://") and p.text for p in posts.values()))
        self.assertIn("blog:hair-porosity-curly-hair-routine", posts)
