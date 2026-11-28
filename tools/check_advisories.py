"""Query OSV for exact public lockfile versions; no code, queries or secrets sent."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import tomllib
import urllib.request

from _evidence import source_hashes


def run():
    root = Path(__file__).resolve().parents[1]
    packages = []
    for filename, ecosystem in (("Cargo.lock", "crates.io"), ("uv.lock", "PyPI")):
        for package in tomllib.loads((root / filename).read_text())["package"]:
            source = package.get("source")
            if (ecosystem == "crates.io" and isinstance(source, str) and source.startswith("registry+")) or (
                    ecosystem == "PyPI" and isinstance(source, dict) and "registry" in source):
                packages.append(dict(ecosystem=ecosystem, name=package["name"], version=package["version"]))
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    merged = {(p["ecosystem"],p["name"],p["version"]): dict(**p, advisories=[]) for p in packages}
    pending = [(p, None) for p in packages]
    rounds = 0
    while pending:
        rounds += 1
        if rounds > 10:
            raise RuntimeError("advisory pagination budget exceeded")
        queries = [dict(package=dict(name=p["name"], ecosystem=p["ecosystem"]), version=p["version"],
                        **({"page_token": token} if token else {})) for p, token in pending]
        request = urllib.request.Request("https://api.osv.dev/v1/querybatch", data=json.dumps({"queries": queries}).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
        with opener.open(request, timeout=60) as response:
            payload = response.read(8*1024**2 + 1)
        if len(payload) > 8*1024**2:
            raise RuntimeError("advisory response budget exceeded")
        result = json.loads(payload)
        if len(result.get("results", [])) != len(pending):
            raise RuntimeError("incomplete advisory response")
        following = []
        for (package, token), value in zip(pending, result["results"]):
            if "error" in value:
                raise RuntimeError("advisory query failed")
            entries=value.get("vulns",[])
            if type(entries) is not list or any(type(v) is not dict or not isinstance(v.get("id"),str) for v in entries):
                raise RuntimeError("invalid advisory response")
            item=merged[(package["ecosystem"],package["name"],package["version"])]
            known={v["id"] for v in item["advisories"]}
            item["advisories"].extend(v for v in entries if v["id"] not in known)
            if value.get("next_page_token"):
                following.append((package, value["next_page_token"]))
        pending = following
    observations=list(merged.values())
    findings = [p for p in observations if p["advisories"]]
    return dict(successful=not findings, checked_at_utc=datetime.now(timezone.utc).isoformat(),
                service="https://api.osv.dev/v1/querybatch", packages_queried=len(packages),
                findings=findings, observations=observations, implementation_file_sha256=source_hashes(),
                method="exact Cargo.lock registry and uv.lock PyPI versions; all resolved targets; paginated OSV queries",
                limits="known published advisories at query time only; excludes local unpublished packages, unknown defects and independent auditing of bundled C/system libraries")


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--report",type=Path,required=True)
    args=parser.parse_args();report=run();args.report.write_text(json.dumps(report,indent=2)+"\n")
    print(f"Queried {report['packages_queried']} exact public package versions; packages with advisory results: {len(report['findings'])}")
    raise SystemExit(0 if report["successful"] else 1)
