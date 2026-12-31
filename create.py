"""Creates the repositories of a team and its applications from the platform standard.

create.py team-c                       configuration repository of a team, once
create.py applications/notes.json      code repository, and a folder in the configuration repository of the team
Both only write files to out/. With --publish they also work on GitHub: new repositories get their rules, a change
in an existing configuration repository becomes a pull request. A code repository with somebody's work is never touched.
Stopped half way? Run the same command again, it adds only what is missing.
"""
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).parent
CHART = HERE.parent / "platform-workflows" / "chart"
ORG = "Tests-before-POC"
OWNERS = "platform-owners"  # team that approves changes of production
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


def copy(kind, target, names):
    for f in filter(pathlib.Path.is_file, (HERE / kind).rglob("*")):
        text = f.read_text(encoding="utf-8")
        for a, b in names.items():
            text = text.replace(a, b)
        write(target / f.relative_to(HERE / kind), text)


def config_name(team):
    return f"{team}-config"


def render_team(team, target):
    copy("configuration", target, {"@CONFIG@": config_name(team), "@TEAM@": team})
    shutil.copytree(CHART, target / "chart", dirs_exist_ok=True)


def render_code(app, target):
    config = config_name(app["team"])
    copy("application", target, {"@REPO@": app["repository"], "@CONFIG@": config, "@APP@": app["application"], "@TEAM@": app["team"]})
    services = [{k: s[k] for k in ("name", "path", "type")} for s in app["services"]]
    write(target / "services.json", '{\n  "images": "%s",\n  "config": "%s",\n  "folder": "%s",\n  "services": [\n%s\n  ]\n}\n' % (
        app["images"], config, app["application"], ",\n".join("    " + json.dumps(s) for s in services)))
    write(target / ".github/dependabot.yml", dependabot(services))


def render_folder(app, target):
    copy("configuration-application", target, {})
    write(target / "platform.json", json.dumps({"images": app["images"], "source": app["repository"]}, indent=2) + "\n")
    write(target / "base/values.yaml", values(app))


def gh(*args, body=None, missing=None):
    """missing: the answer when GitHub says that there is no such thing."""
    for _ in range(4):
        r = subprocess.run(["gh", *args], input=json.dumps(body) if body is not None else None, capture_output=True, text=True, encoding="utf-8")
        if not r.returncode:
            return r.stdout.strip()
        if missing is not None and "HTTP 404" in r.stderr:
            return missing
        if "dial tcp" not in r.stderr:
            break
        time.sleep(3)  # the connection was never made, so nothing can happen twice
    raise SystemExit(f"gh {' '.join(args[:4])}: {r.stderr or r.stdout}")


def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), *args], check=True)


def commit(folder, message):
    git(folder, "config", "user.name", LOGIN)
    git(folder, "config", "user.email", f"{UID}+{LOGIN}@users.noreply.github.com")
    git(folder, "add", "--", *sorted(p.name for p in folder.iterdir() if p.name != ".git"))
    git(folder, "commit", "-qm", message)


def exists(repo):
    return gh("api", f"repos/{ORG}/{repo}", "--jq", ".name", missing="") != ""


def create(folder, repo, about, message):
    """First version straight to main, because the rules start to work right after it."""
    full = f"{ORG}/{repo}"
    if not exists(repo):
        gh("repo", "create", full, "--public", "--description", about)
    empty = gh("repo", "view", full, "--json", "isEmpty", "--jq", ".isEmpty") == "true"
    if not empty and gh("api", f"repos/{full}/commits", "--jq", ".[].commit.message").splitlines() != [message]:
        raise SystemExit(f"{full} is not empty, nothing was changed")
    if empty:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
            clone = pathlib.Path(t, repo)
            shutil.copytree(folder, clone, ignore=shutil.ignore_patterns(".git"))
            git(clone, "init", "-q", "-b", "main")
            commit(clone, message)
            git(clone, "push", "-q", f"https://github.com/{full}.git", "main")
    gh("api", "-X", "PATCH", f"repos/{full}", "--input", "-", "--silent", body={
        "description": about, "delete_branch_on_merge": True, "allow_auto_merge": True,
        "security_and_analysis": {"secret_scanning": {"status": "enabled"}, "secret_scanning_push_protection": {"status": "enabled"}}})
    gh("api", "-X", "PUT", f"repos/{full}/vulnerability-alerts", "--silent")
    gh("api", "-X", "PUT", f"repos/{full}/actions/permissions/fork-pr-contributor-approval", "--silent", "-f", "approval_policy=all_external_contributors")
    return full


def rules(full, *names):
    there = gh("api", f"repos/{full}/rulesets", "--jq", ".[].name").splitlines()
    for r in names:
        text = (HERE / f"settings/{r}.json").read_text()
        if "@OWNERS@" in text:
            gh("api", "-X", "PUT", f"orgs/{ORG}/teams/{OWNERS}/repos/{full}", "-f", "permission=push", "--silent")
            text = text.replace('"@OWNERS@"', gh("api", f"orgs/{ORG}/teams/{OWNERS}", "--jq", ".id"))
        rule = json.loads(text)
        if rule["name"] not in there:
            gh("api", "-X", "POST", f"repos/{full}/rulesets", "--input", "-", "--silent", body=rule)
    print(f"https://github.com/{full}")


def publish_team(team, folder):
    rules(create(folder, config_name(team), f"What runs where: {team}", "PLAT-12 Initial version from the platform template"), "configuration-main")


def publish_code(app, folder):
    client = gh("variable", "get", "PROMOTER_CLIENT_ID", "-R", f"{ORG}/platform-infrastructure")
    full = create(folder, app["repository"], f"Source code: {app['application']} ({app['team']})", f"{app['application'].upper()}-1 Initial version from the platform template [skip ci]")
    gh("api", "-X", "PUT", f"repos/{full}/automated-security-fixes", "--silent")
    gh("variable", "set", "PROMOTER_CLIENT_ID", "-R", full, "--body", client)
    for env in ("test", "uat", "prod"):
        gh("api", "-X", "PUT", f"repos/{full}/environments/{env}", "--input", "-", "--silent",
           body={"reviewers": [{"type": "User", "id": UID}]} if env == "prod" else {})
    if "develop" not in gh("api", f"repos/{full}/branches", "--jq", ".[].name").splitlines():
        gh("api", f"repos/{full}/git/refs", "--silent", "-f", "ref=refs/heads/develop", "-f", "sha=" + gh("api", f"repos/{full}/commits/main", "--jq", ".sha"))
    gh("repo", "edit", full, "--default-branch", "develop")
    rules(full, *(f"gitflow-service-{r}" for r in ("develop", "main", "release", "tags")))


def publish_folder(app):
    config, name = config_name(app["team"]), app["application"]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        clone = pathlib.Path(t, config)
        subprocess.run(["git", "clone", "-q", f"https://github.com/{ORG}/{config}.git", str(clone)], check=True)
        if (clone / name).exists():
            print(f"{config} already has {name}")
            return
        branch, title = f"feature/{name.upper()}-1-add-{name}", f"{name.upper()}-1 Add {name}"
        if not gh("api", f"repos/{ORG}/{config}/git/matching-refs/heads/{branch}", "--jq", ".[].ref"):
            git(clone, "switch", "-qc", branch)
            render_folder(app, clone / name)
            commit(clone, title)
            git(clone, "push", "-q", "origin", branch)
        print(gh("pr", "list", "-R", f"{ORG}/{config}", "--head", branch, "--json", "url", "--jq", ".[].url") or gh(
            "pr", "create", "-R", f"{ORG}/{config}", "--base", "main", "--head", branch, "--title", title, "--body", f"Settings of `{name}` from the platform template."))


if __name__ == "__main__":
    what, send = sys.argv[1], "--publish" in sys.argv
    if send:
        LOGIN, UID = gh("api", "user", "--jq", ".login"), int(gh("api", "user", "--jq", ".id"))
    if re.fullmatch(r"team-[a-z0-9]{1,10}", what):
        target = HERE / "out" / config_name(what)
        render_team(what, target)
        if send:
            publish_team(what, target)
    else:
        application = json.loads(pathlib.Path(what).read_text(encoding="utf-8"))
        if send and not exists(config_name(application["team"])):
            raise SystemExit(f"First run: create.py {application['team']} --publish")
        target = HERE / "out" / application["application"]
        render_code(application, target / application["repository"])
        render_folder(application, target / "configuration" / application["application"])
        if send:
            publish_code(application, target / application["repository"])
            publish_folder(application)
    print(f"Files: {target}")
