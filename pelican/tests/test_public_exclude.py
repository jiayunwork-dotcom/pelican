import gzip
import os
import pickle
import shutil
import subprocess
import sys
import unittest
from tempfile import mkdtemp

from pelican import Pelican, PublicBuildError, main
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
            "Title: Main\nDate: 2024-01-01\nSlug: main\n\n[go]({filename}bar.md)\n",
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


# An RST document whose title underline is too short, copied from the
# repository's parse_error fixture: docutils raises while parsing it.
PARSE_ERROR_RST = """\
Page with a parse error
#############

The underline is too short.
"""

# A markdown article missing the mandatory date metadata.
MISSING_DATE_MD = """\
Title: No Date
Slug: no-date

This article has no date.
"""

# A markdown page missing the mandatory title metadata.
MISSING_TITLE_MD = """\
Slug: no-title

This page has no title.
"""

# A markdown document that asks to be skipped, which must not count as a
# failure even in public builds.
SKIP_MD = """\
Title: Skipped
Date: 2024-01-09
Slug: skipped
Status: skip

Skip body.
"""


class TestPublicBuildFailures(PublicExcludeTestCase):
    def write_source(self, name, content):
        write_file(os.path.join(self.content_path, name), content)

    def build_expect_failure(self, **overrides):
        pelican = Pelican(settings=self.get_settings(**overrides))
        with self.assertRaises(PublicBuildError) as cm:
            mute(True)(pelican.run)()
        return cm.exception

    def test_exception_is_runtime_error(self):
        self.write_source("broken.rst", PARSE_ERROR_RST)
        err = self.build_expect_failure(PUBLIC_EXCLUDE_ARTICLES=[])
        self.assertIsInstance(err, RuntimeError)

    def test_parse_error_article_is_a_failure(self):
        self.write_source("broken.rst", PARSE_ERROR_RST)
        err = self.build_expect_failure(PUBLIC_EXCLUDE_ARTICLES=[])
        self.assertEqual(err.paths, ["broken.rst"])

    def test_repo_parse_error_fixture_is_a_failure(self):
        # use the same parse_error.rst fixture the rest of the suite uses
        fixture = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "parse_error",
            "parse_error.rst",
        )
        target = os.path.join(self.content_path, "fixture-broken.rst")
        shutil.copyfile(fixture, target)
        err = self.build_expect_failure(PUBLIC_EXCLUDE_ARTICLES=[])
        self.assertEqual(err.paths, ["fixture-broken.rst"])

    def test_missing_mandatory_metadata_is_a_failure(self):
        self.write_source("no-date.md", MISSING_DATE_MD)
        write_file(
            os.path.join(self.content_path, "pages", "no-title.md"),
            MISSING_TITLE_MD,
        )
        err = self.build_expect_failure(PUBLIC_EXCLUDE_ARTICLES=[])
        self.assertEqual(err.paths, ["no-date.md", "pages/no-title.md"])

    def test_paths_are_deduplicated_and_sorted(self):
        self.write_source("z-broken.rst", PARSE_ERROR_RST)
        self.write_source(os.path.join("sub", "a-broken.rst"), PARSE_ERROR_RST)
        self.write_source("z-broken-copy.rst", PARSE_ERROR_RST)
        err = self.build_expect_failure(PUBLIC_EXCLUDE_ARTICLES=[])
        self.assertEqual(
            err.paths,
            ["sub/a-broken.rst", "z-broken-copy.rst", "z-broken.rst"],
        )
        # the attribute always stores a sorted, de-duplicated list
        self.assertEqual(err.paths, sorted(set(err.paths)))
        self.assertNotIn("\\", "".join(err.paths))

    def test_skipped_document_is_not_a_failure(self):
        self.write_source("skipped.md", SKIP_MD)
        # a skipped document alone must not fail the public build
        self.build(PUBLIC_EXCLUDE_ARTICLES=[])
        self.assertTrue(self.output_exists("linker.html"))

    def test_excluded_unreadable_article_is_not_a_failure(self):
        # the broken article is on the exclude list: it never reaches the
        # published site, so it cannot fail the public build
        self.write_source("broken.rst", PARSE_ERROR_RST)
        self.build(PUBLIC_EXCLUDE_ARTICLES=["broken.rst"])
        self.assertTrue(self.output_exists("linker.html"))
        self.assertFalse(self.output_exists("broken.html"))

    def test_excluded_invalid_article_is_not_a_failure(self):
        self.write_source("no-date.md", MISSING_DATE_MD)
        self.build(PUBLIC_EXCLUDE_ARTICLES=["no-date.md"])
        self.assertTrue(self.output_exists("linker.html"))

    def test_empty_list_still_enforces_failures(self):
        # an empty list enables public mode, so failures still abort
        self.write_source("broken.rst", PARSE_ERROR_RST)
        err = self.build_expect_failure(PUBLIC_EXCLUDE_ARTICLES=[])
        self.assertEqual(err.paths, ["broken.rst"])

    def test_none_keeps_legacy_skip_behavior(self):
        # without the setting, an unreadable file is skipped, not fatal
        self.write_source("broken.rst", PARSE_ERROR_RST)
        pelican = Pelican(settings=self.get_settings())
        mute(True)(pelican.run)()
        self.assertTrue(self.output_exists("linker.html"))
        self.assertFalse(self.output_exists("broken.html"))

    def test_failure_aborts_before_rendering(self):
        self.write_source("broken.rst", PARSE_ERROR_RST)
        self.build_expect_failure(PUBLIC_EXCLUDE_ARTICLES=[])
        # nothing was rendered into a new output directory
        self.assertFalse(os.path.exists(self.output_path))

    def test_failure_keeps_existing_output_byte_for_byte(self):
        self.build(PUBLIC_EXCLUDE_ARTICLES=[])
        write_file(os.path.join(self.output_path, "precious.txt"), "keep these bytes")
        before = self.collect_tree(self.output_path)
        self.write_source("broken.rst", PARSE_ERROR_RST)
        self.build_expect_failure(PUBLIC_EXCLUDE_ARTICLES=[])
        self.assertEqual(before, self.collect_tree(self.output_path))

    def test_command_line_exits_nonzero_and_lists_paths_on_stderr(self):
        self.write_source("z-broken.rst", PARSE_ERROR_RST)
        self.write_source(os.path.join("sub", "a-broken.rst"), PARSE_ERROR_RST)
        settings_file = os.path.join(self.temp_path, "pelicanconf.py")
        write_file(
            settings_file,
            "SITEURL = 'https://example.com'\n"
            "TIMEZONE = 'UTC'\n"
            "PUBLIC_EXCLUDE_ARTICLES = []\n",
        )
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "pelican",
                self.content_path,
                "-s",
                settings_file,
                "-o",
                self.output_path,
                "--cache-path",
                self.cache_path,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(proc.returncode, 0)
        for path in ("sub/a-broken.rst", "z-broken.rst"):
            self.assertIn(path, proc.stderr)
        # the failing run creates neither output nor cache
        self.assertFalse(os.path.exists(self.output_path))
        self.assertFalse(os.path.exists(self.cache_path))

    @staticmethod
    def collect_tree(root):
        result = {}
        for dirpath, _, files in os.walk(root):
            for name in files:
                full = os.path.join(dirpath, name)
                with open(full, "rb") as handle:
                    result[os.path.relpath(full, root)] = handle.read()
        return result


class TestPublicBuildFailureCaching(PublicExcludeTestCase):
    def cache_overrides(self, layer, cache_path=None):
        overrides = {
            "CACHE_CONTENT": True,
            "LOAD_CONTENT_CACHE": True,
            "CONTENT_CACHING_LAYER": layer,
            "PUBLIC_EXCLUDE_ARTICLES": [],
        }
        if cache_path is not None:
            overrides["CACHE_PATH"] = cache_path
        return overrides

    def make_isolated_site(self, tag):
        """Create an independent content/output/cache triple for one layer.

        Reusing the shared fixture content across layer iterations would let
        a broken file written for one layer leak into the next one, so each
        layer gets its own directory tree.
        """
        root = os.path.join(self.temp_path, f"site-{tag}")
        content = os.path.join(root, "content")
        pages = os.path.join(content, "pages")
        os.makedirs(pages)
        write_file(os.path.join(content, "good.md"), SOLO)
        write_file(os.path.join(content, "linker.md"), LINKER)
        write_file(os.path.join(pages, "about.md"), PAGE)
        return {
            "content": content,
            "output": os.path.join(root, "output"),
            "cache": os.path.join(root, "cache"),
        }

    def isolated_settings(self, site, layer, **extra):
        return read_settings(
            path=None,
            override={
                "PATH": site["content"],
                "OUTPUT_PATH": site["output"],
                "CACHE_PATH": site["cache"],
                "SITEURL": "https://example.com",
                "TIMEZONE": "UTC",
                "DEFAULT_LANG": "en",
                **self.cache_overrides(layer),
                **extra,
            },
        )

    def test_failed_build_writes_no_cache_for_either_layer(self):
        for layer in ("reader", "generator"):
            with self.subTest(layer=layer):
                site = self.make_isolated_site(f"no-cache-{layer}")
                write_file(os.path.join(site["content"], "broken.rst"), PARSE_ERROR_RST)
                pelican = Pelican(settings=self.isolated_settings(site, layer))
                with self.assertRaises(PublicBuildError):
                    mute(True)(pelican.run)()
                self.assertFalse(os.path.exists(site["cache"]))
                self.assertFalse(os.path.exists(site["output"]))

    def test_failure_keeps_existing_cache_bytes_for_either_layer(self):
        for layer in ("reader", "generator"):
            with self.subTest(layer=layer):
                site = self.make_isolated_site(f"keep-cache-{layer}")
                # a successful public build primes the cache
                mute(True)(Pelican(settings=self.isolated_settings(site, layer)).run)()
                before = TestPublicBuildFailures.collect_tree(site["cache"])
                # a later broken build must leave the cache and output
                # untouched
                write_file(os.path.join(site["content"], "broken.rst"), PARSE_ERROR_RST)
                pelican = Pelican(settings=self.isolated_settings(site, layer))
                with self.assertRaises(PublicBuildError):
                    mute(True)(pelican.run)()
                self.assertEqual(
                    before,
                    TestPublicBuildFailures.collect_tree(site["cache"]),
                )

    def test_fixed_source_rebuilds_like_empty_cache_for_either_layer(self):
        for layer in ("reader", "generator"):
            with self.subTest(layer=layer):
                site = self.make_isolated_site(f"rebuild-{layer}")
                broken = os.path.join(site["content"], "broken.rst")
                write_file(broken, PARSE_ERROR_RST)
                pelican = Pelican(settings=self.isolated_settings(site, layer))
                with self.assertRaises(PublicBuildError):
                    mute(True)(pelican.run)()
                # fix the source and rebuild, simulating a fresh process that
                # reuses the (still empty, because the build failed) cache
                write_file(
                    broken,
                    "Fixed Title\n===========\n\n:date: 2024-02-01\n\nfixed body\n",
                )
                mute(True)(Pelican(settings=self.isolated_settings(site, layer)).run)()
                warm = TestPublicBuildFailures.collect_tree(site["output"])
                fresh = self.make_isolated_site(f"rebuild-fresh-{layer}")
                write_file(
                    os.path.join(fresh["content"], "broken.rst"),
                    "Fixed Title\n===========\n\n:date: 2024-02-01\n\nfixed body\n",
                )
                mute(True)(Pelican(settings=self.isolated_settings(fresh, layer)).run)()
                self.assertEqual(
                    warm,
                    TestPublicBuildFailures.collect_tree(fresh["output"]),
                )

    def test_public_build_preserves_normal_build_cache_entries(self):
        # normal build primes the shared cache for every source file
        normal_cache = os.path.join(self.temp_path, "shared-cache")
        normal_out = os.path.join(self.temp_path, "normal")
        self.build(
            OUTPUT_PATH=normal_out,
            CACHE_PATH=normal_cache,
            CACHE_CONTENT=True,
            LOAD_CONTENT_CACHE=True,
            CONTENT_CACHING_LAYER="generator",
        )
        # another source the public build never sees gets an entry, as if a
        # concurrent normal build had written it in the meantime
        cache_file = os.path.join(normal_cache, "ArticlesGenerator")
        self.inject_foreign_cache_entry(cache_file, "other.md")

        public_out = os.path.join(self.temp_path, "public")
        mute(True)(
            Pelican(
                settings=self.get_settings(
                    OUTPUT_PATH=public_out,
                    CACHE_PATH=normal_cache,
                    CACHE_CONTENT=True,
                    LOAD_CONTENT_CACHE=True,
                    CONTENT_CACHING_LAYER="generator",
                    PUBLIC_EXCLUDE_ARTICLES=["group-en.md"],
                )
            ).run
        )()
        entries = self.read_cache_keys(cache_file)
        self.assertIn("./other.md", entries)
        self.assertIn("./linker.md", entries)

    @staticmethod
    def read_cache_keys(cache_file):
        with gzip.open(cache_file, "rb") as handle:
            return set(pickle.load(handle).keys())

    @staticmethod
    def inject_foreign_cache_entry(cache_file, key):
        with gzip.open(cache_file, "rb") as handle:
            data = pickle.load(handle)
        data[f"./{key}"] = ("foreign-stamp", "foreign-entry")
        with gzip.open(cache_file, "wb") as handle:
            pickle.dump(data, handle)


if __name__ == "__main__":
    unittest.main()
