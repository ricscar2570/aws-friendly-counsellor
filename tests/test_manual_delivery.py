"""Automatic checks must never launch a cloud deployment."""
from pathlib import Path

import yaml


def test_delivery_is_manual_and_ci_still_runs():
    folder = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    files = sorted([*folder.glob("*.yml"), *folder.glob("*.yaml")])
    # BaseLoader keeps the GitHub key 'on' as a string.
    workflows = {p.name: yaml.load(p.read_text(), Loader=yaml.BaseLoader) for p in files}
    for name in ("deploy-dev.yml", "release-pipeline.yml", "promote-release.yml", "rollback-release.yml"):
        assert set(workflows[name]["on"]) == {"workflow_dispatch"}, name
    release = workflows["release-pipeline.yml"]["jobs"]
    assert "github.ref_type == 'tag'" in release["build"]["if"]
    assert release["deploy-staging"]["needs"] == "build"
    assert "deploy-staging" in release["deploy-production"]["needs"]
    assert set(workflows["ci.yml"]["on"]) == {"push", "pull_request"}
    for path in files:
        workflow = workflows[path.name]
        if set(workflow["on"]) == {"workflow_dispatch"}:
            continue
        assert workflow["permissions"] == {"contents": "read"}
        for step in ("configure-aws-credentials", "deploy_environment.sh", "sam deploy", "id-token: write"):
            assert step not in path.read_text(), (path, step)
