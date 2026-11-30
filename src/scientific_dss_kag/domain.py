"""Domain and knowledge-layer selection.

A domain is a directory under domains/ with a domain.json manifest plus corpus, pathway, catalog and crosswalk files.
A knowledge layer is a directory under knowledge/ with layer.json and corpus.json (entities.json and links.json optional);
the built-in copy holds redistributable text and the user-local copy under $DSS_DATA_DIR/knowledge/<name> extends it with
local text. Layers hold generalized DSS knowledge shared by every domain. Both are discovered, not listed in code.

Local mode: the domain is chosen once at server start (DSS_DOMAIN) or via the CLI, never from request input.
Service mode (docs/design/2026-11-22-domain-evidence-service.md): the query service resolves a requested domain to its
project server-side, checks membership, then loads it inside `use_repository(StoreRepository(store, project_id))`; every
function below then reads that project's database records instead of directories. Names never touch the filesystem there.
"""
import contextlib
import contextvars
import json
import os
import re
from pathlib import Path
from .resources import read_json, resource_dir

DEFAULT_DOMAIN = "vector-borne-disease"
REQUIRED_FILES = ("domain.json", "corpus.json", "catalog.json", "pathway.json", "crosswalk.json")


NAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,59}")

# The active database repository, if any (service mode). None means the file-backed behaviour below.
_REPOSITORY = contextvars.ContextVar("dss_repository", default=None)


@contextlib.contextmanager
def use_repository(repository):
    """Within the block, domains and layers come from `repository` (see repository.StoreRepository)."""
    token = _REPOSITORY.set(repository)
    try:
        yield repository
    finally:
        _REPOSITORY.reset(token)


def active_repository():
    return _REPOSITORY.get()


def user_domains_dir():
    """Where admin-created corpora live (DSS_DATA_DIR, default ./data). Never inside the package."""
    return Path(os.environ.get("DSS_DATA_DIR", "") or "data") / "domains"


def _complete(directory):
    return all(directory.joinpath(f).is_file() for f in REQUIRED_FILES)


def builtin_domains():
    base = resource_dir("domains")
    return sorted(d.name for d in base.iterdir() if d.is_dir() and _complete(d))


def user_domains():
    base = user_domains_dir()
    if not base.is_dir():
        return []
    return sorted(d.name for d in base.iterdir() if d.is_dir() and NAME_PATTERN.fullmatch(d.name) and d.name not in builtin_domains() and _complete(d))


def available_domains():
    repository = _REPOSITORY.get()
    if repository is not None:
        return sorted(repository.domain_names())
    return sorted(set(builtin_domains()) | set(user_domains()))


def is_user_domain(name):
    return _REPOSITORY.get() is None and name in user_domains()


def domain_name(value=None):
    if _REPOSITORY.get() is not None and not value:
        raise ValueError("A domain must be named explicitly in service mode")
    name = (value or os.environ.get("DSS_DOMAIN", "") or DEFAULT_DOMAIN).strip()
    # The pattern check stops path tricks before the name is used to build a resource path.
    if not NAME_PATTERN.fullmatch(name) or name not in available_domains():
        raise ValueError(f"Unknown domain; choose one of {available_domains()}")
    return name


def load(domain, filename):
    name = domain_name(domain)
    repository = _REPOSITORY.get()
    if repository is not None:
        document = repository.load(name, filename)
        if document is None:
            raise FileNotFoundError(filename)
        return document
    if is_user_domain(name):  # built-in names are checked first by user_domains(), so a user directory can never shadow one
        return json.loads(user_domains_dir().joinpath(name, filename).read_text(encoding="utf-8"))
    return read_json(f"domains/{name}/{filename}")


def benchmark_cases(domain):
    benchmark = load(domain, "domain.json").get("benchmark")
    if not benchmark:
        raise ValueError("This corpus has no benchmark; benchmarks are curated per domain")
    return read_json(f"benchmarks/{benchmark}.json")["cases"]


def load_optional(domain, filename):
    """Like load(), but None when the domain does not have the file (entities.json and links.json are optional)."""
    try:
        return load(domain, filename)
    except FileNotFoundError:
        return None


# ---------------------------------------------------------------------------------------------------------------------
# Knowledge layers (shared, generalized DSS knowledge). See docs/design/2026-11-16-dss-knowledge-layer-and-vista-answers.md.

KNOWLEDGE_DIR = "knowledge"
DOMAIN_LAYER = "domain"
LAYER_FILES = ("layer.json", "corpus.json")
LAYER_ID_PREFIXES = {"source": "dk-", "evidence": "ev-dk-", "entity": "urn:dss:"}
LAYERS_FROM_DOMAIN = object()  # sentinel: the layers domain.json declares, else every available layer


def user_layers_dir():
    return Path(os.environ.get("DSS_DATA_DIR", "") or "data") / KNOWLEDGE_DIR


def _is_layer_dir(directory):
    return directory.is_dir() and all(directory.joinpath(f).is_file() for f in LAYER_FILES)


def builtin_layers():
    base = resource_dir(KNOWLEDGE_DIR)
    if not base.is_dir():
        return []
    return sorted(d.name for d in base.iterdir() if NAME_PATTERN.fullmatch(d.name) and _is_layer_dir(d))


def user_layers():
    base = user_layers_dir()
    if not base.is_dir():
        return []
    return sorted(d.name for d in base.iterdir() if NAME_PATTERN.fullmatch(d.name) and _is_layer_dir(d))


def available_layers():
    """Unlike domains, a user-local layer with a built-in name extends it rather than being shadowed."""
    repository = _REPOSITORY.get()
    if repository is not None:
        return sorted(repository.layer_names())
    return sorted(set(builtin_layers()) | set(user_layers()))


def layer_name(value):
    name = (value or "").strip()
    if name == DOMAIN_LAYER or not NAME_PATTERN.fullmatch(name) or name not in available_layers():
        raise ValueError(f"Unknown knowledge layer; choose one of {available_layers()}")
    return name


def layer_parts(name):
    """[(location, reader)] for the parts of a layer, built-in first. reader(filename, optional=False) returns a document.
    File mode: the built-in and user-local directories that exist. Service mode: one part read from the database."""
    name = layer_name(name)
    repository = _REPOSITORY.get()
    if repository is not None:
        return [("database", lambda filename, optional=False: _required(repository.layer_document(name, filename), filename, optional))]
    return [(location, (lambda directory: lambda filename, optional=False: _read(directory, filename, optional))(directory))
            for location, directory in _layer_dirs(name)]


def _required(document, filename, optional):
    if document is None and not optional:
        raise FileNotFoundError(filename)
    return document


def _layer_dirs(name):
    parts = []
    builtin = resource_dir(KNOWLEDGE_DIR).joinpath(name)
    if _is_layer_dir(builtin):
        parts.append(("builtin", builtin))
    user = user_layers_dir() / name
    if _is_layer_dir(user):
        parts.append(("user", user))
    return parts


def _read(directory, filename, optional=False):
    target = directory.joinpath(filename)
    if optional and not target.is_file():
        return None
    return json.loads(target.read_text(encoding="utf-8"))


def _check_prefix(kind, value, where):
    prefix = LAYER_ID_PREFIXES[kind]
    if not isinstance(value, str) or not value.startswith(prefix):
        raise ValueError(f"{where}: layer {kind} IDs must start with {prefix!r}, got {value!r}")


def load_layer(name):
    """The merged records of one layer: {"name", "title", "benchmark", "parts", "corpus": {"synthetic", "sources", "evidence"},
    "entities", "edges", "links"}. Built-in and user-local parts are concatenated; IDs must be disjoint and carry the layer prefixes."""
    merged = {"name": name, "title": name, "benchmark": None, "parts": [],
              "corpus": {"synthetic": False, "sources": [], "evidence": []}, "entities": [], "edges": [], "links": []}
    seen_sources, seen_evidence, seen_entities = set(), set(), set()
    for location, read in layer_parts(name):
        manifest = read("layer.json")
        if manifest.get("name") != name:
            raise ValueError(f"layer {name}: layer.json names {manifest.get('name')!r}")
        if location == "builtin" or merged["title"] == name:
            merged["title"] = manifest.get("title") or merged["title"]
        merged["benchmark"] = manifest.get("benchmark") or merged["benchmark"]
        corpus = read("corpus.json")
        if corpus.get("synthetic"):
            merged["corpus"]["synthetic"] = True
        for source in corpus.get("sources", []):
            _check_prefix("source", source.get("id"), f"layer {name} ({location})")
            if source["id"] in seen_sources:
                raise ValueError(f"layer {name}: source {source['id']!r} appears in more than one part")
            seen_sources.add(source["id"])
            merged["corpus"]["sources"].append({**source, "layer": name})
        for evidence in corpus.get("evidence", []):
            _check_prefix("evidence", evidence.get("id"), f"layer {name} ({location})")
            if evidence["id"] in seen_evidence:
                raise ValueError(f"layer {name}: evidence {evidence['id']!r} appears in more than one part")
            seen_evidence.add(evidence["id"])
            merged["corpus"]["evidence"].append(evidence)
        extra = read("entities.json", optional=True) or {}
        for entity in extra.get("entities", []):
            _check_prefix("entity", entity.get("id"), f"layer {name} ({location})")
            if entity["id"] in seen_entities:
                raise ValueError(f"layer {name}: entity {entity['id']!r} appears in more than one part")
            seen_entities.add(entity["id"])
            merged["entities"].append(entity)
        merged["edges"].extend(extra.get("edges", []))
        merged["links"].extend((read("links.json", optional=True) or {}).get("links", []))
        merged["parts"].append({"location": location, "sources": len(corpus.get("sources", [])), "evidence": len(corpus.get("evidence", []))})
    return merged


def layers_for_domain(domain):
    """The layers a domain loads: those its domain.json declares under "layers", else every available layer."""
    declared = load(domain, "domain.json").get("layers")
    if declared is None:
        return tuple(available_layers())
    if not isinstance(declared, list) or not all(isinstance(d, str) for d in declared):
        raise ValueError(f"domain {domain}: layers must be a list of layer names")
    return tuple(layer_name(d) for d in declared)


def links_path(domain=None, layer=None):
    """Where a domain's or layer's links.json is edited by `link-review`. Built-in records resolve relative to the current
    directory (run from the repository root, as before); user-local records resolve under DSS_DATA_DIR."""
    if layer is not None:
        name = layer_name(layer)
        user = user_layers_dir() / name / "links.json"
        return user if user.is_file() else Path(KNOWLEDGE_DIR) / name / "links.json"
    name = domain_name(domain)
    if is_user_domain(name):
        return user_domains_dir() / name / "links.json"
    return Path("domains") / name / "links.json"
