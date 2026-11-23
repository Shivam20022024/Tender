# TenderCrawl project structure

The core application scripts, configuration, and runtime JSON files remain in the project root intentionally. Existing scripts use root-relative paths, so moving those files would require code changes.

- `frontend/`: React/Vite frontend and Node API server
- `tools/diagnostics/`: optional portal inspection and debugging scripts
- `tools/diagnostics/output/`: saved inspection output artifacts
- `tools/legacy/`: older standalone scheduler/crawler experiments retained for reference
- `downloaded_pdfs/`: downloaded tender documents

The following unrelated standalone practice files were excluded: `1.py`, `Dict.py`, `Functions.py`, `Guess.py`, `Iris.py`, and `untitled5.py`. No application code or processing logic was edited.
