# platform-service-template

Creates the two repositories of a new application, ready for the platform pipeline.

| Folder | Becomes |
|---|---|
| `application/` | Repository with source code: pipeline, Dependabot, branch model |
| `configuration/` | Repository read by Argo CD: standard chart, settings per environment |
| `settings/` | Branch rules set on GitHub |
| `applications/` | One description per application |

## New application

1. The team orders infrastructure in `platform-infrastructure`.
2. Describe the services in `applications/<name>.json`.
3. `python create.py applications/<name>.json` writes both repositories to `out/<name>/`. Put the source code there.
4. `python create.py applications/<name>.json --publish` creates them on GitHub with all rules.
5. By hand, once: give the promotion app access to the configuration repository and store its key as `PROMOTER_PRIVATE_KEY`.

`platform-workflows` has to be cloned next to this folder, because the standard chart comes from there.
