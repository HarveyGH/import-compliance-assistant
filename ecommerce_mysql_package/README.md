# MySQL E-Commerce Test Database for Gemma 4 AI Testing

## Files in this package

| File | Purpose |
|------|---------|
| `01_create_schema.sql` | Creates the `ecommerce_ai_test` database and 4 tables |
| `02_seed_products.sql` | Inserts 40 products across 8 categories |
| `03_generate_data.py` | Python script that generates `04_customers_orders.sql` |
| `04_customers_orders.sql` | Auto-generated: 500 customers + ~1 000 orders |
| `05_sample_ai_queries.sql` | 8 ready-made queries to test your AI model |

---

## Step 1 — Install MySQL on Windows

1. Download **MySQL Installer** from https://dev.mysql.com/downloads/installer/
2. Run the installer → choose **Developer Default**
3. During setup, set a root password — **write it down**
4. Finish the install; MySQL 8.x will start as a Windows service automatically

---

## Step 2 — Generate the data

Open **Command Prompt** or **PowerShell** in this folder:

```powershell
python 03_generate_data.py
```

This creates `04_customers_orders.sql` (~2-3 MB).

> Requires Python 3.8+. Download from https://python.org if needed.

---

## Step 3 — Load the database

Open **MySQL Command Line Client** (installed with MySQL) or run:

```powershell
mysql -u root -p < 01_create_schema.sql
mysql -u root -p < 02_seed_products.sql
mysql -u root -p < 04_customers_orders.sql
```

Or paste each file into **MySQL Workbench** and execute.

---

## Step 4 — Verify the data

```sql
USE ecommerce_ai_test;
SELECT COUNT(*) FROM customers;   -- should be 500
SELECT COUNT(*) FROM orders;      -- should be ~850–1050
SELECT COUNT(*) FROM order_items; -- should be ~1500–2500
SELECT COUNT(*) FROM products;    -- should be 40
```

---

## Step 5 — Connect Gemma 4 (local) via Ollama

Ollama is the easiest way to run Gemma 4 locally on Windows.

1. Install Ollama: https://ollama.com/download/windows
2. Pull the model:
   ```powershell
   ollama pull gemma3:4b
   ```
3. Start the server:
   ```powershell
   ollama serve
   ```

### Option A — Text-to-SQL via Ollama API

Send natural-language questions about the database. Example Python snippet:

```python
import requests, json

schema_context = """
Tables: customers(customer_id, first_name, last_name, email, country_code,
country_name, city, currency_code, preferred_lang, registration_ts),
products(product_id, sku, name, category, base_price_usd, is_digital),
orders(order_id, customer_id, order_status, currency_code, total_usd,
       payment_method, created_at, shipping_country),
order_items(item_id, order_id, product_id, quantity, unit_price_usd,
            line_total_usd, discount_pct)
Database: MySQL 8 called ecommerce_ai_test
"""

def ask(question):
    prompt = f"""You are a SQL expert. Given this schema:
{schema_context}
Write a valid MySQL query to answer: {question}
Return ONLY the SQL, no explanation."""
    r = requests.post("http://localhost:11434/api/generate",
        json={"model":"gemma3:4b","prompt":prompt,"stream":False})
    return r.json()["response"]

print(ask("Which country has the highest average order value?"))
```

### Option B — Direct prompt testing

Use the sample queries in `05_sample_ai_queries.sql` as ground-truth answers,
then ask Gemma 4 to reproduce them from plain English questions.

---

## Database schema overview

```
customers ──< orders ──< order_items >── products
```

- **customers**: 500 rows, 30 countries, multi-currency, multi-language
- **products**: 40 rows, 8 categories (Electronics, Clothing, Books, etc.)
- **orders**: ~1 000 rows, 6 statuses, 6 payment methods
- **order_items**: ~2 000 rows, line-level pricing with discounts

---

## Tips for AI model testing

| Test scenario | What to measure |
|---------------|----------------|
| Simple aggregation (total revenue) | SQL correctness |
| Multi-table joins | JOIN syntax accuracy |
| Currency/multi-language awareness | Context understanding |
| Ambiguous questions | Clarification vs. assumption |
| Trend analysis (monthly) | DATE_FORMAT usage |
| Cross-sell / co-purchase | Self-join reasoning |
