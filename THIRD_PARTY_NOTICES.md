# Third-party resources and dependencies

The five bundled PDF fonts and their notices are unchanged from the integrated application. Noto fonts are copyright The Noto Project Authors; Mukta is copyright Girish Dalvi / Ek Type. Their SIL Open Font License texts are preserved in `frontend/src/reports/assets/OFL.txt` and `Mukta-OFL.txt`; font source URLs and checksums are in `sources.json`.

Node, npm dependencies, Python dependencies, Playwright browsers, optional matching models, and Tesseract resources are downloaded during setup/use, not copied into Git. Consult their installed upstream license files. In particular, PyMuPDF advertises AGPL/commercial licensing terms; the project owner must confirm the appropriate distribution/use terms.

The company-worker English traineddata is downloaded from `tesseract-ocr/tessdata_fast` at revision `87416418657359cb625c412a48b6e1d6d41c29bd`, SHA-256 `7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2`. It matches the source installation's asset. Upstream Tesseract/tessdata licensing applies. No OCR model is replaced or retrained.

No project-wide license is assigned here without the code owners' instruction. Team/contributor authorization to publish is a separate required gate.
