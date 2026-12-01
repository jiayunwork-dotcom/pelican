import hashlib
import logging
import os
import pickle
import tempfile

from pelican.utils import mkdir_p

logger = logging.getLogger(__name__)

# Cachers created while a public build is active register themselves in the
# current registry (a list) so the build can defer and later flush their
# cache writes. Kept at module level on purpose: it must never be reachable
# from the settings/context objects that get pickled into content caches.
_ACTIVE_CACHER_REGISTRIES: list[list] = []


def push_cacher_registry() -> list:
    """Start collecting cachers for a new (public) build."""
    registry: list = []
    _ACTIVE_CACHER_REGISTRIES.append(registry)
    return registry


def pop_cacher_registry(registry: list) -> None:
    """Stop collecting cachers in the given registry."""
    if _ACTIVE_CACHER_REGISTRIES and _ACTIVE_CACHER_REGISTRIES[-1] is registry:
        _ACTIVE_CACHER_REGISTRIES.pop()
    elif registry in _ACTIVE_CACHER_REGISTRIES:
        _ACTIVE_CACHER_REGISTRIES.remove(registry)


def active_cacher_registry() -> list:
    """Return the registry collecting cachers of the current build."""
    if not _ACTIVE_CACHER_REGISTRIES:
        raise RuntimeError("No active cacher registry")
    return _ACTIVE_CACHER_REGISTRIES[-1]


class FileDataCacher:
    """Class that can cache data contained in files"""

    def __init__(self, settings, cache_name, caching_policy, load_policy):
        """Load the specified cache within CACHE_PATH in settings

        only if *load_policy* is True,
        May use gzip if GZIP_CACHE ins settings is True.
        Sets caching policy according to *caching_policy*.
        """
        self.settings = settings
        self._cache_path = os.path.join(self.settings["CACHE_PATH"], cache_name)
        self._cache_data_policy = caching_policy
        # When set, save_cache() only marks the cache as pending; the data
        # is written by flush_deferred_caches() once the build is known to
        # have succeeded. This is used by public builds, whose output is
        # swapped into place atomically and whose cache updates must follow
        # the same all-or-nothing rule.
        self._defer_cache_saves = False
        self._cache_save_pending = False
        if _ACTIVE_CACHER_REGISTRIES:
            _ACTIVE_CACHER_REGISTRIES[-1].append(self)
        if self.settings["GZIP_CACHE"]:
            import gzip

            self._cache_open = gzip.open
        else:
            self._cache_open = open
        if load_policy:
            try:
                with self._cache_open(self._cache_path, "rb") as fhandle:
                    self._cache = pickle.load(fhandle)
            except (OSError, UnicodeDecodeError) as err:
                logger.debug(
                    "Cannot load cache %s (this is normal on first "
                    "run). Proceeding with empty cache.\n%s",
                    self._cache_path,
                    err,
                )
                self._cache = {}
            except pickle.PickleError as err:
                logger.warning(
                    "Cannot unpickle cache %s, cache may be using "
                    "an incompatible protocol (see pelican "
                    "caching docs). "
                    "Proceeding with empty cache.\n%s",
                    self._cache_path,
                    err,
                )
                self._cache = {}
        else:
            self._cache = {}

    def cache_data(self, filename, data):
        """Cache data for given file"""
        if self._cache_data_policy:
            self._cache[filename] = data

    def get_cached_data(self, filename, default=None):
        """Get cached data for the given file

        if no data is cached, return the default object
        """
        return self._cache.get(filename, default)

    def save_cache(self):
        """Save the updated cache"""
        if self._cache_data_policy:
            if self._defer_cache_saves:
                # Public build: do not touch the shared cache until the
                # generated output has been swapped into place. The cache is
                # serialized right away, while the content objects still
                # carry their pristine parsed state; rendering later in the
                # build mutates those objects in place, and those mutations
                # must never be persisted (otherwise a public build could
                # pollute the cache a normal build relies on).
                self._cache_save_pending = True
                try:
                    self._deferred_cache_blob = pickle.dumps(self._cache)
                except (pickle.PicklingError, TypeError) as err:
                    logger.warning(
                        "Could not save cache %s\n ... %s",
                        self._cache_path,
                        err,
                    )
                    self._deferred_cache_blob = None
                return
            self._write_cache(self._cache, merge=False)

    def _write_cache(self, data, merge=True):
        """Write a cache mapping to disk, atomically.

        When ``merge`` is True (deferred public-build saves), entries another
        process may have stored for source files this run did not touch are
        preserved: the on-disk cache is re-read first and merged with the
        current data, which takes precedence for the files this run
        processed. Immediate saves keep the historical behavior and replace
        the file with the in-memory cache. The file is replaced atomically so
        a failed write cannot corrupt an existing cache.
        """
        try:
            if merge:
                merged = self._load_on_disk_cache()
                merged.update(data)
            else:
                merged = data
            directory = self.settings["CACHE_PATH"]
            mkdir_p(directory)
            fd, tmp_path = tempfile.mkstemp(
                prefix=os.path.basename(self._cache_path) + ".",
                dir=directory,
            )
            os.close(fd)
            try:
                with self._cache_open(tmp_path, "wb") as fhandle:
                    pickle.dump(merged, fhandle)
                os.replace(tmp_path, self._cache_path)
            except BaseException:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
                raise
        except (OSError, pickle.PicklingError, TypeError) as err:
            logger.warning("Could not save cache %s\n ... %s", self._cache_path, err)

    def _load_on_disk_cache(self):
        """Return the cache currently stored on disk, or an empty dict."""
        try:
            with self._cache_open(self._cache_path, "rb") as fhandle:
                data = pickle.load(fhandle)
        except FileNotFoundError:
            return {}
        except (OSError, UnicodeDecodeError, pickle.PickleError) as err:
            logger.debug(
                "Cannot merge cache %s, starting from this run's data.\n%s",
                self._cache_path,
                err,
            )
            return {}
        if not isinstance(data, dict):
            return {}
        return data

    def defer_cache_saves(self):
        """Hold back cache writes until flush_deferred_caches() is called."""
        self._defer_cache_saves = True
        self._cache_save_pending = False
        self._deferred_cache_blob = None

    def flush_deferred_caches(self):
        """Write a cache whose save was deferred, if a save was requested."""
        if (
            self._cache_data_policy
            and self._defer_cache_saves
            and self._cache_save_pending
        ):
            self._cache_save_pending = False
            blob = self._deferred_cache_blob
            self._deferred_cache_blob = None
            if blob is None:
                return
            data = pickle.loads(blob)
            # merge so entries other builds stored in the meantime survive
            self._write_cache(data, merge=True)


class FileStampDataCacher(FileDataCacher):
    """Subclass that also caches the stamp of the file"""

    def __init__(self, settings, cache_name, caching_policy, load_policy):
        """This subclass additionally sets filestamp function
        and base path for filestamping operations
        """

        super().__init__(settings, cache_name, caching_policy, load_policy)

        method = self.settings["CHECK_MODIFIED_METHOD"]
        if method == "mtime":
            self._filestamp_func = os.path.getmtime
        else:
            try:
                hash_func = getattr(hashlib, method)

                def filestamp_func(filename):
                    """return hash of file contents"""
                    with open(filename, "rb") as fhandle:
                        return hash_func(fhandle.read()).digest()

                self._filestamp_func = filestamp_func
            except AttributeError as err:
                logger.warning("Could not get hashing function\n\t%s", err)
                self._filestamp_func = None

    def cache_data(self, filename, data):
        """Cache stamp and data for the given file"""
        stamp = self._get_file_stamp(filename)
        super().cache_data(filename, (stamp, data))

    def _get_file_stamp(self, filename):
        """Check if the given file has been modified
        since the previous build.

        depending on CHECK_MODIFIED_METHOD
        a float may be returned for 'mtime',
        a hash for a function name in the hashlib module
        or an empty bytes string otherwise
        """

        try:
            return self._filestamp_func(filename)
        except (OSError, TypeError) as err:
            logger.warning("Cannot get modification stamp for %s\n\t%s", filename, err)
            return ""

    def get_cached_data(self, filename, default=None):
        """Get the cached data for the given filename
        if the file has not been modified.

        If no record exists or file has been modified, return default.
        Modification is checked by comparing the cached
        and current file stamp.
        """

        stamp, data = super().get_cached_data(filename, (None, default))
        if stamp != self._get_file_stamp(filename):
            return default
        return data
