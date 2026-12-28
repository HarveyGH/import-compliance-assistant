-- ============================================================
-- E-Commerce Database Schema for AI Testing (International)
-- Compatible with MySQL 8.0+
-- ============================================================

CREATE DATABASE IF NOT EXISTS ecommerce_ai_test
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE ecommerce_ai_test;

-- ─────────────────────────────────────────────
-- CUSTOMERS  (international, 30+ countries)
-- ─────────────────────────────────────────────
CREATE TABLE customers (
  customer_id      INT            UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  first_name       VARCHAR(80)    NOT NULL,
  last_name        VARCHAR(80)    NOT NULL,
  email            VARCHAR(200)   NOT NULL UNIQUE,
  phone            VARCHAR(30),
  country_code     CHAR(2)        NOT NULL,   -- ISO 3166-1 alpha-2
  country_name     VARCHAR(80)    NOT NULL,
  city             VARCHAR(100),
  address_line1    VARCHAR(200),
  postal_code      VARCHAR(20),
  currency_code    CHAR(3)        NOT NULL,   -- ISO 4217
  preferred_lang   CHAR(5)        NOT NULL DEFAULT 'en',
  registration_ts  DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  last_login_ts    DATETIME,
  is_active        TINYINT(1)     NOT NULL DEFAULT 1,
  lifetime_value   DECIMAL(12,2)  NOT NULL DEFAULT 0.00,
  INDEX idx_country (country_code),
  INDEX idx_email   (email)
) ENGINE=InnoDB;

-- ─────────────────────────────────────────────
-- PRODUCTS  (multi-category)
-- ─────────────────────────────────────────────
CREATE TABLE products (
  product_id       INT            UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  sku              VARCHAR(40)    NOT NULL UNIQUE,
  name             VARCHAR(200)   NOT NULL,
  category         VARCHAR(80)    NOT NULL,
  sub_category     VARCHAR(80),
  brand            VARCHAR(100),
  base_price_usd   DECIMAL(10,2)  NOT NULL,
  stock_qty        INT            NOT NULL DEFAULT 100,
  weight_kg        DECIMAL(6,3),
  is_digital       TINYINT(1)     NOT NULL DEFAULT 0,
  created_at       DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_category (category)
) ENGINE=InnoDB;

-- ─────────────────────────────────────────────
-- ORDERS
-- ─────────────────────────────────────────────
CREATE TABLE orders (
  order_id           INT            UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  customer_id        INT            UNSIGNED NOT NULL,
  order_status       ENUM('pending','confirmed','shipped',
                          'delivered','cancelled','refunded') NOT NULL DEFAULT 'pending',
  currency_code      CHAR(3)        NOT NULL,
  exchange_rate_usd  DECIMAL(12,6)  NOT NULL DEFAULT 1.000000, -- 1 USD = X currency
  subtotal_local     DECIMAL(12,2)  NOT NULL,
  shipping_cost      DECIMAL(10,2)  NOT NULL DEFAULT 0.00,
  tax_amount         DECIMAL(10,2)  NOT NULL DEFAULT 0.00,
  total_local        DECIMAL(12,2)  NOT NULL,
  total_usd          DECIMAL(12,2)  NOT NULL,
  shipping_country   CHAR(2)        NOT NULL,
  payment_method     ENUM('credit_card','paypal','bank_transfer',
                          'crypto','cash_on_delivery','buy_now_pay_later') NOT NULL,
  created_at         DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP,
  shipped_at         DATETIME,
  delivered_at       DATETIME,
  notes              TEXT,
  FOREIGN KEY (customer_id) REFERENCES customers(customer_id),
  INDEX idx_customer  (customer_id),
  INDEX idx_status    (order_status),
  INDEX idx_created   (created_at)
) ENGINE=InnoDB;

-- ─────────────────────────────────────────────
-- ORDER ITEMS
-- ─────────────────────────────────────────────
CREATE TABLE order_items (
  item_id          INT            UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  order_id         INT            UNSIGNED NOT NULL,
  product_id       INT            UNSIGNED NOT NULL,
  quantity         SMALLINT       UNSIGNED NOT NULL DEFAULT 1,
  unit_price_usd   DECIMAL(10,2)  NOT NULL,
  unit_price_local DECIMAL(10,2)  NOT NULL,
  discount_pct     DECIMAL(5,2)   NOT NULL DEFAULT 0.00,
  line_total_usd   DECIMAL(12,2)  NOT NULL,
  FOREIGN KEY (order_id)   REFERENCES orders(order_id),
  FOREIGN KEY (product_id) REFERENCES products(product_id),
  INDEX idx_order   (order_id),
  INDEX idx_product (product_id)
) ENGINE=InnoDB;

