#!/usr/bin/env python3
"""
generate_data.py
Generates INSERT statements for 500 international customers + ~1 000 orders
with realistic distributions. Run once; outputs to  04_customers_orders.sql
"""

import random, datetime, os, hashlib

random.seed(42)
out_path = os.path.join(os.path.dirname(__file__), "04_customers_orders.sql")

# ── Country catalogue (30 countries, realistic e-commerce mix) ──────────────
COUNTRIES = [
    # code, name, currency, lang, tax_rate, popular_payment
    ("US","United States","USD","en",0.08,"credit_card"),
    ("GB","United Kingdom","GBP","en",0.20,"credit_card"),
    ("DE","Germany","EUR","de",0.19,"bank_transfer"),
    ("FR","France","EUR","fr",0.20,"credit_card"),
    ("JP","Japan","JPY","ja",0.10,"credit_card"),
    ("CA","Canada","CAD","en",0.13,"credit_card"),
    ("AU","Australia","AUD","en",0.10,"credit_card"),
    ("BR","Brazil","BRL","pt",0.17,"credit_card"),
    ("MX","Mexico","MXN","es",0.16,"credit_card"),
    ("IN","India","INR","hi",0.18,"credit_card"),
    ("CN","China","CNY","zh",0.13,"credit_card"),
    ("KR","South Korea","KRW","ko",0.10,"credit_card"),
    ("NL","Netherlands","EUR","nl",0.21,"bank_transfer"),
    ("SE","Sweden","SEK","sv",0.25,"bank_transfer"),
    ("NO","Norway","NOK","no",0.25,"bank_transfer"),
    ("CH","Switzerland","CHF","de",0.077,"bank_transfer"),
    ("ES","Spain","EUR","es",0.21,"credit_card"),
    ("IT","Italy","EUR","it",0.22,"bank_transfer"),
    ("PL","Poland","PLN","pl",0.23,"bank_transfer"),
    ("SG","Singapore","SGD","en",0.09,"credit_card"),
    ("NZ","New Zealand","NZD","en",0.15,"credit_card"),
    ("ZA","South Africa","ZAR","en",0.15,"credit_card"),
    ("NG","Nigeria","NGN","en",0.075,"bank_transfer"),
    ("EG","Egypt","EGP","ar",0.14,"cash_on_delivery"),
    ("AE","United Arab Emirates","AED","ar",0.05,"credit_card"),
    ("SA","Saudi Arabia","SAR","ar",0.15,"credit_card"),
    ("TR","Turkey","TRY","tr",0.18,"credit_card"),
    ("TH","Thailand","THB","th",0.07,"credit_card"),
    ("ID","Indonesia","IDR","id",0.11,"credit_card"),
    ("PH","Philippines","PHP","tl",0.12,"cash_on_delivery"),
]

# approximate USD exchange rates (static for determinism)
FX = {
    "USD":1.0,"GBP":0.79,"EUR":0.92,"JPY":149.5,"CAD":1.36,
    "AUD":1.55,"BRL":4.97,"MXN":17.1,"INR":83.1,"CNY":7.24,
    "KRW":1335,"SEK":10.42,"NOK":10.55,"CHF":0.89,"PLN":4.01,
    "SGD":1.34,"NZD":1.63,"ZAR":18.7,"NGN":1450,"EGP":30.9,
    "AED":3.67,"SAR":3.75,"TRY":30.8,"THB":35.2,"IDR":15600,
    "PHP":56.4,
}

FIRST_NAMES = [
    "Luca","Emma","Mohammed","Sofia","Hiroshi","Priya","James","Mei",
    "Carlos","Aisha","Pierre","Yuki","Anna","Kwame","Elena","Diego",
    "Fatima","Oliver","Chloe","Ravi","Sara","Tomás","Nadia","Wei",
    "Emily","Ibrahim","Julia","Sven","Amara","Luis","Hannah","Chen",
    "Isabella","Arjun","Alice","Yuki","Laura","David","Nina","Omar",
    "Maria","Tariq","Chiara","Park","Grace","Elias","Leila","Ryan",
    "Zoe","Ahmad","Camille","Lars","Ingrid","Felipe","Aiko","Marco",
    "Valentina","Kai","Lily","Femi","Hana","Andrei","Rosa","Leon",
]
LAST_NAMES = [
    "Smith","Müller","García","Tanaka","Patel","Nguyen","Kim","Silva",
    "Rossi","Kowalski","Johansson","Brown","Chen","Martin","Okafor",
    "López","Nakamura","Fischer","Petit","Yamamoto","Santos","Weber",
    "Ivanova","Andersen","Dubois","Ferreira","Wilson","Park","Bakr",
    "Ricci","Hernandez","Eriksson","Zhang","Hamid","Moreau","Suzuki",
]
CITIES = {
    "US":["New York","Los Angeles","Chicago","Houston","Phoenix"],
    "GB":["London","Manchester","Birmingham","Leeds","Glasgow"],
    "DE":["Berlin","Munich","Hamburg","Frankfurt","Cologne"],
    "FR":["Paris","Lyon","Marseille","Toulouse","Nice"],
    "JP":["Tokyo","Osaka","Yokohama","Nagoya","Sapporo"],
    "CA":["Toronto","Vancouver","Montreal","Calgary","Ottawa"],
    "AU":["Sydney","Melbourne","Brisbane","Perth","Adelaide"],
    "BR":["São Paulo","Rio de Janeiro","Brasília","Fortaleza","Belo Horizonte"],
    "MX":["Mexico City","Guadalajara","Monterrey","Puebla","Tijuana"],
    "IN":["Mumbai","Delhi","Bangalore","Chennai","Hyderabad"],
    "CN":["Shanghai","Beijing","Shenzhen","Guangzhou","Chengdu"],
    "KR":["Seoul","Busan","Incheon","Daegu","Daejeon"],
    "NL":["Amsterdam","Rotterdam","The Hague","Utrecht","Eindhoven"],
    "SE":["Stockholm","Gothenburg","Malmö","Uppsala","Västerås"],
    "SG":["Singapore"],
}

PRODUCT_IDS = list(range(1, 41))   # 40 products seeded above

def esc(s):
    return s.replace("'","''")

def fake_email(first, last, domain_seed):
    domains = ["gmail.com","yahoo.com","outlook.com","icloud.com",
               "proton.me","hotmail.com","live.com","me.com"]
    d = domains[domain_seed % len(domains)]
    tag = f"{first.lower()}.{last.lower()}{random.randint(1,999)}"
    return f"{tag}@{d}"

def rand_date(start_days_ago, end_days_ago):
    base = datetime.datetime(2023, 1, 1)
    d = base + datetime.timedelta(
        days=random.randint(0, 730 - end_days_ago),
        hours=random.randint(0,23),
        minutes=random.randint(0,59)
    )
    return d.strftime("%Y-%m-%d %H:%M:%S")

lines = ["USE ecommerce_ai_test;", "",
         "-- ── 500 Customers ──────────────────────────────────────────────", ""]

customers = []
for i in range(1, 501):
    ctry = random.choices(COUNTRIES, weights=[
        20,10,8,7,6,5,5,4,4,4,4,3,3,3,2,2,3,3,3,3,2,2,1,1,2,2,2,2,2,1
    ])[0]
    code,cname,curr,lang,tax,pay = ctry
    first = random.choice(FIRST_NAMES)
    last  = random.choice(LAST_NAMES)
    email = fake_email(first, last, i)
    city  = random.choice(CITIES.get(code, ["Capital City"]))
    postal = f"{random.randint(10000,99999)}"
    reg_ts = rand_date(730, 0)
    last_login = rand_date(30, 0)
    customers.append({
        "id":i, "first":first, "last":last, "email":email,
        "country":code, "cname":cname, "city":city, "postal":postal,
        "curr":curr, "lang":lang, "tax":tax, "pay":pay,
        "reg_ts":reg_ts, "last_login":last_login,
    })
    lines.append(
        f"INSERT INTO customers "
        f"(first_name,last_name,email,country_code,country_name,city,postal_code,"
        f"currency_code,preferred_lang,registration_ts,last_login_ts) VALUES "
        f"('{esc(first)}','{esc(last)}','{esc(email)}','{code}','{esc(cname)}',"
        f"'{esc(city)}','{postal}','{curr}','{lang}','{reg_ts}','{last_login}');"
    )

lines += ["", "-- ── ~1 000 Orders + Items ──────────────────────────────────────", ""]

order_count = 0
for cust in customers:
    num_orders = random.choices([0,1,2,3,4,5],[0.15,0.30,0.25,0.15,0.10,0.05])[0]
    for _ in range(num_orders):
        order_count += 1
        oid = order_count
        curr = cust["curr"]
        fx   = FX.get(curr, 1.0)
        status = random.choices(
            ["pending","confirmed","shipped","delivered","cancelled","refunded"],
            weights=[0.05,0.10,0.15,0.50,0.12,0.08]
        )[0]
        pay_method = random.choices(
            ["credit_card","paypal","bank_transfer","crypto",
             "cash_on_delivery","buy_now_pay_later"],
            weights=[0.40,0.20,0.15,0.05,0.12,0.08]
        )[0]
        created = rand_date(365, 1)
        shipped = rand_date(30, 1) if status in ("shipped","delivered") else "NULL"
        delivered = rand_date(14, 0) if status == "delivered" else "NULL"
        
        # pick 1-4 distinct products
        num_items = random.randint(1,4)
        chosen_prods = random.sample(PRODUCT_IDS, num_items)

        # compute totals
        subtotal_usd = 0.0
        item_rows = []
        for pid in chosen_prods:
            qty = random.randint(1, 3)
            # price lookup (index = pid-1)
            base_prices = [
                149.99,89.99,399.99,109.99,79.99,34.99,59.99,99.99,
                49.99,89.99,29.99,119.99,64.99,34.99,54.99,19.99,
                79.99,14.99,199.99,39.99,249.99,349.99,89.99,299.99,
                49.99,24.99,79.99,129.99,69.99,79.99,59.99,39.99,
                49.99,44.99,79.99,18.99,54.99,89.99,99.99,0.0
            ]
            price_usd = base_prices[pid-1] if pid <= len(base_prices) else 29.99
            disc = random.choices([0,5,10,15,20],[0.50,0.20,0.15,0.10,0.05])[0]
            effective = round(price_usd * (1 - disc/100), 2)
            line_usd = round(effective * qty, 2)
            subtotal_usd += line_usd
            price_local = round(effective * fx, 2)
            line_local = round(line_usd * fx, 2)
            item_rows.append(
                f"  ({oid},{pid},{qty},{effective:.2f},{price_local:.2f},{disc:.2f},{line_usd:.2f})"
            )

        shipping_usd = round(random.uniform(0, 25), 2) if not any(
            p in [16,17,18,31,32,33,34] for p in chosen_prods) else 0.00
        tax_usd = round(subtotal_usd * cust["tax"], 2)
        total_usd = round(subtotal_usd + shipping_usd + tax_usd, 2)
        total_local = round(total_usd * fx, 2)
        subtotal_local = round(subtotal_usd * fx, 2)
        shipping_local = round(shipping_usd * fx, 2)
        tax_local = round(tax_usd * fx, 2)

        shipped_val = f"'{shipped}'" if shipped != "NULL" else "NULL"
        delivered_val = f"'{delivered}'" if delivered != "NULL" else "NULL"

        lines.append(
            f"INSERT INTO orders "
            f"(order_id,customer_id,order_status,currency_code,exchange_rate_usd,"
            f"subtotal_local,shipping_cost,tax_amount,total_local,total_usd,"
            f"shipping_country,payment_method,created_at,shipped_at,delivered_at) VALUES "
            f"({oid},{cust['id']},'{status}','{curr}',{1/fx:.6f},"
            f"{subtotal_local:.2f},{shipping_local:.2f},{tax_local:.2f},"
            f"{total_local:.2f},{total_usd:.2f},"
            f"'{cust['country']}','{pay_method}','{created}',"
            f"{shipped_val},{delivered_val});"
        )
        lines.append(
            f"INSERT INTO order_items (order_id,product_id,quantity,unit_price_usd,"
            f"unit_price_local,discount_pct,line_total_usd) VALUES"
        )
        lines.append(",\n".join(item_rows) + ";")
        lines.append("")

with open(out_path, "w", encoding="utf-8") as f:
    f.write("\n".join(lines))

print(f"Generated {order_count} orders for 500 customers → {out_path}")
