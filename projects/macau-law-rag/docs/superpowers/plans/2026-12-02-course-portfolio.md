# Macau Law RAG Course Portfolio Plan

**Goal:** Prepare a reproducible, privacy-reviewed GitHub repository and a static portfolio page for the course checklist supplied by the owner.

**Architecture:** Keep the current Macau Law RAG code as a self-contained project folder inside the existing course code repository. Add a small, tested analysis that uses only the published corpus manifest summary and produces two PNG figures. Add the English showcase to the existing portfolio repository's `index.md`. Do not include raw snapshots, processed full legal text, private evaluation evidence or environment credentials.

**Acceptance:** A fresh environment can install the listed requirements, regenerate both charts from the checked-in summary and run the public tests. The website loads both charts and explains the research question, method, findings, limitations and prototype status. Publishing, peer feedback and personal details remain pending owner/reviewer actions.

## Task 1: Repository boundary and data statement

- Keep application code, tests, scripts, public source URLs and aggregate counts under `projects/macau-law-rag/`.
- Ignore `.env`, local raw/processed corpora, model/index caches, test output and planning evidence.
- Document source URLs and explicitly state that full-text redistribution permission is not verified.
- Scan the candidate file list before staging.

## Task 2: Tested summary analysis

- Extract the corpus version, manifest date, snapshot count, retrieval-eligible count, metadata-only count, version-record count and chain count.
- Reject summaries whose counts are invalid or inconsistent.
- Generate charts under `projects/macau-law-rag/assets/visualizations/` for retrieval eligibility and article-version evidence.
- Check that chart labels, units and findings match the summary.

## Task 3: Reproducibility documents

- Explain the research question, dataset source, permissions, method, findings and limitations in the README and dataset card.
- Give exact installation, chart-generation, test and lint commands.
- Distinguish descriptive metadata analysis from legal-effect review and formal RAG accuracy.
- Map each pasted course checklist item to a repository file, website section or human action.

## Task 4: Static portfolio

- Introduce the owner using only owner-confirmed personal facts and technical skills.
- Show project title, question, figures, findings, limitations and current status.
- Link the existing portfolio page to `projects/macau-law-rag/` and its figures. The portfolio repository already owns the Pages entry point.
- Verify mobile and desktop display, local assets and links in a browser.

## Task 5: Human review and submission

- Have a classmate review the deployed site and repository.
- Record genuine feedback and the improvement commit.
- Complete the roughly 100-word reflection based on actual experience.
- Review the original Moodle rubric, public URLs, source permissions and privacy before submission.

## Current gates

- Moodle page-only criteria were not verified because the pages required UM sign-in. This plan follows the pasted self-check checklist.
- Full legal-text reuse terms remain unverified. The candidate excludes full text and raw snapshots.
- Formal evaluation candidates remain unapproved and have no formal score.
- GitHub repository, remote, Pages URL, peer feedback and feedback-linked commit remain pending.
