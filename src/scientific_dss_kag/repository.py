"""Database-backed domains for the service (docs/design/2026-11-22-domain-evidence-service.md).

StoreRepository exposes one project's domains and visible layers through the interface domain.py consults inside
`use_repository(...)`, so `Retriever`, `EntityGraph` and the strategies load a database domain exactly as a directory.
DomainCache keeps a bounded number of built Retrievers keyed by (project, domain, corpus version, layer versions); a cached
Retriever is only ever returned after the caller has checked membership for that project.
"""
import collections
import threading

from . import domain as domain_mod
from .domain import REQUIRED_FILES, load, load_layer, load_optional, use_repository
from .store import DOMAIN_FILES, NotFound


class StoreRepository:
    def __init__(self, store, project_id):
        if not project_id:
            raise ValueError("a repository is always scoped to one project")
        self.store, self.project_id = store, project_id

    def domain_names(self):
        return [d["id"] for d in self.store.project_domains(self.project_id)]

    def load(self, domain_id, filename):
        return self.store.document(self.project_id, domain_id, filename)

    def layer_names(self):
        return self.store.layer_names(self.project_id)

    def layer_document(self, name, filename):
        if not self.store.layer_visible(name, self.project_id):
            return None
        return self.store.layer_document(name, filename)


def import_file_domain(store, project_id, name, domain_id=None, title=None, username="system", layers=None):
    """Copy a file-backed domain (built-in or under DSS_DATA_DIR) into the store under `project_id`. Returns the domain id.
    `layers` overrides the layers its domain.json declares (layers must already exist in the store)."""
    domain_id = domain_id or name
    documents = {}
    for filename in DOMAIN_FILES:
        document = load(name, filename) if filename in REQUIRED_FILES else load_optional(name, filename)
        if document is not None:
            documents[filename] = document
    if layers is not None:
        documents["domain.json"] = {**documents["domain.json"], "layers": list(layers)}
    store.create_domain(project_id, domain_id, title or documents["domain.json"].get("title") or name, username)
    for filename, document in documents.items():
        store.put_document(project_id, domain_id, filename, document)
    return domain_id


def import_file_layer(store, name, project_id=None):
    """Copy a file-backed layer (built-in and user-local parts merged) into the store. A layer holding user-local text is
    copyrighted and must be imported with a project_id; only fully redistributable layers may be shared (project_id None)."""
    merged = load_layer(name)
    if project_id is None and any(p["location"] == "user" for p in merged["parts"]):
        raise ValueError(f"layer {name} has user-local (copyrighted) text; import it into a project, not as shared")
    store.create_layer(name, project_id)
    store.put_layer_document(name, "layer.json", {"name": name, "title": merged["title"], "benchmark": merged["benchmark"]})
    store.put_layer_document(name, "corpus.json", merged["corpus"])
    store.put_layer_document(name, "entities.json", {"entities": merged["entities"], "edges": merged["edges"]})
    store.put_layer_document(name, "links.json", {"links": merged["links"]})
    return name


def _layer_version(store, name):
    """A cheap version stamp (a counter or the last update time), so a cache check never re-reads a layer's text."""
    return store.layer_version(name)


class DomainCache:
    """At most `size` built Retrievers. Keys include the corpus version and layer versions, so an edited domain rebuilds."""

    def __init__(self, store, size=4, factory=None):
        self.store, self.size = store, size
        self._factory = factory
        self._items = collections.OrderedDict()
        self._lock = threading.Lock()

    def _build(self, project_id, domain_id):
        from .retrieval import Retriever  # imported here: retrieval imports domain, which this module also imports
        with use_repository(StoreRepository(self.store, project_id)):
            return (self._factory or Retriever)(domain=domain_id)

    def get(self, project_id, domain_id):
        """The Retriever for a domain of `project_id`. The caller must already have checked the user's membership."""
        record = self.store.domain(project_id, domain_id)
        if record is None:
            raise NotFound("unknown domain")
        with use_repository(StoreRepository(self.store, project_id)):
            layer_names = domain_mod.layers_for_domain(domain_id)
        key = (project_id, domain_id, record["corpus_version"], tuple((n, _layer_version(self.store, n)) for n in layer_names))
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                return self._items[key]
        built = self._build(project_id, domain_id)
        with self._lock:
            for stale in [k for k in self._items if k[:2] == key[:2]]:
                self._items.pop(stale)
            self._items[key] = built
            while len(self._items) > self.size:
                self._items.popitem(last=False)
        return built

    def drop_project(self, project_id):
        """Forget every cached domain of a project (membership change, project deleted)."""
        with self._lock:
            for key in [k for k in self._items if k[0] == project_id]:
                self._items.pop(key)
