# platform-service-template

Creates the configuration repository of a team and the code repository of every application, ready for the platform pipeline.

| Folder | Becomes |
|---|---|
| `application/` | Repository with source code: pipeline, Dependabot, branch model |
| `configuration/` | Repository of a team, read by Argo CD: standard chart and checks |
| `configuration-application/` | Folder of one application in that repository: settings per environment |
| `settings/` | Branch rules set on GitHub. Changes of production, the chart and the checks need the approval of the team `platform-owners` |
| `applications/` | One description per application |

## New team, once

`python create.py team-c --publish` creates `team-c-config`. Then give the promotion app access to it.

## New application

1. The team orders infrastructure in `platform-infrastructure` and names its code repository. It may already exist, but has to be empty.
2. Describe the services in `applications/<name>.json`.
3. `python create.py applications/<name>.json --publish` fills the code repository and opens a pull request with the folder of the application in `<team>-config`.
4. By hand, once: store the key of the promotion app as `PROMOTER_PRIVATE_KEY` in the code repository.

Without `--publish` the files are only written to `out/`. When the script stops half way, for example because the connection was lost, run the same command again: it adds only what is missing. It never touches a code repository that already holds somebody's work.

`platform-workflows` has to be cloned next to this folder, because the standard chart comes from there.
