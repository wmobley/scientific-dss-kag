"""Seed the service database: migrate, create a project with its first admin, import knowledge layers and file-backed domains.

Layers holding user-local (copyrighted) text are imported into the project, never as shared; fully built-in layers can be
shared with --shared-layers. Prints ids and counts only, never text. Uses DSS_DB_* (store.DatabaseSettings).

Usage:
  scripts/service_bootstrap.py --project gw-team --title "Groundwater team" --admin <tacc-username>
      [--member user:role ...] [--layer dss --layer edss] [--shared-layers] [--domain groundwater-subsidence[=domain-id] ...]
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from scientific_dss_kag.repository import import_file_domain, import_file_layer  # noqa: E402
from scientific_dss_kag.store import DatabaseSettings, PostgresStore, StoreError  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--project", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--admin", required=True)
    parser.add_argument("--member", action="append", default=[], help="username:role (admin, reviewer, member)")
    parser.add_argument("--layer", action="append", default=[])
    parser.add_argument("--shared-layers", action="store_true", help="import layers as shared (only for fully redistributable layers)")
    parser.add_argument("--domain", action="append", default=[], help="file domain name, optionally =new-id")
    args = parser.parse_args(argv)
    store = PostgresStore(DatabaseSettings.from_env())
    print("migrations applied:", store.migrate())
    if store.project(args.project) is None:
        store.create_project(args.project, args.title, args.admin)
        print(f"project {args.project} created; admin {args.admin}")
    for spec in args.member:
        username, _, role = spec.partition(":")
        store.set_member(args.project, username, role or "member", args.admin)
        print(f"member {username}: {role or 'member'}")
    for name in args.layer:
        if store.layer(name) is not None:
            print(f"layer {name} already present"); continue
        import_file_layer(store, name, project_id=None if args.shared_layers else args.project)
        print(f"layer {name} imported ({'shared' if args.shared_layers else 'project ' + args.project})")
    for spec in args.domain:
        name, _, domain_id = spec.partition("=")
        try:
            imported = import_file_domain(store, args.project, name, domain_id=domain_id or name, username=args.admin, layers=args.layer or None)
        except StoreError as exc:
            print(f"domain {spec}: {exc}"); continue
        print(f"domain {imported} imported into {args.project}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
