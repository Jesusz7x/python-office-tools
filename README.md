# Python Office Tools

Small local-first utilities for CSV quality checks, safe file operations, list reconciliation, and job application tracking. Python standard library only; synthetic examples, no cloud services.

[Browser demo](https://jacobo-digital-lab-jesusz7x.vercel.app/demo/python-office-tools/) · [Portfolio](https://jacobo-digital-lab-jesusz7x.vercel.app/)

This repository collects the standalone office utilities. See [REMOTECAREER-LAB](https://github.com/Jesusz7x/REMOTECAREER-LAB) for the wider workspace, including the sales dashboard, task API and QA lab.

## Requirements and tests

Python 3.10+. Run `python3 -m unittest discover -s tests -v`.

## Tools

- `projects/01-data-cleaner/clean_csv.py`: inspect/validate CSV and save a separate cleaned copy/report.
- `tools/automation_toolkit.py`: preview-first organize/rename, duplicate hashes, folder reports, safe flat CSV/JSON conversion.
- `tools/csv_reconcile.py`: compare two files using a unique record key.
- `tools/job_tracker/tracker.py`: local SQLite application tracking and validated CSV import/export.

See each CLI's `--help` and the included project READMEs. Destructive deletes are not performed. Review previews and test on copies of files.

## Privacy

The published snapshot includes no SQLite databases, user application history, resumes, or credentials. The tracker creates local data only when run.

MIT license.

---

# Herramientas de oficina en Python

Utilidades locales para revisar CSV, organizar archivos con vista previa, conciliar listas y llevar un registro de candidaturas. Solo biblioteca estándar de Python, ejemplos sintéticos y sin servicios en la nube.

Requisitos: Python 3.10+. Pruebas: `python3 -m unittest discover -s tests -v`. Incluye `projects/01-data-cleaner/clean_csv.py`, `tools/automation_toolkit.py`, `tools/csv_reconcile.py` y `tools/job_tracker/tracker.py`. Revisa la vista previa y prueba con copias; no se eliminan archivos automáticamente.

Esta copia no contiene bases SQLite, historial personal de candidaturas, CV ni credenciales. Licencia MIT.
