"""Creates both repositories of an application from the platform standard.

create.py applications/ideas.json                 writes the files to out/
create.py applications/ideas.json --publish       also creates the repositories and sets the rules on GitHub
Files that are already in out/ stay, so code can be put there before publishing. An existing repository is never touched.
"""
import json
import pathlib
import shutil
import subprocess
import sys

HERE = pathlib.Path(__file__).parent
CHART = HERE.parent / "platform-workflows" / "chart"
ORG = "Tests-before-POC"
JAVA = {"memory": "384Mi", "live": "/actuator/health/liveness", "ready": "/actuator/health/readiness"}


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def dependabot(services):
    updates = [("github-actions", ["/"])]
    updates += [("maven", [s["path"] for s in services if s["type"] == "java"]), ("npm", [s["path"] for s in services if s["type"] == "node"]),
                ("docker", [s["path"] for s in services])]
    text = "# Dependabot: a pull request for every outdated library, base image and action.\nversion: 2\nupdates:\n"
    for system, paths in updates:
        if paths:
            folders = ", ".join('"/' + p.strip("./") + '"' for p in paths)
            text += (f"  - package-ecosystem: {system}\n    directories: [{folders}]\n    target-branch: develop\n"
                     "    schedule: { interval: weekly }\n    commit-message: { prefix: DEPS-0 }\n"
                     "    groups: { minor: { update-types: [minor, patch] } }\n")
    return text


def values(app):
    out = {"application": app["application"], "services": {}}
    for s in app["services"]:
        v = {**(JAVA if s["type"] == "java" else {}), **{k: s[k] for k in ("memory", "live", "ready", "port", "database", "env") if k in s}}
        out["services"][s["name"]] = v
    lines = ["# The same in every environment. Differences belong to envs/<env>/values.yaml.", f"application: {out['application']}", "services:"]
    for name, v in out["services"].items():
        lines.append(f"  {name}:")
        for k, x in v.items():
            if k != "env":
                lines.append(f"    {k}: {x}")
        if "env" in v:
            lines.append("    env:")
            lines += [f"      {k}: {json.dumps(x)}" for k, x in v["env"].items()]
    return "\n".join(lines) + "\n"


def render(app, out):
    names = {"@REPO@": app["repository"], "@CONFIG@": app["configuration"], "@APP@": app["application"], "@TEAM@": app["team"]}
    for kind, repo in (("application", app["repository"]), ("configuration", app["configuration"])):
        for f in filter(pathlib.Path.is_file, (HERE / kind).rglob("*")):
            text = f.read_text(encoding="utf-8")
            for a, b in names.items():
                text = text.replace(a, b)
            write(out / repo / f.relative_to(HERE / kind), text)
    services = [{k: s[k] for k in ("name", "path", "type")} for s in app["services"]]
    a, c = out / app["repository"], out / app["configuration"]
    write(a / "services.json", '{\n  "images": "%s",\n  "config": "%s",\n  "services": [\n%s\n  ]\n}\n' % (
        app["images"], app["configuration"], ",\n".join("    " + json.dumps(s) for s in services)))
    write(a / ".github/dependabot.yml", dependabot(services))
    write(c / "platform.json", json.dumps({"images": app["images"], "source": app["repository"]}, indent=2) + "\n")
    write(c / "base/values.yaml", values(app))
    shutil.copytree(CHART, c / "chart", dirs_exist_ok=True)


def gh(*args, body=None):
    r = subprocess.run(["gh", *args], input=json.dumps(body) if body is not None else None, capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise SystemExit(f"gh {' '.join(args[:4])}: {r.stderr or r.stdout}")
    return r.stdout.strip()


def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), *args], check=True)


def publish(app, out):
    login, uid = gh("api", "user", "--jq", ".login"), int(gh("api", "user", "--jq", ".id"))
    client = gh("variable", "get", "PROMOTER_CLIENT_ID", "-R", f"{ORG}/platform-infrastructure")
    for repo, about in ((app["configuration"], "What runs where"), (app["repository"], "Source code")):
        folder, full = out / repo, f"{ORG}/{repo}"
        git(folder, "init", "-q", "-b", "main")
        git(folder, "config", "user.name", login)
        git(folder, "config", "user.email", f"{uid}+{login}@users.noreply.github.com")
        git(folder, "add", "--", *sorted(p.name for p in folder.iterdir() if p.name != ".git"))
        git(folder, "commit", "-qm", f"{app['application'].upper()}-1 Initial version from the platform template")
        gh("repo", "create", full, "--public", "--description", f"{about}: {app['application']} ({app['team']})", "--source", str(folder), "--remote", "origin")
        # Settings first, so the very first run already works under the rules.
        git(folder, "push", "-q", "-u", "origin", "main")
        gh("api", "-X", "PATCH", f"repos/{full}", "--input", "-", "--silent", body={
            "delete_branch_on_merge": True, "allow_auto_merge": True,
            "security_and_analysis": {"secret_scanning": {"status": "enabled"}, "secret_scanning_push_protection": {"status": "enabled"}}})
        gh("api", "-X", "PUT", f"repos/{full}/vulnerability-alerts", "--silent")
        gh("api", "-X", "PUT", f"repos/{full}/actions/permissions/fork-pr-contributor-approval", "--silent", "-f", "approval_policy=all_external_contributors")
        rules = ["configuration-main"]
        if repo == app["repository"]:
            gh("api", "-X", "PUT", f"repos/{full}/automated-security-fixes", "--silent")
            gh("variable", "set", "PROMOTER_CLIENT_ID", "-R", full, "--body", client)
            for env in ("test", "uat", "prod"):
                gh("api", "-X", "PUT", f"repos/{full}/environments/{env}", "--input", "-", "--silent",
                   body={"reviewers": [{"type": "User", "id": uid}]} if env == "prod" else {})
            git(folder, "switch", "-qc", "develop")
            git(folder, "push", "-q", "-u", "origin", "develop")
            gh("repo", "edit", full, "--default-branch", "develop")
            rules = [f"gitflow-service-{r}" for r in ("develop", "main", "release", "tags")]
        for r in rules:
            gh("api", "-X", "POST", f"repos/{full}/rulesets", "--input", "-", "--silent", body=json.loads((HERE / f"settings/{r}.json").read_text()))
        print(f"https://github.com/{full}")


if __name__ == "__main__":
    application = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
    target = HERE / "out" / application["application"]
    render(application, target)
    if "--publish" in sys.argv:
        publish(application, target)
    else:
        print(f"Written to {target}")
