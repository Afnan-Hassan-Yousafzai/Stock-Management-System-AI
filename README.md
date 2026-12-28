# Stock Management · Document-assisted reconciliation

**Python · Flask · SQLite · Document processing**

A Flask application for reviewing stock movements, matching payment records and preparing invoices. The useful starting point is a single transaction. Follow a sale from data entry through review to its invoice.

## Workflow

```mermaid
flowchart TD
    A[Sale entry] --> B[Flask handlers]
    C[Document upload] --> D[Extract candidate fields]
    D --> E[Review and match]
    E --> B
    B --> F[SQLite records]
    F --> G[Invoices and reports]
    F --> H[Reconciliation]
```

| Component | Responsibility |
| --- | --- |
| [app.py](app.py) | Login, dashboards, user management, sale processing and reconciliation |
| [database.py](database.py) | Database initialization and operations |
| [logic.py](logic.py) | Confidence and matching logic |
| [ai_engine.py](ai_engine.py) | Document conversion and calls to the Anthropic client |
| [templates](templates/) | Review screens, invoices and operator views |

## Prepare an isolated development environment

Use a fresh virtual environment, a disposable database and synthetic documents. PDF conversion requires Poppler. Check the dependency list against the imports before starting.

```sh
python -m venv .venv
# Activate .venv in your shell.
python -m pip install -r requirements.txt
python -m pip install anthropic Pillow pdf2image
```

The app initializes `database.db` near the source. The dependency file lists a different AI provider from the imported client. Verify provider configuration and use a clean local configuration before starting.

Run `python -m flask --app app run --host 127.0.0.1` only after reviewing account and service configuration. Keep debug mode off for any shared environment. Document extraction can send content to an external provider. Never use real bank statements for a demo.

## Acceptance checks

1. Enter a synthetic sale and compare quantities, unit costs and totals with the invoice.
2. Review one exact match and an ambiguous match. Confirm the operator can identify discrepancies.
3. Repeat an import in an isolated database and check for duplicate records.
4. Compare the monthly report with the underlying sales. Include a month with no activity.

Treat extracted values as suggestions. Verify the original document before finalizing records.

## Credits and license

[Afnan Hassan](https://github.com/Afnan-Hassan-Yousafzai) · [MIT License](LICENSE)

Include the copyright and permission notice in copies or substantial portions of the software. Third-party assets and dependencies retain their own terms.
