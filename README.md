# Stock Manager

A staff-only stock management system for a small clothing wholesale business that keeps stock in a **warehouse** and a **shop**, sells to trade customers, and has some garments made by outside workshops. It is a Django project (one app, `inventory`) with a plain JavaScript front end.

It answers the questions a real stockroom asks every day: how many of each item are at each location, where did they go, who moved them, what is half-way through being made, and which customer orders are waiting to be picked, delivered or collected.

## Distinctiveness and complexity

### Why this project is distinct from the course projects

- **It is an internal tool, not a storefront.** There is no public site, no shopping cart, no checkout and no product browsing for customers. Every page requires a staff login, and what a person can do depends on their role.
- **It is not a social network, an auction site or an e-mail client.** The core of the project is accounting: stock is a quantity that must always be right, so most of the design is about making wrong numbers impossible.
- **The data model is about movement over time**, not content that users post. Items move between places and statuses, and every change is recorded.

### Why it is complex

1. **A transactional stock ledger.** Current stock is stored in `StockLevel` (one row per variant per location), and every change is also written to `StockMovement`, an append-only ledger. All changes go through a single function, `move_stock()` in `services.py`. It runs inside a database transaction, locks the row (`select_for_update`), updates counts with `F()` expressions so two people cannot overwrite each other, and refuses negative stock. If anything fails, neither the count nor the ledger changes. A test checks that every stock level always equals the sum of its movements.
2. **Status workflows (state machines).** Transfers, sales and production batches each move through stages, and a stage can only be reached from the right previous one:
   - Transfer: Requested → Picked → In transit → Received (or Cancelled).
   - Sale, third-party delivery: Ordered → Picked → With carrier → Delivered (or Cancelled).
   - Sale, customer pickup: Ordered → Picked → Collected (or Cancelled).
   - Production batch: each step is sent to a partner and received back, and the last step puts finished goods into stock.

   Stock only moves when goods physically move: when a transfer is dispatched and when it is received, when a sale is handed to a carrier or collected, and when a batch comes back finished. Transfer stock waits in a virtual "In transit" location, so it is never counted twice or lost. Each stage change is logged as an event with the user and time.
3. **Role permissions.** Users are Admin, Warehouse or Shop. The rules live in `services.py` next to the workflow they protect and raise `PermissionDenied`, so they cannot be skipped by calling a URL directly. They are also used to hide menu items that a role cannot use. Tests check that a shop user is refused warehouse-only steps.
4. **A JavaScript interface.** The pages use `fetch` and JSON endpoints so people do not have to reload:
   - status buttons on transfers and sales update the badge, the progress steps, the history list and the available actions in place;
   - receiving or sending a production step takes per-item quantities and validates them on the server;
   - item pickers search variants as you type;
   - forms for sales, receiving, adjusting, transfers and production grow rows dynamically (a Django formset whose management form is updated by JavaScript);
   - product and stock lists filter as you type;
   - the dashboard draws charts with Chart.js from data the server supplies.
5. **Many-sided data.** Products have colour variants with unique SKUs, stock is tracked per variant per location, sales have customers and lines, and production batches have lines, ordered steps, partners and per-step quantities sent and returned. Items on several rows of one form are totalled before stock is checked.
6. **Reporting.** `reports.py` builds the dashboard numbers: units sold per week by sale type, open orders by stage, top sellers over 30 days and low stock. These are tested.
7. **Tests.** 46 tests cover the stock engine, the workflows, permissions, multi-row forms, the dashboard numbers, the menu, and one end-to-end test of the full story (receive 100, transfer 30, sell 2, adjust -1).

## What each file contains

### Project settings (`stockproject/`)
- `settings.py` – Django settings: the `inventory` app, the custom user model, the login redirects, time zone (Europe/London) and the `navigation` context processor.
- `urls.py` – root URLs; hands everything to the app.
- `wsgi.py`, `asgi.py` – standard Django server entry points.

### The app (`inventory/`)
- `models.py` – all the data: `User` (with a role), `Product`, `Variant`, `Location`, `StockLevel`, `StockMovement`, `Transfer` with its lines and events, `Customer`, `SaleOrder` with its lines and events, and the production models (`Partner`, `ProcessStage`, `ProductionBatch`, `BatchLine`, `BatchStep`, `BatchStepLine`). It also builds the progress steps shown on order pages.
- `services.py` – the business rules: `move_stock()`, the transfer, sale and production workflows (allowed transitions, who may do each step, stock movement at the right moment), and the stock checks shared by the order forms.
- `views.py` – the pages and the JSON endpoints that the JavaScript calls.
- `forms.py` – the forms and formsets, including the item picker widget and the sale and transfer headers.
- `urls.py` – the app's URL routes.
- `reports.py` – the numbers behind the dashboard.
- `navigation.py` – the sidebar menu in one place: sections, icons, hints and which roles see each item.
- `context_processors.py` – gives every page the menu for the signed-in user.
- `admin.py` – Django admin setup (ledger-style tables are read-only there; customers, locations and partners can be edited).
- `apps.py` – app configuration.
- `tests.py` – the 46 tests.
- `management/commands/seed.py` – fills the database with sample data: 2 locations, 10 products, colour variants, opening stock, 3 users, production stages, partners, 3 customers and 24 sample sales.
- `migrations/0001_initial.py`, `0002_sale_orders.py` – the database schema.

### Templates (`inventory/templates/inventory/`)
- `layout.html` – the page frame: sidebar (a slide-out menu on phones), messages and fonts/CSS/JS includes.
- `login.html` – staff sign-in.
- `index.html` – the dashboard: number cards, charts and the low-stock table.
- `products.html`, `product_detail.html`, `add_product.html` – the product list, one product's variants and stock, and the form to add a product with its colours.
- `stock.html` – stock by location with search.
- `stock_lines.html` – the shared "header plus item rows" form used for receiving, adjusting, new transfers and new sales.
- `sales.html`, `sale_detail.html` – the sale order list (filters by status and type) and one order with its actions, carrier details and history.
- `transfers.html`, `transfer_detail.html` – the same for transfers.
- `production.html`, `production_new.html`, `production_detail.html`, `production_wip.html` – batches, creating one, running it step by step, and work in progress grouped by partner.
- `history.html` – every stock movement with filters.
- `_steps.html` – the progress-steps bar shared by sale and transfer pages.

### Static files (`inventory/static/inventory/`)
- `style.css` – the look: sidebar, cards, tables, number cards and progress steps.
- `variant_search.js` – the type-ahead item picker.
- `line_rows.js` – add and remove item rows on the shared item form.
- `add_product.js` – add colour rows on the product form.
- `production_new.js` – add and remove route steps on the new batch form.
- `stage_detail.js` – status buttons for sales and transfers (JSON requests, updates the page in place).
- `production_detail.js` – send and receive buttons for production steps, with quantity entry.
- `live_search.js`, `products.js` – search as you type on the stock and product lists.
- `clickable_rows.js` – makes whole table rows clickable.
- `dashboard.js` – draws the dashboard charts.

### Other files
- `manage.py` – Django's command-line tool.
- `requirements.txt` – Python packages (Django, asgiref, sqlparse).

## How to run

You need Python 3 and an internet connection (Bootstrap, Bootstrap Icons, Chart.js and the Inter font load from CDNs).

```bash
cd 5-stockproject
python3 -m venv venv
source venv/bin/activate          # on Windows: venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed             # sample data and demo users (safe to run again)
python manage.py runserver
```

Open http://127.0.0.1:8000/ and sign in. To run the tests: `python manage.py test`.

The database file `db.sqlite3` is not included; `migrate` creates it. To start from nothing, delete it and run `migrate` again.

## Demo logins

All three use the password `password123`.

| Username | Role | Can do |
| --- | --- | --- |
| `admin` | Admin | Everything, and the Django admin at `/admin/` |
| `warehouse_staff` | Warehouse | Picks and dispatches transfers and sales, runs production |
| `shop_staff` | Shop | Confirms transfers received, creates and collects sales, receives and adjusts stock; cannot hand goods to a carrier, dispatch transfers, or create and run production batches (it can only view them) |

Any signed-in user can view stock, products and history.

## Design choices

- **`StockLevel` plus `StockMovement`.** Keeping only a ledger would make every stock question a sum over a growing table, and keeping only a count would lose the history. Having both gives fast reads (the count) and a full audit trail (the ledger), and because both are written together in one transaction, they cannot disagree.
- **`Product` plus `Variant`.** Clothes of one design come in several colours, and each colour has its own SKU and its own stock. The product holds what is shared (name, category, wholesale price) and the variant holds what differs. All stock, sales and movements point at the variant.
- **A virtual "In transit" location.** Goods on their way sit in a location flagged `is_transit`, so nothing is ever in two places or in none, and the ledger stays balanced.
- **Stock moves when goods physically move**, not when an order is created. A sale can be cancelled before goods leave without touching stock. The stock check happens when the order is created and again at dispatch or collection.
- **Orders are separate from stock movements.** A sale order records who, what and how it is delivered. When the goods leave, one `SALE` movement per item is written, so history and stock reports work the same whether a sale came from a delivery or a pickup.
- **Rules in `services.py`, not in the views.** Transitions, permissions and stock changes live in one place and are called by the views, so they cannot be bypassed and are easy to test.
- **Plain JavaScript and Django templates**, with no front-end framework. The server stays the source of truth and the JavaScript only calls JSON endpoints and updates the page.
- **Menu in one list.** `navigation.py` defines every menu item once, with icon, hint and roles, so the sidebar and the permissions cannot drift apart.

## Limitations

- Orders do not carry prices yet, so the dashboard charts show units, not money.
- Two open orders can both pass the stock check at creation for the same last items; the second then fails at dispatch with a clear message. Stock is not reserved.
- The sidebar hides Production from shop users for convenience; the real permission checks are on the server.
- This is a development setup (`DEBUG = True`, a SQLite database, and the secret key in `settings.py`).
