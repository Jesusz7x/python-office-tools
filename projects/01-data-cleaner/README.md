# CSV Data Cleaner

A dependency-free Python CLI that previews CSV quality, trims surrounding whitespace, counts blank fields, validates optional schema rules, flags possible numeric outliers without removing them, and removes exact duplicate rows in a separate output. It never overwrites the input.

## Requirements
Python 3.10+; no package installation.

## Use

```sh
python3 clean_csv.py sample.csv --output cleaned.csv --report quality.json
```

The quality summary is printed first. If an output/report is requested, the tool asks for confirmation before writing; use `--yes` for an explicit non-interactive confirmation. Without an output path, it writes no files. The reader tries UTF-8 with BOM, Windows-1252, and Latin-1. Malformed rows and ambiguous headers are rejected with an error.

Optional JSON schema example:

```json
{"columns": {
  "email": {"type": "email", "required": true},
  "quantity": {"type": "integer", "required": true, "outliers": true},
  "order_date": {"type": "date"},
  "order_id": {"type": "identifier", "pattern": "^S-[0-9]{4}$"}
}}
```

Supported types are `text`, `identifier` (requires a Python regular-expression `pattern`), `email`, `number`, `integer`, and ISO `date` in `YYYY-MM-DD` form. Numeric rules may include `min` and `max`. Outlier checks use the 1.5×IQR rule with at least four numeric values. They are warnings only; they do not change or discard data. Validation report row numbers refer to the cleaned output rows.

## Report and limits
Counts include exact duplicate rows and blank values per column. It does not infer identifier/domain rules, silently fill missing values, or guarantee spreadsheet formula safety. Only use synthetic or authorized data.

## Testing
From the repository root: `python3 -m unittest discover -s tests -v`.

## Synthetic sample
`sample.csv` contains invented product-order data and no personal information. Writing outputs asks for confirmation; use `--yes` only when the paths and effects are understood.

## License
MIT; see repository `LICENSE`.
