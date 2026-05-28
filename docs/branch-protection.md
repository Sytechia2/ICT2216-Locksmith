# Branch Protection

Configure `main` in GitHub with these required protections before Week 5 work starts:

- Require a pull request before merging.
- Require at least 1 approving review.
- Require status checks to pass before merging.
- Require branches to be up to date before merging.
- Required checks:
  - `Pytest`
  - `Semgrep`
  - `Docker Compose`
  - `ZAP Baseline`
- Do not allow bypassing the above settings for normal team members.

Deployment secrets, SSH keys, and API tokens must live in GitHub Actions encrypted secrets. They must not be committed to workflow YAML or source files.
