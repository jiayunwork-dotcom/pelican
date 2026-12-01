import os
import shutil
import unittest
from tempfile import mkdtemp

from pelican import Pelican, main
from pelican.settings import read_settings
from pelican.tests.support import LoggedTestCase, mute

ARTICLE_EN = """\
Title: Group Article
Date: 2024-01-02
Slug: group
Lang: en

English body.
"""

ARTICLE_FR = """\
Title: Article Groupe
Date: 2024-01-02
Slug: group
Lang: fr

Corps français.
"""

ARTICLE_DE = """\
Title: Gruppenartikel
Date: 2024-01-02
Slug: group
Lang: de

Deutscher Text.
"""

SOLO = """\
Title: Solo Article
Date: 2024-01-03
Slug: solo
Lang: en

Solo body.
"""

LINKER = """\
Title: Linker
Date: 2024-01-01
Slug: linker
Lang: en
Summary: Summary [link]({filename}solo.md) here.

Link to [group]({filename}group-en.md?x=1#frag) and \
[solo]({filename}solo.md) and [french]({filename}group-fr.md).
"""

PAGE = """\
Title: About
Slug: about

Page linking to [group]({filename}../group-en.md).
"""

DRAFT = """\
Title: Secret Draft
Date: 2024-01-04
Slug: secret
Status: draft

Draft body.
"""


def write_file(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


class PublicExcludeTestCase(LoggedTestCase):
    """Base class creating a sample site in a temporary directory."""

    def setUp(self):
        super().setUp()
        self.temp_path = mkdtemp(prefix="pelican_public_exclude.")
        self.content_path = os.path.join(self.temp_path, "content")
        self.output_path = os.path.join(self.temp_path, "output")
        self.cache_path = os.path.join(self.temp_path, "cache")
        write_file(os.path.join(self.content_path, "group-en.md"), ARTICLE_EN)
        write_file(os.path.join(self.content_path, "group-fr.md"), ARTICLE_FR)
        write_file(os.path.join(self.content_path, "group-de.md"), ARTICLE_DE)
        write_file(os.path.join(self.content_path, "solo.md"), SOLO)
        write_file(os.path.join(self.content_path, "linker.md"), LINKER)
        write_file(os.path.join(self.content_path, "pages", "about.md"), PAGE)

    def tearDown(self):
        shutil.rmtree(self.temp_path)
        super().tearDown()

    def get_settings(self, **overrides):
        settings = {
            "PATH": self.content_path,
            "OUTPUT_PATH": self.output_path,
            "CACHE_PATH": self.cache_path,
            "SITEURL": "https://example.com",
            "TIMEZONE": "UTC",
            "DEFAULT_LANG": "en",
        }
        settings.update(overrides)
        return read_settings(path=None, override=settings)

    def build(self, **overrides):
        pelican = Pelican(settings=self.get_settings(**overrides))
        mute(True)(pelican.run)()
        return pelican

    def read_output(self, *parts):
        with open(os.path.join(self.output_path, *parts), encoding="utf-8") as f:
            return f.read()

    def output_exists(self, *parts):
        return os.path.exists(os.path.join(self.output_path, *parts))


class TestSettingsValidation(PublicExcludeTestCase):
    def test_default_is_none(self):
        settings = self.get_settings()
        self.assertIsNone(settings["PUBLIC_EXCLUDE_ARTICLES"])

    def test_valid_lists_are_accepted(self):
        for value in (
            [],
            ["group-en.md"],
            ["group-en.md", "group-en.md"],  # duplicates are fine
            ["gone/deleted.md"],  # missing files are fine
            ["a/b/c.md", "x-y.md"],
        ):
            settings = self.get_settings(PUBLIC_EXCLUDE_ARTICLES=list(value))
            self.assertEqual(settings["PUBLIC_EXCLUDE_ARTICLES"], list(value))

    def test_invalid_values_are_rejected(self):
        for value in (
            "group-en.md",  # not a list
            ("group-en.md",),  # tuple is not a list
            {"group-en.md": True},
            42,
            True,
            ["group-en.md", 42],  # non-string item
            [None],
            ["/absolute.md"],  # absolute path
            ["C:/absolute.md"],  # windows absolute path
            ["dir\\file.md"],  # backslash separator
            [""],  # empty path
            ["dir//file.md"],  # empty segment
            ["dir/"],  # trailing slash
            ["./group-en.md"],  # '.' segment
            ["dir/../group-en.md"],  # '..' segment
            [".."],
        ):
            with self.assertRaises(ValueError, msg=f"value {value!r} accepted"):
                self.get_settings(PUBLIC_EXCLUDE_ARTICLES=value)

    def test_invalid_value_exits_nonzero(self):
        settings_file = os.path.join(self.temp_path, "pelicanconf.py")
        write_file(
            settings_file,
            "PUBLIC_EXCLUDE_ARTICLES = 'group-en.md'\n",
        )
        with self.assertRaises(SystemExit) as cm:
            mute(True)(main)(
                [self.content_path, "-s", settings_file, "-o", self.output_path]
            )
        self.assertNotEqual(cm.exception.code, 0)
        # the output directory must not have been created
        self.assertFalse(os.path.exists(self.output_path))

    def test_command_line_public_build(self):
        settings_file = os.path.join(self.temp_path, "pelicanconf.py")
        write_file(
            settings_file,
            "SITEURL = 'https://example.com'\n"
            "TIMEZONE = 'UTC'\n"
            "PUBLIC_EXCLUDE_ARTICLES = ['group-en.md', 'gone.md', 'gone.md']\n",
        )
        # main() returns normally (exit status 0) for a successful build
        mute(True)(main)(
            [self.content_path, "-s", settings_file, "-o", self.output_path]
        )
        self.assertFalse(self.output_exists("group.html"))
        self.assertTrue(self.output_exists("group-fr.html"))


class TestPublicExcludeGeneration(PublicExcludeTestCase):
    def test_excluded_articles_generate_no_pages(self):
        self.build(PUBLIC_EXCLUDE_ARTICLES=["group-en.md", "solo.md"])
        self.assertFalse(self.output_exists("group.html"))
        self.assertFalse(self.output_exists("solo.html"))
        # the rest of the translation group is still published
        self.assertTrue(self.output_exists("group-fr.html"))
        self.assertTrue(self.output_exists("group-de.html"))
        self.assertTrue(self.output_exists("linker.html"))

    def test_excluded_articles_not_listed(self):
        self.build(PUBLIC_EXCLUDE_ARTICLES=["group-en.md", "solo.md"])
        for path in (
            "index.html",
            "archives.html",
            "category/misc.html",
            "feeds/all.atom.xml",
            "feeds/all-en.atom.xml",
            "feeds/misc.atom.xml",
        ):
            output = self.read_output(path)
            self.assertNotIn("Group Article", output, path)
            self.assertNotIn("Solo Article", output, path)
            self.assertNotIn("group.html", output, path)
            self.assertNotIn("solo.html", output, path)
        # remaining articles are still listed
        index = self.read_output("index.html")
        self.assertIn("Article Groupe", index)
        self.assertIn("Linker", index)

    def test_excluded_articles_not_in_translation_navigation(self):
        self.build(PUBLIC_EXCLUDE_ARTICLES=["group-fr.md"])
        output = self.read_output("group.html")
        self.assertNotIn("group-fr.html", output)
        # remaining translations still point to each other
        self.assertIn("group-de.html", output)

    def test_excluded_draft_generates_no_page(self):
        write_file(os.path.join(self.content_path, "secret.md"), DRAFT)
        self.build(PUBLIC_EXCLUDE_ARTICLES=["secret.md"])
        self.assertFalse(self.output_exists("drafts", "secret.html"))

    def test_links_rewritten_to_public_translation(self):
        self.build(PUBLIC_EXCLUDE_ARTICLES=["group-en.md", "solo.md"])
        output = self.read_output("linker.html")
        # default language is preferred, then language, then source path:
        # group-de.html and group-fr.html remain, German wins by language
        self.assertIn(
            '<a href="https://example.com/group-de.html">Gruppenartikel</a>',
            output,
        )
        # no replacement exists for solo.md: plain text, query/fragment gone
        self.assertIn("[未公开]", output)
        self.assertNotIn("{filename}", output)
        # links to public articles are resolved as usual
        self.assertIn('<a href="https://example.com/group-fr.html">french</a>', output)

    def test_default_lang_replacement_is_preferred(self):
        self.build(PUBLIC_EXCLUDE_ARTICLES=["group-fr.md"])
        # rewrite the linker source to point at the excluded translation
        output = self.read_output("linker.html")
        self.assertIn(
            '<a href="https://example.com/group.html">Group Article</a>',
            output,
        )

    def test_replacement_tie_break_by_source_path(self):
        # several remaining group members with the same language: the one
        # with the lexicographically first source path wins
        write_file(
            os.path.join(self.content_path, "main.md"),
            "Title: Main\nDate: 2024-01-01\nSlug: main\n\n" "[go]({filename}bar.md)\n",
        )
        write_file(
            os.path.join(self.content_path, "bar.md"),
            "Title: Bar\nDate: 2024-01-02\nSlug: foo\nLang: fr\n"
            "Save_as: bar.html\nUrl: bar.html\n",
        )
        write_file(
            os.path.join(self.content_path, "zzz.md"),
            "Title: Zed\nDate: 2024-01-02\nSlug: foo\nLang: fr\n"
            "Save_as: zzz.html\nUrl: zzz.html\n",
        )
        write_file(
            os.path.join(self.content_path, "sub", "aaa.md"),
            "Title: Ay\nDate: 2024-01-02\nSlug: foo\nLang: fr\n"
            "Save_as: aaa.html\nUrl: aaa.html\n",
        )
        self.build(PUBLIC_EXCLUDE_ARTICLES=["bar.md"])
        output = self.read_output("main.html")
        # "sub/aaa.md" sorts before "zzz.md"
        self.assertIn('<a href="https://example.com/aaa.html">Ay</a>', output)

    def test_no_translation_groups_means_no_replacement(self):
        self.build(
            PUBLIC_EXCLUDE_ARTICLES=["group-en.md"],
            ARTICLE_TRANSLATION_ID=None,
        )
        output = self.read_output("linker.html")
        self.assertIn("[未公开]", output)
        self.assertNotIn("Gruppenartikel", output)

    def test_page_links_are_rewritten(self):
        self.build(PUBLIC_EXCLUDE_ARTICLES=["group-en.md"])
        output = self.read_output("pages", "about.html")
        self.assertIn(
            '<a href="https://example.com/group-de.html">Gruppenartikel</a>',
            output,
        )

    def test_summary_links_are_rewritten(self):
        self.build(PUBLIC_EXCLUDE_ARTICLES=["solo.md"])
        output = self.read_output("index.html")
        self.assertIn("Summary [未公开] here.", output)

    def test_relative_urls(self):
        self.build(
            PUBLIC_EXCLUDE_ARTICLES=["group-en.md"],
            RELATIVE_URLS=True,
        )
        output = self.read_output("linker.html")
        self.assertIn('<a href="./group-de.html">Gruppenartikel</a>', output)
        page = self.read_output("pages", "about.html")
        self.assertIn('<a href="../group-de.html">Gruppenartikel</a>', page)

    def test_excluded_sources_not_copied_as_static_files(self):
        self.build(
            PUBLIC_EXCLUDE_ARTICLES=["group-en.md"],
            STATIC_PATHS=["."],
            STATIC_EXCLUDE_SOURCES=False,
        )
        self.assertFalse(self.output_exists("group-en.md"))
        # other sources are copied as requested
        self.assertTrue(self.output_exists("linker.md"))

    def test_empty_list_behaves_like_normal_build(self):
        self.build(PUBLIC_EXCLUDE_ARTICLES=[])
        self.assertTrue(self.output_exists("group.html"))
        self.assertTrue(self.output_exists("solo.html"))
        output = self.read_output("linker.html")
        self.assertIn(
            '<a href="https://example.com/group.html?x=1#frag">group</a>',
            output,
        )

    def test_none_preserves_output_directory_behavior(self):
        # without the setting, stale files are kept (original behavior)
        self.build()
        write_file(os.path.join(self.output_path, "stale.txt"), "stale")
        self.build()
        self.assertTrue(self.output_exists("stale.txt"))


class TestPublicExcludeOutput(PublicExcludeTestCase):
    def test_stale_files_disappear_after_successful_build(self):
        self.build(PUBLIC_EXCLUDE_ARTICLES=[])
        self.assertTrue(self.output_exists("group.html"))
        write_file(os.path.join(self.output_path, "leftover.txt"), "old")
        self.build(PUBLIC_EXCLUDE_ARTICLES=["group-en.md"])
        self.assertFalse(self.output_exists("group.html"))
        self.assertFalse(self.output_exists("leftover.txt"))
        self.assertTrue(self.output_exists("group-fr.html"))

    def test_output_retention_is_honored(self):
        self.build(PUBLIC_EXCLUDE_ARTICLES=[], OUTPUT_RETENTION=["keep"])
        keep = os.path.join(self.output_path, "keep")
        os.makedirs(keep)
        write_file(os.path.join(keep, "data.txt"), "data")
        self.build(PUBLIC_EXCLUDE_ARTICLES=["group-en.md"], OUTPUT_RETENTION=["keep"])
        self.assertTrue(os.path.exists(os.path.join(keep, "data.txt")))
        self.assertFalse(self.output_exists("group.html"))

    def test_failed_build_keeps_existing_output(self):
        self.build(PUBLIC_EXCLUDE_ARTICLES=[])
        write_file(os.path.join(self.output_path, "precious.txt"), "keep me")
        # introduce two articles that write to the same output file
        write_file(
            os.path.join(self.content_path, "dup1.md"),
            "Title: Dup1\nDate: 2024-01-05\nSlug: dup\n",
        )
        write_file(
            os.path.join(self.content_path, "dup2.md"),
            "Title: Dup2\nDate: 2024-01-06\nSlug: dup\n",
        )
        pelican = Pelican(settings=self.get_settings(PUBLIC_EXCLUDE_ARTICLES=[]))
        # the writer raises a RuntimeError when two articles share a save_as
        with self.assertRaises(RuntimeError):
            mute(True)(pelican.run)()
        self.assertTrue(self.output_exists("precious.txt"))
        self.assertTrue(self.output_exists("group.html"))
        self.assertFalse(self.output_exists("dup.html"))
        # no staging directories are left behind
        leftovers = [
            name
            for name in os.listdir(self.temp_path)
            if name.startswith((".pelican-public-", ".pelican-backup-"))
        ]
        self.assertEqual(leftovers, [])


class TestPublicExcludeCaching(PublicExcludeTestCase):
    def get_cache_settings(self, layer, excludes=None):
        settings = {
            "CACHE_CONTENT": True,
            "LOAD_CONTENT_CACHE": True,
            "CONTENT_CACHING_LAYER": layer,
        }
        if excludes is not None:
            settings["PUBLIC_EXCLUDE_ARTICLES"] = excludes
        return settings

    def collect_output(self, path):
        result = {}
        for root, _, files in os.walk(path):
            for name in files:
                full = os.path.join(root, name)
                with open(full, "rb") as f:
                    result[os.path.relpath(full, path)] = f.read()
        return result

    def check_layer(self, layer):
        excludes = ["group-en.md", "solo.md"]
        # internal build writes the shared cache
        self.build(**self.get_cache_settings(layer))
        internal_output = self.collect_output(self.output_path)

        # public build over the warm cache, into another output directory
        public_path = os.path.join(self.temp_path, "public")
        settings = self.get_settings(
            OUTPUT_PATH=public_path,
            **self.get_cache_settings(layer, excludes),
        )
        mute(True)(Pelican(settings=settings).run)()
        public_output = self.collect_output(public_path)

        # the same public build with an empty cache must produce
        # exactly the same output
        fresh_path = os.path.join(self.temp_path, "public-fresh")
        settings = self.get_settings(
            OUTPUT_PATH=fresh_path,
            CACHE_PATH=os.path.join(self.temp_path, "empty-cache"),
            **self.get_cache_settings(layer, excludes),
        )
        mute(True)(Pelican(settings=settings).run)()
        self.assertEqual(public_output, self.collect_output(fresh_path))

        # the public output must not contain the excluded articles
        self.assertNotIn("group.html", public_output)
        self.assertNotIn("solo.html", public_output)
        linker = public_output["linker.html"].decode("utf-8")
        self.assertIn("Gruppenartikel", linker)
        self.assertIn("[未公开]", linker)

        # the internal build reading the shared cache back must be
        # identical to the first internal build (full content)
        second_path = os.path.join(self.temp_path, "internal-again")
        settings = self.get_settings(
            OUTPUT_PATH=second_path, **self.get_cache_settings(layer)
        )
        mute(True)(Pelican(settings=settings).run)()
        self.assertEqual(internal_output, self.collect_output(second_path))

    def test_generator_layer_caching(self):
        self.check_layer("generator")

    def test_reader_layer_caching(self):
        self.check_layer("reader")

    def test_unchanged_files_hit_the_cache(self):
        import pelican.readers

        excludes = ["group-en.md"]
        original = pelican.readers.MarkdownReader.read
        for layer in ("reader", "generator"):
            # prime the cache with an internal build
            self.build(**self.get_cache_settings(layer))
            reads = []

            def counting_read(reader, source_path, _reads=reads):
                _reads.append(source_path)
                return original(reader, source_path)

            try:
                pelican.readers.MarkdownReader.read = counting_read
                settings = self.get_settings(
                    OUTPUT_PATH=os.path.join(self.temp_path, "cached-public"),
                    **self.get_cache_settings(layer, excludes),
                )
                mute(True)(Pelican(settings=settings).run)()
            finally:
                pelican.readers.MarkdownReader.read = original
            self.assertEqual(reads, [], f"files were re-read with a warm {layer} cache")


if __name__ == "__main__":
    unittest.main()
