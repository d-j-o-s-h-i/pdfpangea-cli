# pdf pangea CLI

One-file, offline command line tool for everyday PDF work. It is the command line companion to [pdfpangea.com](https://pdfpangea.com) — the PDF tools that run in your browser without uploading files.

- **One file**: `pdfpangea.py`, Python 3.9+
- **No network calls**: the CLI never downloads, uploads or phones home
- **Never overwrites an input**: if `-o` points at an input file, it exits with code 2
- **JSON output** for scripts and agents: `--json`

## Install

```bash
curl -fsSLO https://raw.githubusercontent.com/d-j-o-s-h-i/pdfpangea-cli/main/pdfpangea.py
# or clone the repo
git clone https://github.com/d-j-o-s-h-i/pdfpangea-cli.git
cd pdfpangea-cli
```

Install the Python packages you need:

```bash
pip install pypdf pillow reportlab
# optional: rasterising pages (pdf-to-jpg/png/gif, compress, grayscale, compare)
pip install pypdfium2
```

Check the installation:

```bash
python pdfpangea.py --check
```

SHA-256 of `pdfpangea.py` 2.2.0:
`b75348e3677dfd19b9e851fb0dfdb6339e59acad1e78571f5e89cb08a5469fec`

## Examples

```bash
python pdfpangea.py merge a.pdf b.pdf -o merged.pdf
python pdfpangea.py compress in.pdf -o small.pdf
python pdfpangea.py split in.pdf --ranges "1-2;3-5" -o parts/
python pdfpangea.py unlock-pdf locked.pdf --password geheim -o unlocked.pdf
python pdfpangea.py rotate in.pdf --angle 90 --pages 2-4 -o rotated.pdf
python pdfpangea.py resize-pdf in.pdf --size a4 -o a4.pdf
python pdfpangea.py extract-images big.pdf -o images/
python pdfpangea.py --json pdf-metadata in.pdf
```

Run `python pdfpangea.py --help` for the full command list.

## Tests

```bash
python -m unittest discover -s tests -v
```

## Scope and honesty

- The CLI covers the local file operations listed in `--help`. Some browser tools (interactive redaction, form filling, OCR, e-invoice reading/creation, tables to Excel) are browser-only.
- Rasterising commands need `pypdfium2`; without it they report which package is missing.
- The CLI is free software. If it helps you, the browser tools at [pdfpangea.com](https://pdfpangea.com) are the main project.

## Privacy

No telemetry, no analytics, no accounts, no uploads. Everything runs on your machine.

## License

MIT — see [LICENSE](LICENSE).
