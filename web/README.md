# Web app

The pipeline in the browser: the same Python code as `hfo-pipeline`, run with [Pyodide](https://pyodide.org) (Python compiled to WebAssembly), the same result files. Nothing to install, and **the recordings never leave the computer**: the page downloads only the program, reads the files locally and saves the results locally.

## Differences from the command line

- The `.txt` files say `Data file: /data/…`: the browser does not reveal the real folder.
- An interrupted run is not resumed.
- Recordings above 10 M samples per channel are processed in pieces (command line: from 50 M); a printed value can differ in the last digit.
- For a whole archive, use the command line.

## Build and run locally

```bash
python3 web/build.py --serve                # build into web/dist/ and serve on http://localhost:8000
python3 web/build.py --self-host-pyodide    # with the Pyodide files (checked by SHA-256)
```

The page must be served over HTTP, not opened as a file. `.github/workflows/pages.yml` publishes it on GitHub Pages.

## Files

| File | Role |
|---|---|
| `static/index.html`, `static/app.js`, `static/style.css` | the page and the wizard |
| `static/worker.js` | the workers that run Pyodide and the program |
| `py/hfo_web.py` | the bridge between the page and the Python packages |
| `build.py` | builds `dist/`: the page + `python.<build>.zip` (the packages of `src/` and adichtion) |
| `test/check.mjs`, `test/page.mjs` | checks, below |

The program's zip is named after the build, so during an update a page never runs another version's program; if it does not arrive, the page asks to reload.

## Checks

```bash
cd web && npm install                                    # Pyodide for Node
node test/check.mjs FOLDER OUT [BANDS.yaml]             # the page's pipeline, in Node
node test/page.mjs DOWNLOADS FOLDER [--detector NAME] [--screenshots DIR]  # the real page, in headless Chrome
```

- `check.mjs` gives the same files as `hfo-pipeline run FOLDER -o OUT` with `detect: processing: {max_whole_samples: 10000000}` (options: the file's header).
- `page.mjs` goes through the whole wizard and saves the `.zip` (how to start Chrome and the server: the file's header). On macOS give it copies made with `cp -X`; use a fresh browser profile.

## Limits

- At most 4 GB of memory per worker: long recordings are processed in pieces, `.adicht` files read in pieces.
- Headless Chrome limits the browser's private disk to 10 GiB, unless started with `--unlimited-storage`.
